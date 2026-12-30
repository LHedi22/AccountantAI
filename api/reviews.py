"""What a person does with an invoice: look at the page, correct, approve, reject, take it back, or undo an approval.

Every action carries the version of the invoice that the person had on screen. If it changed since, nothing is done."""
import json
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Connection, Engine, Row, text

from api.database import as_person
from api.sessions import Person
from core import invoice_checks, proposal
from core.invoice_checks import Seen, Supplier, agree, per_rate, same_number
from core.money_rules import Rule, parse_tnd
from core.review import NOT_EXPENSES, VERSION, Typed, changes, examine, tidy_tax_id

Kind = Literal["supplier_20", "supplier_10", "supplier_other", "rent", "fees_3", "fees_10"]
WAITING = "SELECT i.id, d.original_name AS file_name, d.received_at, i.state, i.held_reasons AS reasons, s.name AS supplier_name, " \
          "i.supplier_tax_id, i.invoice_number, i.invoice_date, i.total FROM invoice i JOIN document d ON d.id = i.document_id " \
          "LEFT JOIN supplier s ON s.tax_id = i.supplier_tax_id WHERE i.state IN ('held','ready')"
TAKEN_BACK = {"ready": "set_aside", "duplicate": "not_duplicate", "rejected": "reopened"}


class InboxRow(BaseModel):
    id: UUID
    company_id: UUID
    company_name: str
    file_name: str
    received_at: datetime
    state: str
    reasons: list[str]
    supplier_tax_id: str | None
    supplier_name: str | None
    invoice_number: str | None
    invoice_date: date | None
    total: int | None


class AccountOut(BaseModel):
    code: str
    label: str


class VatIn(BaseModel):
    rate: Literal["19", "13", "7", "0"]
    base: str = Field(max_length=40)        # amounts arrive as typed, and only parse_tnd reads them
    vat: str = Field(max_length=40)


class NewSupplier(BaseModel):
    name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    withholding_kind: Kind | None = None    # None: to be decided at payment


class Correction(BaseModel):
    version: int
    supplier_tax_id: str = Field(max_length=40)
    buyer_tax_id: str = Field(max_length=40)
    invoice_number: str = Field(max_length=60)
    invoice_date: date
    vat_lines: list[VatIn] = Field(min_length=1, max_length=8)
    stamp: str = Field(max_length=40)
    total: str = Field(max_length=40)
    account: str = Field(max_length=20)
    deductible: bool
    always: bool = False                    # use this account for the next invoices of this supplier
    new_supplier: NewSupplier | None = None
    confirmed: list[Literal["unusual_amount", "cash_limit"]] = []


class Approval(BaseModel):
    version: int
    seconds: int = Field(ge=0, le=86_400)   # time spent on the page, as the browser measured it


class Rejection(Approval):
    reason: Literal["supplier_error", "wrong_company", "duplicate", "unreadable", "not_an_invoice", "other"]
    note: str = Field(default="", max_length=500)


class Version(BaseModel):
    version: int


class Reversal(Version):
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


# Reading -------------------------------------------------------------------------

def current_run(c: Connection, invoice: UUID) -> UUID | None:
    return c.scalar(text("SELECT run_id FROM workflow_job WHERE invoice_id = :i ORDER BY id DESC LIMIT 1"), {"i": invoice})


def last_review(c: Connection, run: UUID | None) -> Row | None:
    return c.execute(text("""SELECT r.*, u.full_name AS by FROM review r JOIN app_user u ON u.id = r.reviewed_by
        WHERE r.run_id = :r ORDER BY r.id DESC LIMIT 1"""), {"r": run}).one_or_none()


def seen_in(c: Connection, run: UUID | None) -> tuple[dict[str, dict[str, Seen]], dict[str, dict[str, Row]]]:
    """What each reader saw in this run, for the checks and as stored."""
    rows: dict[str, dict[str, Row]] = {"A": {}, "B": {}}
    for x in c.execute(text("""SELECT reader, field, value, seen, page,
            CASE WHEN box IS NOT NULL THEN ARRAY[lower(box[1]), lower(box[2]), upper(box[1]) - 1, upper(box[2]) - 1] END AS box
            FROM field_reading WHERE run_id = :r"""), {"r": run}):
        rows[x.reader][x.field] = x
    return {k: {f: Seen(x.value, x.seen or "", x.box is not None and x.page is not None) for f, x in v.items()} for k, v in rows.items()}, rows


def prefilled(seen: dict[str, dict[str, Seen]], result: dict) -> dict[str, Any]:
    """The review form before anyone touched it. A value is there only if both readers agree on it."""
    v = agree(seen["A"], seen["B"]).values
    split, vat = per_rate(seen["A"], seen["B"], v) or {}, json.loads(v.get("vat", "{}"))
    return {**{k: v.get(k) for k in ("supplier_tax_id", "buyer_tax_id", "invoice_number", "invoice_date")},
            "vat_lines": [{"rate": r, "base": split.get(r), "vat": vat.get(r)} for r in sorted(split.keys() | vat.keys(), key=int, reverse=True)],
            **{k: int(v[k]) if k in v else None for k in ("stamp", "total")}, "account": result.get("account")}


def waiting(c: Connection, company: UUID, name: str) -> list[InboxRow]:
    return [InboxRow(**x._mapping, company_id=company, company_name=name) for x in c.execute(text(WAITING))]


def in_order(rows: list[InboxRow]) -> list[InboxRow]:
    """Held first, those with the most doubts at the top. Then large amounts."""
    return sorted(rows, key=lambda x: (x.state != "held", -len(x.reasons) if x.state == "held" else 0, -(x.total or 0), x.received_at, str(x.id)))


# Parts of actions -------------------------------------------------------------------

def locked(c: Connection, company: UUID, invoice: UUID, version: int, *states: str) -> Row:
    """The invoice, if it is still as the person saw it. Shares the worker's lock, so no copy is being checked meanwhile."""
    c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:c, 5))"), {"c": str(company)})
    now = c.execute(text("""SELECT state, version, supplier_tax_id, invoice_number, invoice_date, net FROM invoice WHERE id = :i FOR UPDATE"""),
                    {"i": invoice}).one_or_none()
    if now is None:
        raise HTTPException(404, "invoice_not_found")
    if now.version != version:
        raise HTTPException(409, "version_changed")
    if now.state not in states:
        raise HTTPException(409, "wrong_state")
    return now


def rules_in(c: Connection) -> list[Rule]:
    return [Rule(*x) for x in c.execute(text("SELECT code, lower(valid), upper(valid), "
            "CAST(coalesce(params->'bp', params->'millimes') AS bigint), source_ref FROM tax_rule WHERE status = 'active'"))]


def supplier_in(c: Connection, tax_id: str) -> Supplier | None:
    row = c.execute(text("SELECT vat_rule, withholding_kind, usual_account FROM supplier WHERE tax_id = :t"), {"t": tax_id}).one_or_none()
    past = c.execute(text("SELECT account_code, net FROM past_purchase WHERE supplier_tax_id = :t ORDER BY ref"), {"t": tax_id}).all()
    return Supplier(tuple(map(tuple, past)), *row) if row else None


def note_time(c: Connection, invoice: UUID, outcome: str, seconds: int) -> None:
    c.execute(text("SELECT audit('review.finished', :i, CAST(:d AS jsonb))"),
              {"i": str(invoice), "d": json.dumps({"outcome": outcome, "seconds": seconds})})


def router(engine: Engine, today: Callable[[], date], allowed: Callable[..., Person]) -> APIRouter:
    r = APIRouter(prefix="/v1/companies/{company}")
    Allowed = Annotated[Person, Depends(allowed)]

    @r.get("/accounts")
    def accounts(company: UUID, person: Allowed) -> list[AccountOut]:
        """The accounts that a purchase may go to."""
        with as_person(engine, person.firm_id, person.id, company) as c:
            return [AccountOut(**x._mapping) for x in c.execute(text("SELECT code, label FROM account ORDER BY code")) if x.code not in NOT_EXPENSES]

    @r.get("/invoices/{invoice}/pages/{page}")
    def page_picture(company: UUID, invoice: UUID, page: int, person: Allowed) -> Response:
        with as_person(engine, person.firm_id, person.id, company) as c:
            jpeg = c.scalar(text("SELECT jpeg FROM document_page p JOIN invoice i ON i.document_id = p.document_id WHERE i.id = :i AND p.page = :n"),
                            {"i": invoice, "n": page})
        if jpeg is None:
            raise HTTPException(404, "page_not_found")
        return Response(bytes(jpeg), media_type="image/jpeg")

    @r.patch("/invoices/{invoice}")
    def correct(company: UUID, invoice: UUID, person: Allowed, body: Correction):
        """Checks what the person typed. If every check passes, the invoice becomes ready with a new entry, still to be approved."""
        wrong, amounts = {}, {}
        typed_amounts = {"stamp": body.stamp, "total": body.total}
        for n, line in enumerate(body.vat_lines):
            typed_amounts |= {f"vat_lines.{n}.base": line.base, f"vat_lines.{n}.vat": line.vat}
        for name, value in typed_amounts.items():
            try:
                amounts[name] = parse_tnd(value)
            except ValueError:
                wrong[name] = "amount"
        with as_person(engine, person.firm_id, person.id, company) as c:
            locked(c, company, invoice, body.version, "held", "ready")
            if body.account in NOT_EXPENSES or not c.scalar(text("SELECT count(*) FROM account WHERE code = :a"), {"a": body.account}):
                wrong["account"] = "account"
            if wrong:
                return JSONResponse({"error": "invalid_values", "fields": wrong}, 422)
            typed = Typed(tidy_tax_id(body.supplier_tax_id), tidy_tax_id(body.buyer_tax_id), " ".join(body.invoice_number.split()), body.invoice_date,
                          tuple((l.rate, amounts[f"vat_lines.{n}.base"], amounts[f"vat_lines.{n}.vat"]) for n, l in enumerate(body.vat_lines)),
                          amounts["stamp"], amounts["total"], body.account, body.deductible)
            run = current_run(c, invoice)
            seen, _ = seen_in(c, run)
            result = c.scalar(text("SELECT result FROM workflow_job WHERE run_id = :r AND step = 'check'"), {"r": run}) or {}
            supplier = supplier_in(c, typed.supplier_tax_id)
            twins = c.scalars(text("""SELECT invoice_number FROM invoice WHERE supplier_tax_id = :t AND id <> :i
                AND state IN ('ready','approved','exported')"""), {"t": typed.supplier_tax_id, "i": invoice}).all()
            confirmed = {*body.confirmed, *(["new_supplier"] if body.new_supplier else [])}
            before, kept_account = prefilled(seen, result), typed.account == result.get("account")
            why = {"from": result["account_from"] if kept_account else "choice", "words": result.get("words") if kept_account else None,
                   "past": sum(a == typed.account for a, _ in supplier.past) if supplier else 0}
            found = examine(typed, c.scalar(text("SELECT tax_id FROM company WHERE id = :c"), {"c": company}), today(), supplier, confirmed,
                            new_kind=body.new_supplier.withholding_kind if body.new_supplier else None,
                            twin=any(same_number(n) == same_number(typed.invoice_number) for n in twins),
                            levy=any("fodec" in s for s in seen.values()),
                            cash=any(s["paid_in_cash"].value for s in seen.values() if "paid_in_cash" in s), why=why, rules=rules_in(c))
            if found.proposal is None:
                return JSONResponse({"error": "checks_failed", "reasons": found.blocking, "to_confirm": found.to_confirm}, 422)
            form = {"supplier_tax_id": typed.supplier_tax_id, "buyer_tax_id": typed.buyer_tax_id, "invoice_number": typed.invoice_number,
                    "invoice_date": typed.invoice_date.isoformat(), "vat_lines": [{"rate": a, "base": b, "vat": v} for a, b, v in typed.vat_lines],
                    "stamp": typed.stamp, "total": typed.total, "account": typed.account}
            changed = changes(before, form) | changes({"deductible": True}, {"deductible": typed.deductible})
            form |= {"deductible": typed.deductible, "always": body.always,
                     "new_supplier": body.new_supplier.model_dump() if body.new_supplier and supplier is None else None}
            c.execute(text("""INSERT INTO review (firm_id, company_id, invoice_id, run_id, reviewed_by, typed, changes, confirmed, lines, withholding, reasons, engine_versions)
                VALUES (:f, :c, :i, :r, :u, CAST(:typed AS jsonb), CAST(:changes AS jsonb), :confirmed, CAST(:lines AS jsonb), CAST(:withholding AS jsonb),
                        CAST(:reasons AS jsonb), CAST(:versions AS jsonb))"""),
                {"f": person.firm_id, "c": company, "i": invoice, "r": run, "u": person.id, "confirmed": found.to_confirm,
                 "typed": json.dumps(form), "changes": json.dumps(changed), "lines": json.dumps(found.proposal.lines),
                 "withholding": json.dumps(found.proposal.withholding), "reasons": json.dumps(found.proposal.reasons),
                 "versions": json.dumps({"checks": invoice_checks.VERSION, "proposal": proposal.VERSION, "review": VERSION})})
            c.execute(text("""UPDATE invoice SET state = 'ready', held_reasons = '{}', supplier_tax_id = :supplier, invoice_number = :number,
                invoice_date = :day, net = :net, vat = :vat, stamp = :stamp, total = :total WHERE id = :i"""),
                {"i": invoice, "supplier": typed.supplier_tax_id, "number": typed.invoice_number, "day": typed.invoice_date,
                 "net": typed.net, "vat": typed.vat, "stamp": typed.stamp, "total": typed.total})
            c.execute(text("SELECT audit('invoice.corrected', :i, CAST(:d AS jsonb))"),
                      {"i": str(invoice), "d": json.dumps({"changes": changed, "confirmed": found.to_confirm})})
        return Response(status_code=204)

    @r.post("/invoices/{invoice}/approve", status_code=204)
    def approve(company: UUID, invoice: UUID, person: Allowed, body: Approval) -> None:
        """Posts exactly the entry that was on screen, in the name of the person signed in."""
        with as_person(engine, person.firm_id, person.id, company) as c:
            now = locked(c, company, invoice, body.version, "ready")
            run = current_run(c, invoice)
            review = last_review(c, run)
            suggested = c.execute(text("SELECT id, lines FROM proposal WHERE run_id = :r"), {"r": run}).one_or_none()
            lines, period = (review or suggested).lines, now.invoice_date.replace(day=1)
            if c.scalar(text("SELECT count(*) FROM period_filed WHERE period = :p"), {"p": period}):
                raise HTTPException(409, "month_closed")
            if review and (new := review.typed["new_supplier"]):
                c.execute(text("""INSERT INTO supplier (firm_id, company_id, tax_id, name, withholding_kind) VALUES (:f, :c, :t, :n, :k)
                    ON CONFLICT DO NOTHING"""), {"f": person.firm_id, "c": company, "t": now.supplier_tax_id, "n": new["name"].strip(), "k": new["withholding_kind"]})
            name = c.scalar(text("SELECT name FROM supplier WHERE tax_id = :t"), {"t": now.supplier_tax_id})
            entry = uuid4()
            # After an approval was undone, the new entry names the one it replaces.
            replaced = c.scalar(text("""SELECT id FROM journal_entry e WHERE invoice_id = :i AND reverses IS NULL
                AND NOT EXISTS (SELECT 1 FROM journal_entry n WHERE n.corrects = e.id)"""), {"i": invoice})
            c.execute(text("""INSERT INTO journal_entry (id, firm_id, company_id, period, entry_date, journal, label, invoice_id, proposal_id, approved_by, corrects)
                VALUES (:e, :f, :c, :p, :day, 'ACH', :label, :i, :proposal, :u, :replaced)"""),
                {"replaced": replaced, "e": entry, "f": person.firm_id, "c": company, "p": period, "day": now.invoice_date, "i": invoice, "u": person.id,
                 "label": f"{name}, facture {now.invoice_number}", "proposal": suggested.id if suggested else None})
            for line in lines:
                c.execute(text("""INSERT INTO journal_line (firm_id, company_id, entry_id, account_code, debit, credit)
                    VALUES (:f, :c, :e, :account, :debit, :credit)"""), {"f": person.firm_id, "c": company, "e": entry, **line})
            c.execute(text("UPDATE invoice SET state = 'approved' WHERE id = :i"), {"i": invoice})
            # What the next invoices of this supplier will be compared with. The first line of the entry is the expense.
            c.execute(text("""INSERT INTO past_purchase (firm_id, company_id, supplier_tax_id, ref, account_code, net) VALUES (:f, :c, :t, :i, :a, :n)"""),
                      {"f": person.firm_id, "c": company, "t": now.supplier_tax_id, "i": str(invoice), "a": lines[0]["account"], "n": now.net})
            if review and review.typed["always"]:
                c.execute(text("UPDATE supplier SET usual_account = :a WHERE tax_id = :t"), {"a": lines[0]["account"], "t": now.supplier_tax_id})
            note_time(c, invoice, "approved", body.seconds)

    @r.post("/invoices/{invoice}/reject")
    def reject(company: UUID, invoice: UUID, person: Allowed, body: Rejection) -> dict[str, int]:
        """Copies that were set aside because of this invoice come back to a person, or the real invoice could be lost."""
        note = body.note.strip()
        if body.reason == "other" and not note:
            raise HTTPException(422, "note_missing")
        with as_person(engine, person.firm_id, person.id, company) as c:
            locked(c, company, invoice, body.version, "held", "ready")
            c.execute(text("UPDATE invoice SET state = 'rejected', rejected_for = :why, reject_note = :note WHERE id = :i"),
                      {"i": invoice, "why": body.reason, "note": note or None})
            back = c.execute(text("UPDATE invoice SET state = 'held', held_reasons = '{original_rejected}' WHERE duplicate_of = :i AND state = 'duplicate'"),
                             {"i": invoice}).rowcount
            note_time(c, invoice, "rejected", body.seconds)
        return {"copies_back": back}

    @r.post("/invoices/{invoice}/take-back", status_code=204)
    def take_back(company: UUID, invoice: UUID, person: Allowed, body: Version) -> None:
        """A ready, duplicate or rejected invoice returns to the held ones."""
        with as_person(engine, person.firm_id, person.id, company) as c:
            now = locked(c, company, invoice, body.version, *TAKEN_BACK)
            c.execute(text("UPDATE invoice SET state = 'held', held_reasons = ARRAY[:why], rejected_for = NULL, reject_note = NULL WHERE id = :i"),
                      {"i": invoice, "why": TAKEN_BACK[now.state]})

    @r.post("/invoices/{invoice}/reverse", status_code=204)
    def reverse(company: UUID, invoice: UUID, person: Allowed, body: Reversal) -> None:
        """Undoes an approval. Nothing is erased: a mirror entry of the same day cancels the first one, and a person gets the invoice back.
        The database also forgets what this approval taught, and cancels the signature of the month."""
        if person.role not in ("owner", "senior"):
            raise HTTPException(403, "role_not_allowed")
        with as_person(engine, person.firm_id, person.id, company) as c:
            locked(c, company, invoice, body.version, "approved", "exported")
            old = c.execute(text("SELECT * FROM journal_entry WHERE id IN (SELECT live_entry(:c, :i))"), {"c": company, "i": invoice}).one()
            if c.scalar(text("SELECT count(*) FROM period_filed WHERE period = :p"), {"p": old.period}):
                raise HTTPException(409, "month_closed")
            entry = uuid4()
            c.execute(text("""INSERT INTO journal_entry (id, firm_id, company_id, period, entry_date, journal, label, invoice_id, approved_by, reverses, reason)
                VALUES (:e, :f, :c, :p, :day, :journal, :label, :i, :u, :old, :reason)"""),
                {"e": entry, "f": person.firm_id, "c": company, "p": old.period, "day": old.entry_date, "journal": old.journal,
                 "label": f"Annulation : {old.label}", "i": invoice, "u": person.id, "old": old.id, "reason": body.reason.strip()})
            c.execute(text("""INSERT INTO journal_line (firm_id, company_id, entry_id, account_code, debit, credit)
                SELECT firm_id, company_id, :e, account_code, credit, debit FROM journal_line WHERE entry_id = :old ORDER BY id"""), {"e": entry, "old": old.id})
            c.execute(text("UPDATE invoice SET state = 'held', held_reasons = '{entry_reversed}' WHERE id = :i"), {"i": invoice})

    return r
