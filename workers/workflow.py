"""Takes each invoice from upload to ready, held or duplicate. Ordinary code decides the next step.

    open  ->  read_a and read_b, separately  ->  check

    python -m workers.workflow open read_b check        these steps only
    python -m workers.workflow read_a                   the slow reader, in its own process

A step saves its result and requests the next one in the same transaction, so a crash loses nothing and repeats nothing.
A step that fails is tried again three times, later each time. After that a person gets the invoice.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from psycopg.types.range import Range

import storage
from core import invoice_checks
from core.invoice_checks import Seen, Supplier, Twin
from workers import intake
from workers.readers.shapes import Reading, Value

DELAYS = (5, 20, 60)            # seconds before the second, third and fourth attempt
READERS = {"read_a": "A", "read_b": "B"}
VALUES = ("supplier_tax_id", "invoice_number", "invoice_date", "net", "stamp", "total")
log = logging.getLogger("accountantai.workflow")


@dataclass(frozen=True)
class Job:
    id: int
    firm_id: UUID
    company_id: UUID
    invoice_id: UUID
    run_id: UUID
    step: str
    attempts: int


def as_text(value) -> str | None:
    """The one written form of a value, so that two readings can be compared."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, date):
        return value.isoformat()
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def box(value: Value) -> list[Range]:
    x0, y0, x1, y1 = (min(max(round(n * 10_000), 0), 10_000) for n in value.place)
    return [Range(x0, x1, "[]"), Range(y0, y1, "[]")]


class Worker:
    def __init__(self, url: str, files: Path, readers: dict[str, Callable[[Path], Reading]],
                 today: Callable[[], date], delays: tuple[int, ...] = DELAYS):
        self.url, self.files, self.readers, self.today, self.delays = url, files, readers, today, delays

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(self.url, autocommit=True)

    # One connection is kept for a whole job, because it holds the lock on that job.
    def run_next(self, c: psycopg.Connection, steps: list[str]) -> Job | None:
        """Runs the oldest waiting job. None when there is nothing to do."""
        with c.transaction():
            c.execute("SET LOCAL ROLE app_worker")
            row = c.execute("SELECT * FROM claim_job(%s)", (steps,)).fetchone()
        if row is None:
            return None
        job = Job(*row)
        try:
            if job.attempts > len(self.delays) + 1:         # every attempt ended with the process dying
                self.give_up(c, job, "the worker stopped during this step")
            else:
                self.attempt(c, job)
        finally:
            if not c.closed:
                c.execute("SELECT pg_advisory_unlock(4, %s)", (job.id,))
        return job

    def attempt(self, c, job: Job) -> None:
        try:
            if job.step == "open":
                self.open(c, job)
            elif job.step == "check":
                self.check(c, job)
            else:
                self.read(c, job)
        except Exception as e:
            if c.closed:
                raise               # the lock is gone too, so another worker takes the job
            log.warning("job %s, step %s, attempt %s failed: %s", job.id, job.step, job.attempts, type(e).__name__)
            error = f"{type(e).__name__}: {e}"[:300]
            if job.attempts > len(self.delays):
                self.give_up(c, job, error)
                return
            with self.company(c, job):
                c.execute("UPDATE workflow_job SET state='waiting', error=%s, run_after=now()+make_interval(secs=>%s) WHERE id=%s",
                          (error, self.delays[job.attempts - 1], job.id))

    @contextmanager
    def company(self, c, job: Job) -> Iterator[None]:
        """One transaction that sees one company, with the worker's rights."""
        with c.transaction():
            c.execute("SET LOCAL ROLE app_worker")
            c.execute("SELECT set_config('app.firm_id',%s,true), set_config('app.company_id',%s,true), set_config('app.worker_name',%s,true)",
                      (str(job.firm_id), str(job.company_id), job.step))
            yield

    def file(self, c, job: Job) -> Path:
        with self.company(c, job):
            key, sha = c.execute("SELECT d.storage_key, d.sha256 FROM document d JOIN invoice i ON i.document_id=d.id WHERE i.id=%s",
                                 (job.invoice_id,)).fetchone()
        return storage.path(self.files, key, sha)

    # Steps ---------------------------------------------------------------------

    def open(self, c, job: Job) -> None:
        found = intake.inspect(self.file(c, job))
        with self.company(c, job):
            self.start_reading(c, job)
            c.execute("UPDATE document SET page_count=%s WHERE id=(SELECT document_id FROM invoice WHERE id=%s)", (found.page_count, job.invoice_id))
            if found.problem:
                self.settle(c, job, "held", [found.problem])
            else:
                self.request(c, job, *READERS)
            self.done(c, job, {"intake": intake.VERSION})

    def read(self, c, job: Job) -> None:
        reading = self.readers[job.step](self.file(c, job))
        with self.company(c, job):
            with c.cursor() as cursor:
                cursor.executemany("""INSERT INTO field_reading (firm_id, company_id, document_id, run_id, reader, reader_version, field, value, seen, page, box)
                    SELECT i.firm_id, i.company_id, i.document_id, %s, %s, %s, %s, %s, %s, %s, %s FROM invoice i WHERE i.id=%s""",
                    [(job.run_id, reading.reader, reading.version, name, as_text(v.value), v.text, v.page, box(v), job.invoice_id)
                     for name, v in reading.fields.items()])
            self.done(c, job, {"reader": reading.version})
            self.check_when_both_are_in(c, job)

    def check(self, c, job: Job) -> None:
        with self.company(c, job):
            # One check at a time per company, so that two copies of an invoice cannot both pass.
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 5))", (job.company_id,))
            seen: dict[str, dict[str, Seen]] = {"A": {}, "B": {}}
            for reader, name, value, text, placed in c.execute(
                    "SELECT reader, field, value, seen, page IS NOT NULL AND box IS NOT NULL FROM field_reading WHERE run_id=%s", (job.run_id,)):
                seen[reader][name] = Seen(value, text or "", placed)
            own_tax_id = c.execute("SELECT tax_id FROM company").fetchone()[0]
            certain = invoice_checks.agree(seen["A"], seen["B"]).values
            tax_id, number = certain.get("supplier_tax_id"), certain.get("invoice_number")
            supplier = self.supplier(c, tax_id) if tax_id else None
            other, twin = self.twin(c, job, tax_id, number) if tax_id and number else (None, None)
            decision, values = invoice_checks.decide(seen["A"], seen["B"], own_tax_id, self.today(), supplier, twin)
            self.settle(c, job, decision.state, decision.reasons, values, other)
            self.done(c, job, {"checks": invoice_checks.VERSION, "today": self.today().isoformat(), "account": decision.account,
                               "account_from": decision.account_from, "words": decision.words})

    # Parts of steps ------------------------------------------------------------

    def supplier(self, c, tax_id: str) -> Supplier | None:
        row = c.execute("SELECT vat_rule FROM supplier WHERE tax_id=%s", (tax_id,)).fetchone()
        if row is None:
            return None
        past = c.execute("SELECT account_code, net FROM past_purchase WHERE supplier_tax_id=%s ORDER BY ref", (tax_id,)).fetchall()
        return Supplier(tuple(past), row[0])

    def twin(self, c, job: Job, tax_id: str, number: str) -> tuple[UUID | None, Twin | None]:
        rows = c.execute("""SELECT id, invoice_number, invoice_date, total FROM invoice WHERE supplier_tax_id=%s AND id<>%s
            AND state IN ('held','ready','approved','exported') ORDER BY array_position(ARRAY['exported','approved','ready','held'], state), id""",
            (tax_id, job.invoice_id)).fetchall()
        for other, theirs, issued, total in rows:
            if theirs and invoice_checks.same_number(theirs) == invoice_checks.same_number(number):
                return other, Twin(issued.isoformat() if issued else None, total)
        return None, None

    def start_reading(self, c, job: Job) -> None:
        c.execute("UPDATE invoice SET state='reading' WHERE id=%s AND state='received'", (job.invoice_id,))

    def settle(self, c, job: Job, state: str, reasons: list[str], values: dict[str, str] | None = None, other: UUID | None = None) -> None:
        """The last word of a run. What is not certain is left empty."""
        v = values or {}
        vat = sum(json.loads(v["vat"]).values()) if "vat" in v else None
        c.execute(f"UPDATE invoice SET state=%s, held_reasons=%s, vat=%s, duplicate_of=%s, {', '.join(f'{k}=%s' for k in VALUES)} WHERE id=%s",
                  (state, reasons, vat, other, *(v.get(k) for k in VALUES), job.invoice_id))

    def request(self, c, job: Job, *steps: str) -> None:
        for step in steps:
            c.execute("INSERT INTO workflow_job (firm_id, company_id, invoice_id, run_id, step) VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                      (job.firm_id, job.company_id, job.invoice_id, job.run_id, step))

    def check_when_both_are_in(self, c, job: Job) -> None:
        c.execute("SELECT 1 FROM invoice WHERE id=%s FOR UPDATE", (job.invoice_id,))        # the two readers may finish together
        left = c.execute("SELECT count(*) FROM workflow_job WHERE run_id=%s AND step=ANY(%s) AND state IN ('waiting','running')",
                         (job.run_id, list(READERS))).fetchone()[0]
        if left == 0:
            self.request(c, job, "check")

    def done(self, c, job: Job, result: dict) -> None:
        c.execute("UPDATE workflow_job SET state='done', error=NULL, result=%s, finished_at=now() WHERE id=%s", (Jsonb(result), job.id))

    def give_up(self, c, job: Job, error: str) -> None:
        """A missing reading goes to the check, which holds the invoice. Any other failure holds it at once."""
        with self.company(c, job):
            c.execute("UPDATE workflow_job SET state='failed', error=%s, finished_at=now() WHERE id=%s", (error, job.id))
            if job.step in READERS:
                self.check_when_both_are_in(c, job)
            else:
                self.start_reading(c, job)
                self.settle(c, job, "held", ["processing_failed"])


def clock(fixed: str | None) -> Callable[[], date]:
    """Today in Tunisia (UTC+1 all year), or the fixed day of the demo."""
    if fixed:
        day = date.fromisoformat(fixed)
        return lambda: day
    return lambda: datetime.now(timezone(timedelta(hours=1))).date()


def main(steps: list[str]) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if not steps or set(steps) - {"open", "read_a", "read_b", "check"}:
        raise SystemExit(__doc__)
    readers = {}
    if "read_a" in steps:
        from workers.readers import reader_a
        readers["read_a"] = reader_a.read
    if "read_b" in steps:
        from workers.readers import reader_b
        readers["read_b"] = reader_b.read
    worker = Worker(os.environ["WORKER_DATABASE_URL"], Path(os.environ["FILES_DIR"]), readers, clock(os.environ.get("DEMO_TODAY")))
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())         # the current step ends first; if killed, it is done again
    log.info("ready for: %s", ", ".join(steps))
    while not stop.is_set():
        try:
            with worker.connect() as c:
                while not stop.is_set():
                    if job := worker.run_next(c, steps):
                        log.info("job %s, step %s, attempt %s ended", job.id, job.step, job.attempts)
                    else:
                        stop.wait(1)
        except psycopg.OperationalError as e:
            log.warning("database not reachable: %s", type(e).__name__)
            stop.wait(3)


if __name__ == "__main__":
    main(sys.argv[1:])
