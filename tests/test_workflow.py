"""Upload through the real API, then the real workflow and database. Only the AI models are replaced, by what they read before."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import storage
from api.main import create_app
from api.settings import Settings
from core.money_rules import RULES
from db.seed_demo import seed
from evaluation.demo import build
from evaluation.readers.report import ANSWERS
from evaluation.readers.run import FILES, READINGS
from workers.llm_gateway import NotAvailable
from workers.readers import fields
from workers.readers.reader_a import ReaderDown
from workers.readers.shapes import Line, Reading
from workers.workflow import Worker, clock

PASSWORD = "a long demo password"
STEPS = ["open", "read_a", "read_b", "interpret", "check"]
BY_SHA = {a["sha256"]: f for f, a in ANSWERS.items()}


def kept(name: str):
    """A reader that repeats what the real one read in the reading test."""
    lines = json.loads((READINGS / f"{name}.json").read_text(encoding="utf-8"))["files"]

    def read(path):
        found = [Line(*l) for l in lines[BY_SHA[path.stem]]["lines"]]
        return Reading(name.upper(), fields.find(found), found, f"kept {name}")
    return read


def down(path):
    raise ReaderDown("not running")


def understands(texts, order):
    """Stands in for the LLM, whose own answers are measured by evaluation/interpreter.py."""
    rows = [("maintenance", "Entretien clim") if "Entretien clim" in t else ("not_sure", "") for t in texts]
    return json.dumps({"lines": [{"line": n, "nature": nature, "quote": q} for n, (nature, q) in enumerate(rows, 1)]})


class Office:
    """One database, one API and one worker, used by one person."""
    def __init__(self, admin_url, logins, files):
        seed(admin_url, PASSWORD, build.REFERENCE)
        self.admin_url, self.files = admin_url, files
        self.app = create_app(Settings(logins["api"].replace("postgresql://", "postgresql+psycopg://"), (), False, files))
        self.owner, self.assistant = (self.client(f"{n}@demo.example") for n in ("responsable", "assistant"))
        self.companies = {c["tax_id"]: c["id"] for c in self.owner.get("/v1/companies").json()}
        self.worker = Worker(logins["worker"], files, {"read_a": kept("a"), "read_b": kept("b")}, clock("2027-01-20"), delays=(0, 0, 0),
                             interpreter=understands, model="test")

    def client(self, email):
        c = TestClient(self.app)
        assert c.post("/v1/session", json={"email": email, "password": PASSWORD}).status_code == 204
        return c

    def url(self, company="0000001AAM000"):
        return f"/v1/companies/{self.companies[company]}"

    def upload(self, content: bytes, name="facture.pdf", company="0000001AAM000", client=None):
        return (client or self.owner).post(self.url(company) + "/documents", content=content, headers={"X-File-Name": name})

    def send(self, file: str) -> str:
        r = self.upload((FILES / file).read_bytes(), file, ANSWERS[file]["company_tax_id"])
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def run(self, steps=STEPS, limit=1000) -> int:
        with self.worker.connect() as c:
            for n in range(limit):
                if not self.worker.run_next(c, steps):
                    return n
        return limit

    def get(self, id, company="0000001AAM000"):
        return self.owner.get(f"{self.url(company)}/invoices/{id}").json()

    def sql(self, q, *args):
        with psycopg.connect(self.admin_url, autocommit=True) as c:
            r = c.execute(q, args)
            return r.fetchall() if r.description else None

    def clean(self):
        self.worker.interpreter = understands
        self.sql("TRUNCATE proposal, workflow_job, field_reading, invoice, document CASCADE")
        self.worker.readers = {"read_a": kept("a"), "read_b": kept("b")}


@pytest.fixture(scope="module")
def shared(db_url, logins, tmp_path_factory):
    o = Office(db_url, logins, tmp_path_factory.mktemp("files"))
    yield o
    o.app.state.engine.dispose()


@pytest.fixture
def office(shared):
    shared.clean()
    return shared


# The 30 demo invoices -----------------------------------------------------------

@pytest.fixture(scope="module")
def results(shared):
    shared.clean()
    ids = {f: shared.send(f) for f in sorted(ANSWERS, key=lambda f: int(f[-6:-4]))}
    shared.run()
    return {f: shared.get(i, ANSWERS[f]["company_tax_id"]) for f, i in ids.items()}


@pytest.mark.parametrize("file", ANSWERS)
def test_each_demo_invoice_ends_as_written_in_the_answers(results, file):
    got, answer = results[file], ANSWERS[file]
    want = answer["expected"]
    assert got["state"] == want["state"], got["reasons"]
    if want["also_accepted"]:
        assert got["reasons"] and set(got["reasons"]) <= {*want["reasons"], *want["also_accepted"]}
    else:
        assert got["reasons"] == want["reasons"]
    # Every value shown is the printed one, or empty.
    for k in ("supplier_tax_id", "invoice_number", "invoice_date", "net", "vat", "stamp", "total"):
        assert got[k] in (None, answer["fields"][k]), k
        assert got[k] is not None or got["state"] != "ready"
    if want["state"] == "ready":
        assert (got["account"], got["account_from"]) == (want["account"], want["account_from"])
        entry = [{k: l[k] for k in ("account", "debit", "credit")} for l in got["proposal"]["lines"]]
        assert entry == want["entry"] and all(l["label"] for l in got["proposal"]["lines"])
        assert {k: v for k, v in got["proposal"]["withholding"].items() if k in ("decided_by", "amount")} == want["withholding"]
    else:
        assert got["proposal"] is None
    assert got["steps"].get("check", "none") == ("none" if want["reasons"] == ["unreadable"] else "done")


def test_the_smudged_total_shows_both_readings_and_picks_none(results):
    got = results["comptoir/11.pdf"]
    total = next(f for f in got["fields"] if f["field"] == "total")
    assert got["total"] is None and not total["agreed"]
    assert all(total[r]["value"] is None and total[r]["seen"] and len(total[r]["box"]) == 4 for r in ("a", "b"))


def test_the_photo_points_to_the_pdf_it_copies(results):
    assert results["comptoir/12.jpg"]["duplicate_of"] == results["comptoir/02.pdf"]["id"]


def test_the_blurred_photo_shows_no_value(results):
    got = results["cafe/30.jpg"]
    assert all(got[k] is None for k in ("supplier_tax_id", "invoice_number", "net", "total"))
    assert all(f["a"] is None and f["b"] is None for f in got["fields"])


def test_nothing_was_approved_or_posted_and_the_trail_is_complete(results, shared):
    assert shared.sql("SELECT count(*) FROM invoice WHERE state IN ('approved','exported')") == [(0,)]
    assert shared.sql("SELECT count(*) FROM journal_entry") == [(0,)]
    assert shared.sql("SELECT count(*) FROM audit_event WHERE action='document.received' AND actor_kind='human'") == [(30,)]
    assert shared.sql("SELECT actor_kind, count(*) FROM audit_event WHERE action IN ('invoice.ready','invoice.held','invoice.duplicate') GROUP BY 1") == [("worker", 30)]


def test_the_llm_is_asked_about_two_invoices_only(results, shared):
    """Every other supplier has one usual account."""
    asked = shared.sql("SELECT d.original_name, j.result->>'status' FROM workflow_job j JOIN invoice i ON i.id=j.invoice_id "
                       "JOIN document d ON d.id=i.document_id WHERE j.step='interpret' ORDER BY 1")
    assert asked == [("10.jpg", "not_sure"), ("18.pdf", "answered")]
    got = results["services/18.pdf"]
    assert (got["account"], got["words"]) == ("615", "Entretien clim")
    assert got["proposal"]["reasons"]["account"] == {"from": "nature", "words": "Entretien clim", "past": 1}


def test_a_proposal_names_every_rule_it_used(results):
    reasons = results["comptoir/01.pdf"]["proposal"]["reasons"]
    assert reasons["account"] == {"from": "history", "words": None, "past": 3}
    assert [(r["code"], r["value"]) for r in reasons["rules"]] == [("vat.standard", 1900), ("stamp.invoice", 1000), ("wht.supplier_20", 100), ("wht.threshold", 1_000_000)]
    assert all(r["source"] and r["start"] for r in reasons["rules"])


# Interpreter and rules ----------------------------------------------------------------

CLIM = "services/18.pdf"


def run_clim(office):
    id = office.send(CLIM)
    office.run()
    return office.get(id, "0000002BAM000")


def broken(texts, order):
    raise TimeoutError("too slow")


def refused(texts, order):
    raise NotAvailable("AuthenticationError 401")


@pytest.mark.parametrize("interpreter, step, attempts", [(None, "done", 1), (refused, "done", 1), (broken, "failed", 4)])
def test_without_the_llm_the_invoice_is_held_and_nothing_else_changes(office, interpreter, step, attempts):
    office.worker.interpreter = interpreter
    got = run_clim(office)
    assert (got["state"], got["reasons"], got["account"], got["proposal"]) == ("held", ["interpreter_down"], None, None)
    assert (got["total"], got["steps"]["interpret"]) == (215_200, step)
    assert office.sql("SELECT attempts FROM workflow_job WHERE step='interpret'") == [(attempts,)]
    office.worker.interpreter = understands         # it is back, and a person asks again
    assert office.owner.post(f"{office.url('0000002BAM000')}/invoices/{got['id']}/read-again", json={"version": got["version"]}).status_code == 202
    office.run()
    got = office.get(got["id"], "0000002BAM000")
    assert (got["state"], got["account"]) == ("ready", "615")


def test_a_missing_rate_stops_the_invoice_and_a_missing_withholding_rate_goes_to_a_person(office):
    office.sql("UPDATE tax_rule SET status='retired' WHERE code='wht.supplier_20'")
    try:
        id = office.send("comptoir/01.pdf")
        office.run()
        got = office.get(id)
        assert (got["state"], got["proposal"]["withholding"]) == ("ready", {"decided_by": "person"})
        office.clean()
        office.sql("UPDATE tax_rule SET status='retired' WHERE code='vat.standard'")
        id = office.send("comptoir/01.pdf")
        office.run()
        assert office.get(id)["reasons"] == ["rule_missing"]
    finally:
        office.sql("UPDATE tax_rule SET status='active'")


def test_the_rules_in_the_database_are_the_ones_in_the_code(office):
    seed(office.admin_url, PASSWORD, build.REFERENCE)          # a second start adds nothing
    with office.worker.connect() as c, c.transaction():
        c.execute("SET LOCAL ROLE app_worker")
        assert sorted(office.worker.rules(c), key=lambda r: (r.code, r.start)) == sorted(RULES, key=lambda r: (r.code, r.start))


def test_a_proposal_is_never_edited(office):
    run_clim(office)
    for q in ("UPDATE proposal SET lines='[1,2]'", "DELETE FROM proposal"):
        with pytest.raises(psycopg.Error, match="append-only"):
            office.sql(q)


# Workflow -------------------------------------------------------------------------

def test_a_reader_that_is_down_is_tried_four_times_then_a_person_gets_the_invoice(office):
    office.worker.readers["read_a"] = down
    id = office.send("comptoir/01.pdf")
    office.run()
    got = office.get(id)
    assert (got["state"], got["reasons"], got["total"]) == ("held", ["readers_disagree"], None)
    assert got["steps"] == {"open": "done", "read_a": "failed", "read_b": "done", "check": "done"}
    assert office.sql("SELECT attempts FROM workflow_job WHERE step='read_a'") == [(4,)]
    # The reader is back, and a person asks for a new reading.
    office.worker.readers["read_a"] = kept("a")
    again = f"{office.url()}/invoices/{id}/read-again"
    assert office.owner.post(again, json={"version": got["version"] - 1}).json() == {"error": "version_changed"}
    assert office.owner.post(again, json={"version": got["version"]}).status_code == 202
    assert office.owner.post(again, json={"version": got["version"] + 1}).json() == {"error": "invoice_not_held"}
    office.run()
    got = office.get(id)
    assert (got["state"], got["total"]) == ("ready", 2_381_000)


def test_a_failed_step_waits_before_the_next_attempt(office):
    office.worker.delays = (60, 60, 60)
    try:
        office.worker.readers["read_a"] = down
        office.send("comptoir/01.pdf")
        assert office.run() == 3                # open, one failure, the other reader. No check yet
        assert office.sql("SELECT state, attempts FROM workflow_job WHERE step='read_a'") == [("waiting", 1)]
    finally:
        office.worker.delays = (0, 0, 0)


def test_a_worker_that_dies_loses_nothing_and_repeats_nothing(office):
    id = office.send("comptoir/01.pdf")
    office.run(["open"])

    class Killed(BaseException):
        pass

    def dies(path):
        raise Killed
    office.worker.readers["read_b"] = dies
    c = office.worker.connect()
    with pytest.raises(Killed):
        claimed = office.worker.connect()
        with claimed.transaction():
            claimed.execute("SET LOCAL ROLE app_worker")
            job = claimed.execute("SELECT id FROM claim_job(ARRAY['read_b'])").fetchone()[0]
        assert office.worker.run_next(c, ["read_b"]) is None        # still held by the first connection
        claimed.close()
        office.worker.run_next(c, ["read_b"])                       # free again as soon as it is gone
    c.close()
    assert office.sql("SELECT attempts, state FROM workflow_job WHERE id=%s", job) == [(2, "running")]
    office.worker.readers["read_b"] = kept("b")
    office.run()
    assert office.get(id)["state"] == "ready"
    assert office.sql("SELECT reader, count(DISTINCT run_id) FROM field_reading GROUP BY 1 ORDER BY 1") == [("A", 1), ("B", 1)]


def test_a_file_that_always_kills_the_worker_is_given_up(office):
    id = office.send("comptoir/01.pdf")
    office.sql("UPDATE workflow_job SET attempts=4, state='running'")
    office.run()
    got = office.get(id)
    assert (got["state"], got["reasons"]) == ("held", ["processing_failed"])


def test_two_workers_share_the_work(office):
    ids = [office.send(f"comptoir/{n:02}.pdf") for n in (1, 2, 3, 5, 6)]
    with ThreadPoolExecutor(4) as pool:
        # A worker stops when nothing is free, so one last pass picks up what was requested after that.
        list(pool.map(lambda _: office.run(), range(4)))
    office.run()
    assert [office.get(i)["state"] for i in ids] == ["ready"] * 5
    assert office.sql("SELECT count(*), max(attempts) FROM workflow_job") == [(20, 1)]


def test_two_copies_checked_at_once_cannot_both_pass(office):
    ids = [office.send(f) for f in ("comptoir/02.pdf", "comptoir/12.jpg")]
    office.run(["open", "read_a", "read_b"])
    # A copy whose buyer both readers can see, so that nothing but the duplicate rule stops it.
    office.sql("INSERT INTO field_reading (firm_id, company_id, document_id, run_id, reader, reader_version, field, value, seen, page, box) "
               "SELECT firm_id, company_id, document_id, run_id, 'B', 'test', field, value, seen, page, box FROM field_reading x "
               "WHERE reader='A' AND field='buyer_tax_id' ON CONFLICT DO NOTHING")
    start = threading.Barrier(2)

    def one(_):
        with office.worker.connect() as c:
            start.wait()
            office.worker.run_next(c, ["check"])
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(one, range(2)))
    assert sorted(office.get(i)["state"] for i in ids) == ["duplicate", "ready"]


def test_a_changed_file_is_not_read(office):
    id = office.send("comptoir/01.pdf")
    target = office.files / office.sql("SELECT storage_key FROM document")[0][0]
    before = target.read_bytes()
    target.write_bytes(before + b" ")
    office.run()
    target.write_bytes(before)
    assert office.get(id)["reasons"] == ["processing_failed"]


# Upload ----------------------------------------------------------------------------

def test_the_same_file_enters_once_per_company(office):
    content = (FILES / "comptoir/01.pdf").read_bytes()
    first, second = office.upload(content), office.upload(content, "autre nom.pdf")
    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json() == {"id": first.json()["id"], "already_there": True}
    assert office.upload(content, company="0000002BAM000").status_code == 201
    with ThreadPoolExecutor(6) as pool:
        other = (FILES / "comptoir/02.pdf").read_bytes()
        codes = list(pool.map(lambda _: office.upload(other).status_code, range(6)))
    assert sorted(codes) == [200] * 5 + [201]


@pytest.mark.parametrize("content, code, error", [
    (b"", 415, "file_type_not_accepted"),
    (b"MZ\x90\x00 a program", 415, "file_type_not_accepted"),
    (b"<html><script>alert(1)</script>", 415, "file_type_not_accepted"),
    (b"%PDF-" + b"0" * storage.MAX_BYTES, 413, "file_too_large")])
def test_refused_files(office, content, code, error):
    r = office.upload(content, "facture.pdf")
    assert (r.status_code, r.json()) == (code, {"error": error})
    assert office.sql("SELECT count(*) FROM document") == [(0,)]


def test_a_file_that_only_looks_like_a_pdf_is_held(office):
    id = office.upload(b"%PDF-1.7 nothing behind it").json()["id"]
    office.run()
    got = office.get(id)
    assert (got["state"], got["reasons"], got["page_count"]) == ("held", ["unreadable"], None)


def test_several_pages_are_held_unread(office, tmp_path):
    page = Image.new("RGB", (1240, 1754), "white")
    page.save(tmp_path / "two.pdf", save_all=True, append_images=[page])
    id = office.upload((tmp_path / "two.pdf").read_bytes()).json()["id"]
    office.run()
    got = office.get(id)
    assert (got["state"], got["reasons"], got["page_count"]) == ("held", ["several_pages"], 2)


@pytest.mark.parametrize("header, shown", [("..%2F..%2Fetc%2Fpasswd", "passwd"), ("Fact%C3%BCre%20%C3%A9t%C3%A9.pdf", "Factüre été.pdf"),
    ("a%0D%0Ab%00.pdf", "ab.pdf"), ("", "sans nom"), ("x" * 900, "x" * 200)])
def test_the_file_name_is_only_a_label(office, header, shown):
    id = office.upload((FILES / "comptoir/01.pdf").read_bytes(), header).json()["id"]
    assert office.get(id)["file_name"] == shown
    assert not list(office.files.rglob("*passwd*"))


# Separation --------------------------------------------------------------------------

def test_a_person_without_access_gets_nothing(office):
    other = office.url("0000002BAM000")
    r = office.upload((FILES / "services/13.pdf").read_bytes(), company="0000002BAM000")
    id = r.json()["id"]
    for answer in (office.assistant.get(f"{other}/invoices"), office.assistant.get(f"{other}/invoices/{id}"),
                   office.assistant.post(f"{other}/invoices/{id}/read-again", json={"version": 1}),
                   office.upload(b"%PDF-", company="0000002BAM000", client=office.assistant),
                   office.owner.get(f"/v1/companies/{uuid4()}/invoices")):
        assert (answer.status_code, answer.json()) == (403, {"error": "company_not_allowed"})
    assert office.owner.get(f"{office.url()}/invoices/{id}").status_code == 404       # right person, wrong company
    assert TestClient(office.app).get(f"{other}/invoices").status_code == 401


def test_rights_of_each_role(office, logins):
    id = office.send("comptoir/01.pdf")
    office.run()
    firm, company, run = office.sql("SELECT firm_id, company_id, run_id FROM workflow_job LIMIT 1")[0]
    owner = office.sql("SELECT id FROM app_user WHERE role='owner'")[0][0]

    def attempt(kind, role, q, *args):
        with psycopg.connect(logins[kind]) as c:
            c.execute(f"SET LOCAL ROLE {role}")
            for k, v in (("firm_id", firm), ("company_id", company), ("user_id", owner)):
                c.execute("SELECT set_config(%s,%s,true)", (f"app.{k}", str(v)))
            return c.execute(q, args)
    job = "INSERT INTO workflow_job (firm_id, company_id, invoice_id, run_id, step) VALUES (%s,%s,%s,gen_random_uuid(),%s)"
    with pytest.raises(psycopg.Error, match="row-level security"):
        attempt("api", "app_human", job, firm, company, id, "check")
    for q in ("UPDATE workflow_job SET state='done'", "SELECT * FROM claim_job(ARRAY['open'])",
              "INSERT INTO field_reading (firm_id) VALUES (NULL)"):
        with pytest.raises(psycopg.Error, match="permission denied"):
            attempt("api", "app_human", q)
    for q in ("UPDATE supplier SET vat_rule=NULL", "DELETE FROM workflow_job", "UPDATE document SET storage_key='x'",
              "INSERT INTO past_purchase SELECT * FROM past_purchase"):
        with pytest.raises(psycopg.Error, match="permission denied"):
            attempt("worker", "app_worker", q)


def test_the_real_date_is_used_outside_the_demo():
    assert clock("2027-01-20")() == date(2027, 1, 20)
    assert abs((clock(None)() - date.today()).days) <= 1
