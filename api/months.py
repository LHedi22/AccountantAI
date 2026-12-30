"""The end of the month: one page to verify everything, a random check, the signature and the export.

The database decides whether a month may be signed or exported. This file asks it, and passes on its answer."""
import hashlib
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from api import sessions
from api.database import as_person
from api.passwords import MAX_LENGTH
from api.sessions import Person
from core.export import Entry, reference, to_csv

SIGNERS = ("owner", "senior")
OPEN = ("received", "reading", "held", "ready")
# What the database says when it refuses, and what the screen is told.
REFUSALS = {"figures changed": "figures_changed", "open items": "open_items", "the sample was not": "sample_unchecked",
            "not in the sample": "figures_changed", "no valid signature": "not_signed", "one_live_signoff": "already_signed"}


class MonthRow(BaseModel):
    month: str                      # 2026-12
    entries: int
    open: int                       # invoices of this month, or without a date, that still wait for a person
    signed_by: str | None
    signed_at: datetime | None
    to_export: int


class OpenItem(BaseModel):
    id: UUID
    file_name: str
    state: str
    reasons: list[str]
    supplier_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    total: int | None


class AccountTotal(BaseModel):
    code: str
    label: str
    debit: int
    credit: int


class Booked(BaseModel):
    id: UUID
    file_name: str
    supplier_name: str | None
    invoice_number: str
    invoice_date: date
    net: int
    vat: int
    stamp: int
    total: int
    approved_by: str
    approved_at: datetime


class Resolved(BaseModel):
    id: UUID
    supplier_name: str | None
    invoice_number: str
    by: str
    at: datetime
    changes: dict[str, Any]
    confirmed: list[str]


class Aside(BaseModel):
    id: UUID
    file_name: str
    state: str
    invoice_date: date | None
    rejected_for: str | None
    reject_note: str | None
    duplicate_of_name: str | None


class Reversed(BaseModel):
    invoice_id: UUID
    label: str
    by: str
    at: datetime
    reason: str | None


class SampleItem(BaseModel):
    id: UUID
    supplier_name: str | None
    invoice_number: str
    total: int
    checked: bool                   # by the person who is asking


class Signature(BaseModel):
    by: str
    at: datetime
    voided_at: datetime | None
    voided_by: str | None           # the label of the entry that cancelled it


class Batch(BaseModel):
    batch: int
    entries: int
    by: str
    at: datetime


class Verification(BaseModel):
    month: str
    snapshot: str                   # what is signed: it changes with any figure on this page
    may_sign: bool                  # by role
    over: bool                      # a month is signed once it has ended
    open: list[OpenItem]
    invoices: list[Booked]
    resolved: list[Resolved]
    aside: list[Aside]
    reversed: list[Reversed]
    accounts: list[AccountTotal]
    entries: int
    agrees: bool                    # debits equal credits, and suppliers are owed exactly what the invoices say
    review_seconds: int
    sample: list[SampleItem]
    signatures: list[Signature]     # the latest first
    batches: list[Batch]
    to_export: int


class SampleCheck(BaseModel):
    snapshot: str = Field(max_length=64)


class Signing(SampleCheck):
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


def month(month: Annotated[str, Path(pattern=r"^20\d\d-(0[1-9]|1[0-2])$")]) -> date:
    return date.fromisoformat(month + "-01")


def is_over(period: date, today: date) -> bool:
    return (period.year, period.month) < (today.year, today.month)


def signer(person: Person) -> None:
    if person.role not in SIGNERS:
        raise HTTPException(403, "role_not_allowed")


def refusal(e: DBAPIError) -> HTTPException:
    """The database's own reason, or the error itself if it is not a refusal we know."""
    said = e.orig.diag.message_primary or "" if isinstance(e.orig, psycopg.Error) else ""
    for words, code in REFUSALS.items():
        if words in said:
            return HTTPException(409, code)
    raise e


def to_export(c: Connection, period: date) -> int:
    return c.scalar(text("SELECT count(*) FROM journal_entry e WHERE period = :p AND NOT EXISTS (SELECT 1 FROM export_entry x WHERE x.entry_id = e.id)"),
                    {"p": period})


def figures(c: Connection, period: date) -> tuple[list[AccountTotal], list[Booked], bool]:
    accounts = [AccountTotal(**x._mapping) for x in c.execute(text("""SELECT a.code, a.label, sum(l.debit)::bigint AS debit, sum(l.credit)::bigint AS credit
        FROM journal_line l JOIN journal_entry e ON e.id = l.entry_id JOIN account a ON a.code = l.account_code
        WHERE e.period = :p GROUP BY 1, 2 ORDER BY 1"""), {"p": period})]
    booked = [Booked(**x._mapping) for x in c.execute(text("""SELECT i.id, d.original_name AS file_name, s.name AS supplier_name, i.invoice_number,
            i.invoice_date, i.net, i.vat, i.stamp, i.total, u.full_name AS approved_by, e.approved_at
        FROM journal_entry e JOIN invoice i ON i.id = e.invoice_id JOIN document d ON d.id = i.document_id JOIN app_user u ON u.id = e.approved_by
        LEFT JOIN supplier s ON s.tax_id = i.supplier_tax_id
        WHERE e.period = :p AND e.id IN (SELECT live_entry(e.company_id, e.invoice_id)) ORDER BY i.invoice_date, i.invoice_number"""), {"p": period})]
    owed = sum(a.credit - a.debit for a in accounts if a.code == "401")
    return accounts, booked, sum(a.debit for a in accounts) == sum(a.credit for a in accounts) and owed == sum(i.total for i in booked)


def write_file(c: Connection, person: Person, company: UUID, period: date) -> tuple[int, bytes, list[dict]]:
    """Numbers the entries that no batch holds yet, and writes them. Called with the month locked."""
    last = c.execute(text("SELECT coalesce(max(batch), 0), coalesce(max(number), 0) FROM export_entry WHERE period = :p"), {"p": period}).one()
    refs = {x.entry_id: reference(x.journal, x.period, x.number) for x in c.execute(text(
        "SELECT x.entry_id, x.number, x.period, e.journal FROM export_entry x JOIN journal_entry e ON e.id = x.entry_id"))}
    rows = c.execute(text("""SELECT e.id, e.entry_date, e.journal, e.label, e.reverses, e.corrects, u.full_name, i.invoice_number, i.supplier_tax_id
        FROM journal_entry e JOIN app_user u ON u.id = e.approved_by LEFT JOIN invoice i ON i.id = e.invoice_id
        WHERE e.period = :p AND NOT EXISTS (SELECT 1 FROM export_entry x WHERE x.entry_id = e.id) ORDER BY e.approved_at, e.id"""), {"p": period}).all()
    lines: dict[UUID, list] = {x.id: [] for x in rows}
    for l in c.execute(text("""SELECT l.entry_id, l.account_code, a.label, l.debit, l.credit FROM journal_line l JOIN account a ON a.code = l.account_code
            WHERE l.entry_id = ANY(:ids) ORDER BY l.id"""), {"ids": list(lines)}):
        lines[l.entry_id].append(tuple(l)[1:])
    out, numbered = [], []
    for number, x in enumerate(rows, last[1] + 1):
        refs[x.id] = reference(x.journal, period, number)
        numbered.append({"f": person.firm_id, "c": company, "p": period, "b": last[0] + 1, "e": x.id, "n": number})
        out.append(Entry(number, x.entry_date, x.journal, x.label, x.invoice_number or "", x.supplier_tax_id or "", x.full_name, tuple(lines[x.id]),
                         reverses=refs.get(x.reverses, ""), corrects=refs.get(x.corrects, "")))
    return last[0] + 1, to_csv(period, out), numbered


def router(engine: Engine, today: Callable[[], date], allowed: Callable[..., Person]) -> APIRouter:
    r = APIRouter(prefix="/v1/companies/{company}/months")
    Allowed = Annotated[Person, Depends(allowed)]
    Period = Annotated[date, Depends(month)]

    @r.get("")
    def months(company: UUID, person: Allowed) -> list[MonthRow]:
        with as_person(engine, person.firm_id, person.id, company) as c:
            return [MonthRow(**x._mapping) for x in c.execute(text("""
                SELECT to_char(m.period, 'YYYY-MM') AS month,
                       (SELECT count(*) FROM journal_entry e WHERE e.period = m.period) AS entries,
                       (SELECT count(*) FROM invoice i WHERE i.state = ANY(:open) AND (i.invoice_date IS NULL OR date_trunc('month', i.invoice_date)::date = m.period)) AS open,
                       u.full_name AS signed_by, s.signed_at,
                       (SELECT count(*) FROM journal_entry e WHERE e.period = m.period AND NOT EXISTS (SELECT 1 FROM export_entry x WHERE x.entry_id = e.id)) AS to_export
                FROM (SELECT period FROM journal_entry UNION SELECT date_trunc('month', invoice_date)::date FROM invoice WHERE invoice_date IS NOT NULL) m
                LEFT JOIN sign_off s ON s.period = m.period AND s.voided_at IS NULL LEFT JOIN app_user u ON u.id = s.signed_by
                ORDER BY m.period DESC"""), {"open": list(OPEN)})]

    @r.get("/{month}/verification")
    def verification(company: UUID, period: Period, person: Allowed) -> Verification:
        at = {"p": period, "c": company, "u": person.id}
        with as_person(engine, person.firm_id, person.id, company) as c:
            def rows(kind, query: str) -> list:
                return [kind(**x._mapping) for x in c.execute(text(query), at)]
            # First of all: if something changes while the rest is read, this fingerprint is already old and cannot be signed.
            snapshot = c.scalar(text("SELECT period_snapshot(:c, :p)"), at)
            accounts, booked, agrees = figures(c, period)
            return Verification(
                month=f"{period:%Y-%m}", snapshot=snapshot, may_sign=person.role in SIGNERS, over=is_over(period, today()),
                accounts=accounts, invoices=booked, agrees=agrees, to_export=to_export(c, period),
                entries=c.scalar(text("SELECT count(*) FROM journal_entry WHERE period = :p"), at),
                # The same rule as the signature: anything still open that is dated before the end of the month, or not dated.
                open=rows(OpenItem, """SELECT i.id, d.original_name AS file_name, i.state, i.held_reasons AS reasons, s.name AS supplier_name,
                    i.invoice_number, i.invoice_date, i.total FROM invoice i JOIN document d ON d.id = i.document_id
                    LEFT JOIN supplier s ON s.tax_id = i.supplier_tax_id WHERE i.state IN ('received','reading','held','ready')
                    AND (i.invoice_date IS NULL OR i.invoice_date < CAST(:p AS date) + interval '1 month') ORDER BY i.invoice_date NULLS FIRST, i.id"""),
                resolved=rows(Resolved, """SELECT i.id, s.name AS supplier_name, i.invoice_number, u.full_name AS by, v.reviewed_at AS at, v.changes, v.confirmed
                    FROM invoice i JOIN LATERAL (SELECT * FROM review WHERE invoice_id = i.id AND run_id =
                        (SELECT run_id FROM workflow_job WHERE invoice_id = i.id ORDER BY id DESC LIMIT 1) ORDER BY id DESC LIMIT 1) v ON true
                    JOIN app_user u ON u.id = v.reviewed_by LEFT JOIN supplier s ON s.tax_id = i.supplier_tax_id
                    WHERE i.state IN ('approved','exported') AND date_trunc('month', i.invoice_date)::date = :p ORDER BY v.reviewed_at"""),
                aside=rows(Aside, """SELECT i.id, d.original_name AS file_name, i.state, i.invoice_date, i.rejected_for, i.reject_note, o.original_name AS duplicate_of_name
                    FROM invoice i JOIN document d ON d.id = i.document_id LEFT JOIN invoice t ON t.id = i.duplicate_of LEFT JOIN document o ON o.id = t.document_id
                    WHERE i.state IN ('rejected','duplicate') AND (i.invoice_date IS NULL OR date_trunc('month', i.invoice_date)::date = :p) ORDER BY i.state, d.original_name"""),
                reversed=rows(Reversed, """SELECT e.invoice_id, o.label, u.full_name AS by, e.approved_at AS at, e.reason
                    FROM journal_entry e JOIN journal_entry o ON o.id = e.reverses JOIN app_user u ON u.id = e.approved_by WHERE e.period = :p ORDER BY e.approved_at"""),
                review_seconds=c.scalar(text("""SELECT coalesce(sum((detail->>'seconds')::int), 0) FROM audit_event a JOIN invoice i ON i.id::text = a.subject
                    WHERE a.action = 'review.finished' AND date_trunc('month', i.invoice_date)::date = :p"""), at),
                sample=rows(SampleItem, """SELECT i.id, s.name AS supplier_name, i.invoice_number, i.total, EXISTS (SELECT 1 FROM sample_check k
                        WHERE k.invoice_id = i.id AND k.period = :p AND k.snapshot_sha256 = period_snapshot(:c, :p) AND k.checked_by = :u) AS checked
                    FROM invoice i LEFT JOIN supplier s ON s.tax_id = i.supplier_tax_id WHERE i.id IN (SELECT period_sample(:c, :p)) ORDER BY i.id"""),
                signatures=rows(Signature, """SELECT u.full_name AS by, s.signed_at AS at, s.voided_at, e.label AS voided_by FROM sign_off s
                    JOIN app_user u ON u.id = s.signed_by LEFT JOIN journal_entry e ON e.id = s.voided_by WHERE s.period = :p ORDER BY s.signed_at DESC"""),
                batches=rows(Batch, """SELECT b.batch, u.full_name AS by, b.created_at AS at, (SELECT count(*) FROM export_entry x WHERE x.period = b.period AND x.batch = b.batch) AS entries
                    FROM export_batch b JOIN app_user u ON u.id = b.created_by WHERE b.period = :p ORDER BY b.batch DESC"""))

    @r.post("/{month}/sample/{invoice}", status_code=204)
    def check_sample(company: UUID, period: Period, invoice: UUID, person: Allowed, body: SampleCheck) -> None:
        """This person compared the page with the posted entry and found them the same."""
        signer(person)
        try:
            with as_person(engine, person.firm_id, person.id, company) as c:
                c.execute(text("""INSERT INTO sample_check (firm_id, company_id, period, snapshot_sha256, invoice_id, checked_by)
                    VALUES (:f, :c, :p, :s, :i, :u) ON CONFLICT DO NOTHING"""),
                    {"f": person.firm_id, "c": company, "p": period, "s": body.snapshot, "i": invoice, "u": person.id})
        except DBAPIError as e:
            raise refusal(e) from None

    @r.post("/{month}/sign", status_code=204)
    def sign(company: UUID, period: Period, person: Allowed, body: Signing) -> None:
        """Signs exactly the figures that were on screen, with the password typed again."""
        signer(person)
        if not is_over(period, today()):
            raise HTTPException(409, "month_not_over")
        try:
            sessions.confirm(engine, person, body.password)
        except sessions.TooManyAttempts:
            raise HTTPException(429, "too_many_attempts", {"Retry-After": str(sessions.WINDOW_MINUTES * 60)})
        except sessions.WrongCredentials:
            raise HTTPException(403, "wrong_password")      # not 401, which means that the session has ended
        try:
            with as_person(engine, person.firm_id, person.id, company) as c:
                _, _, agrees = figures(c, period)
                if not agrees:
                    raise HTTPException(409, "totals_differ")
                if not c.scalar(text("SELECT count(*) FROM journal_entry WHERE period = :p"), {"p": period}):
                    raise HTTPException(409, "nothing_to_sign")
                c.execute(text("INSERT INTO sign_off (firm_id, company_id, period, snapshot_sha256, signed_by) VALUES (:f, :c, :p, :s, :u)"),
                          {"f": person.firm_id, "c": company, "p": period, "s": body.snapshot, "u": person.id})
        except DBAPIError as e:
            raise refusal(e) from None

    @r.post("/{month}/exports", status_code=201)
    def export(company: UUID, period: Period, person: Allowed) -> dict[str, int]:
        """Puts the entries that were never exported in a new file. Asking twice does not export anything twice."""
        signer(person)
        try:
            with as_person(engine, person.firm_id, person.id, company) as c:
                # The same locks as an approval, in the same order: no entry can arrive while the file is written.
                c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:c, 5))"), {"c": str(company)})
                c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 1))"), {"k": f"{company}{period}"})
                if not c.scalar(text("SELECT count(*) FROM sign_off WHERE period = :p AND voided_at IS NULL"), {"p": period}):
                    raise HTTPException(409, "not_signed")
                if not to_export(c, period):
                    raise HTTPException(409, "nothing_to_export")
                batch, content, numbered = write_file(c, person, company, period)
                c.execute(text("""INSERT INTO export_batch (firm_id, company_id, period, batch, content, sha256, created_by)
                    VALUES (:f, :c, :p, :b, :content, :sha, :u)"""), {"f": person.firm_id, "c": company, "p": period, "b": batch, "content": content,
                                                                       "sha": hashlib.sha256(content).hexdigest(), "u": person.id})
                c.execute(text("INSERT INTO export_entry (firm_id, company_id, period, batch, entry_id, number) VALUES (:f, :c, :p, :b, :e, :n)"), numbered)
                c.execute(text("""UPDATE invoice SET state = 'exported' WHERE state = 'approved' AND id IN
                    (SELECT e.invoice_id FROM journal_entry e JOIN export_entry x ON x.entry_id = e.id WHERE x.period = :p AND x.batch = :b)"""),
                    {"p": period, "b": batch})
        except DBAPIError as e:
            raise refusal(e) from None
        return {"batch": batch, "entries": len(numbered)}

    @r.get("/{month}/exports/{batch}")
    def exported_file(company: UUID, period: Period, batch: int, person: Allowed) -> Response:
        signer(person)
        with as_person(engine, person.firm_id, person.id, company) as c:
            row = c.execute(text("SELECT b.content, k.tax_id FROM export_batch b JOIN company k ON k.id = b.company_id WHERE b.period = :p AND b.batch = :b"),
                            {"p": period, "b": batch}).one_or_none()
        if row is None:
            raise HTTPException(404, "export_not_found")
        return Response(bytes(row.content), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="ecritures_{row.tax_id}_{period:%Y-%m}_lot-{batch}.csv"'})

    return r
