"""Uploading invoices and following them until they are ready, held or duplicate."""
import json
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, text

import storage
from api.database import as_person
from api.reviews import current_run, last_review, prefilled, seen_in
from api.sessions import Person
from core.invoice_checks import CRITICAL, agree

LIST = """
    SELECT i.id, d.original_name AS file_name, d.received_at, i.state, i.held_reasons AS reasons, i.version,
           i.supplier_tax_id, s.name AS supplier_name, i.invoice_number, i.invoice_date, i.net, i.vat, i.stamp, i.total,
           i.rejected_for, i.reject_note, i.duplicate_of, o.original_name AS duplicate_of_name, d.media_type, d.page_count,
           (SELECT jsonb_object_agg(j.step, j.state) FROM workflow_job j WHERE j.run_id = r.run_id) AS steps
    FROM invoice i JOIN document d ON d.id = i.document_id
    LEFT JOIN supplier s ON s.tax_id = i.supplier_tax_id
    LEFT JOIN invoice t ON t.id = i.duplicate_of LEFT JOIN document o ON o.id = t.document_id
    LEFT JOIN LATERAL (SELECT run_id FROM workflow_job WHERE invoice_id = i.id ORDER BY id DESC LIMIT 1) r ON true"""


class Uploaded(BaseModel):
    id: UUID
    already_there: bool


class InvoiceRow(BaseModel):
    id: UUID
    file_name: str
    received_at: datetime
    state: str
    reasons: list[str]
    version: int
    supplier_tax_id: str | None
    supplier_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    net: int | None                 # every amount is in millimes
    vat: int | None
    stamp: int | None
    total: int | None
    rejected_for: str | None
    reject_note: str | None
    duplicate_of: UUID | None
    duplicate_of_name: str | None
    media_type: str
    page_count: int | None
    steps: dict[str, str] | None    # open, read_a, read_b, interpret, check: waiting, running, done or failed


class ReadingOut(BaseModel):
    value: Any                      # None: the reader was not certain
    seen: str | None
    page: int | None
    box: list[int] | None           # x0, y0, x1, y1 in ten-thousandths of the page


class FieldOut(BaseModel):
    field: str
    a: ReadingOut | None
    b: ReadingOut | None
    agreed: bool


class EntryLine(BaseModel):
    account: str
    label: str | None
    debit: int
    credit: int


class ProposalOut(BaseModel):
    lines: list[EntryLine]
    withholding: dict[str, Any]     # decided_by: rule or person. As if paid in full on paid_on
    reasons: dict[str, Any]         # where the account comes from, and every dated rule used


class PageOut(BaseModel):
    page: int
    width: int
    height: int


class ReviewOut(BaseModel):
    by: str
    at: datetime
    changes: dict[str, Any]         # each value the person changed: read, kept
    confirmed: list[str]


class ApprovalOut(BaseModel):
    by: str
    at: datetime


class ReversalOut(ApprovalOut):
    reason: str | None


class InvoiceOut(InvoiceRow):
    pages: list[PageOut]
    fields: list[FieldOut]
    form: dict[str, Any]            # what the review form starts with: agreed values only, or what a person typed
    account: str | None             # only a suggestion
    account_from: str | None        # person | history | nature
    words: str | None
    proposal: ProposalOut | None    # only for an invoice that passed every check. A person's review replaces the platform's entry
    review: ReviewOut | None
    approval: ApprovalOut | None
    reversals: list[ReversalOut]    # approvals of this invoice that were undone
    month_signed: ApprovalOut | None    # the valid signature of its month, which a new entry would cancel


class Again(BaseModel):
    version: int


def file_name(header: str) -> str:
    """The name is only shown, never used as a path."""
    name = "".join(ch for ch in unquote(header) if ch.isprintable()).replace("\\", "/").rsplit("/", 1)[-1].strip()
    return name[:200] or "sans nom"


def router(engine: Engine, files: Path, allowed: Callable[..., Person]) -> APIRouter:
    r = APIRouter(prefix="/v1/companies/{company}")

    Allowed = Annotated[Person, Depends(allowed)]

    def request_run(c: Connection, person: Person, company: UUID, invoice: UUID) -> None:
        c.execute(text("INSERT INTO workflow_job (firm_id, company_id, invoice_id, run_id, step) VALUES (:f, :c, :i, gen_random_uuid(), 'open')"),
                  {"f": person.firm_id, "c": company, "i": invoice})

    def store(person: Person, company: UUID, name: str, content: bytes) -> Uploaded:
        """The file first, then its record. A file without a record is harmless; the opposite is not."""
        sha, key, media = storage.save(files, person.firm_id, company, content)
        with as_person(engine, person.firm_id, person.id, company) as c:
            document = c.scalar(text("""INSERT INTO document (firm_id, company_id, sha256, storage_key, media_type, original_name)
                VALUES (:f, :c, :sha, :key, :media, :name) ON CONFLICT (company_id, sha256) DO NOTHING RETURNING id"""),
                {"f": person.firm_id, "c": company, "sha": sha, "key": key, "media": media, "name": name})
            if document is None:
                return Uploaded(already_there=True, id=c.scalar(
                    text("SELECT i.id FROM invoice i JOIN document d ON d.id = i.document_id WHERE d.sha256 = :sha"), {"sha": sha}))
            invoice = c.scalar(text("INSERT INTO invoice (firm_id, company_id, document_id) VALUES (:f, :c, :d) RETURNING id"),
                               {"f": person.firm_id, "c": company, "d": document})
            c.execute(text("SELECT audit('document.received', :i, CAST(:detail AS jsonb))"),
                      {"i": str(invoice), "detail": json.dumps({"sha256": sha})})
            request_run(c, person, company, invoice)
        return Uploaded(id=invoice, already_there=False)

    @r.post("/documents", status_code=201)
    async def upload(company: UUID, person: Allowed, request: Request, response: Response,
                     x_file_name: Annotated[str, Header(max_length=2000)] = "") -> Uploaded:
        """The body is the file itself. Sending the same file again changes nothing."""
        content = bytearray()
        async for part in request.stream():
            content += part
            if len(content) > storage.MAX_BYTES:
                raise HTTPException(413, "file_too_large")
        if storage.kind(bytes(content[:16])) is None:
            raise HTTPException(415, "file_type_not_accepted")
        out = await run_in_threadpool(store, person, company, file_name(x_file_name), bytes(content))
        if out.already_there:
            response.status_code = 200
        return out

    @r.get("/invoices")
    def invoices(company: UUID, person: Allowed) -> list[InvoiceRow]:
        with as_person(engine, person.firm_id, person.id, company) as c:
            return [InvoiceRow(**x._mapping) for x in c.execute(text(LIST + " ORDER BY d.received_at DESC, i.id LIMIT 500"))]

    @r.get("/invoices/{invoice}")
    def one_invoice(company: UUID, invoice: UUID, person: Allowed) -> InvoiceOut:
        with as_person(engine, person.firm_id, person.id, company) as c:
            row = c.execute(text(LIST + " WHERE i.id = :i"), {"i": invoice}).one_or_none()
            if row is None:
                raise HTTPException(404, "invoice_not_found")
            run = current_run(c, invoice)
            result = c.scalar(text("SELECT result FROM workflow_job WHERE run_id = :r AND step = 'check'"), {"r": run}) or {}
            seen, by = seen_in(c, run)
            review = last_review(c, run)
            proposal = review or c.execute(text("SELECT lines, withholding, reasons FROM proposal WHERE run_id = :r"), {"r": run}).one_or_none()
            labels = dict(c.execute(text("SELECT code, label FROM account")).all()) if proposal else {}
            pages = c.execute(text("""SELECT page, width, height FROM document_page p JOIN invoice i ON i.document_id = p.document_id
                WHERE i.id = :i ORDER BY page"""), {"i": invoice}).all()
            approval = c.execute(text("""SELECT e.id, u.full_name AS by, e.approved_at AS at FROM journal_entry e JOIN app_user u ON u.id = e.approved_by
                WHERE e.id IN (SELECT live_entry(:c, :i))"""), {"c": company, "i": invoice}).one_or_none()
            reversals = c.execute(text("""SELECT u.full_name AS by, e.approved_at AS at, e.reason FROM journal_entry e JOIN app_user u ON u.id = e.approved_by
                WHERE e.invoice_id = :i AND e.reverses IS NOT NULL ORDER BY e.approved_at"""), {"i": invoice}).all()
            signed = c.execute(text("""SELECT u.full_name AS by, s.signed_at AS at FROM sign_off s JOIN app_user u ON u.id = s.signed_by
                WHERE s.period = date_trunc('month', CAST(:d AS date))::date AND s.voided_at IS NULL"""), {"d": row.invoice_date}).one_or_none()
            # Once approved, the books themselves are shown, not what was suggested.
            lines = proposal.lines if proposal else []
            if approval:
                lines = [dict(x._mapping) for x in c.execute(text(
                    "SELECT account_code AS account, debit, credit FROM journal_line WHERE entry_id = :e ORDER BY id"), {"e": approval.id})]
        agreed = agree(seen["A"], seen["B"]).values
        names = [*CRITICAL, *sorted((by["A"].keys() | by["B"].keys()) - CRITICAL.keys())]
        out = lambda x: x and ReadingOut(value=x.value, seen=x.seen, page=x.page, box=x.box)
        return InvoiceOut(**row._mapping, account=result.get("account"), account_from=result.get("account_from"), words=result.get("words"),
                          pages=[PageOut(**p._mapping) for p in pages], form=review.typed if review else prefilled(seen, result),
                          review=review and ReviewOut(by=review.by, at=review.reviewed_at, changes=review.changes, confirmed=review.confirmed),
                          approval=approval and ApprovalOut(by=approval.by, at=approval.at), reversals=[ReversalOut(**x._mapping) for x in reversals],
                          month_signed=signed and ApprovalOut(**signed._mapping),
                          proposal=proposal and ProposalOut(lines=[EntryLine(**l, label=labels.get(l["account"])) for l in lines],
                                                            withholding=proposal.withholding, reasons=proposal.reasons),
                          fields=[FieldOut(field=f, a=out(by["A"].get(f)), b=out(by["B"].get(f)), agreed=f in agreed) for f in names])

    @r.post("/invoices/{invoice}/read-again", status_code=202)
    def read_again(company: UUID, invoice: UUID, person: Allowed, body: Again) -> None:
        """A held invoice goes through every step again, for example after a reader was down."""
        with as_person(engine, person.firm_id, person.id, company) as c:
            now = c.execute(text("SELECT state, version FROM invoice WHERE id = :i FOR UPDATE"), {"i": invoice}).one_or_none()
            if now is None:
                raise HTTPException(404, "invoice_not_found")
            if now.version != body.version:
                raise HTTPException(409, "version_changed")
            if now.state != "held":
                raise HTTPException(409, "invoice_not_held")
            c.execute(text("UPDATE invoice SET state = 'reading', held_reasons = '{}' WHERE id = :i"), {"i": invoice})
            request_run(c, person, company, invoice)

    return r
