"""What a person can do with an invoice, through the real API and database."""
import io
from datetime import date
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from core.invoice_checks import Supplier
from core.review import Typed, examine
from evaluation.readers.report import ANSWERS

TRADE, SERVICES, CAFE = "0000001AAM000", "0000002BAM000", "0000003CAM000"


def tnd(millimes):
    return "" if millimes is None else f"{millimes // 1000},{millimes % 1000:03}"


class Desk:
    """A person with one invoice open."""
    def __init__(self, office, file, run=True):
        self.office, self.company = office, ANSWERS[file]["company_tax_id"]
        self.id = office.send(file)
        if run:
            office.run()

    @property
    def now(self):
        return self.office.get(self.id, self.company)

    def body(self, **changes):
        """What the form sends when nothing but `changes` is touched."""
        now = self.now
        form = {k: v or "" for k, v in now["form"].items() if k in ("supplier_tax_id", "buyer_tax_id", "invoice_number", "invoice_date", "account")}
        rows = [{"rate": l["rate"], "base": tnd(l["base"]), "vat": tnd(l["vat"])} for l in now["form"]["vat_lines"]]
        return {"version": now["version"], **form, "vat_lines": rows, "stamp": tnd(now["form"]["stamp"]), "total": tnd(now["form"]["total"]),
                "deductible": True, **changes}

    def correct(self, **changes):
        return self.office.owner.patch(f"{self.office.url(self.company)}/invoices/{self.id}", json=self.body(**changes))

    def post(self, action, client=None, **body):
        return (client or self.office.owner).post(f"{self.office.url(self.company)}/invoices/{self.id}/{action}", json={"version": self.now["version"], **body})

    def approve(self):
        return self.post("approve", seconds=12)

    def entry(self):
        return self.office.sql("SELECT account_code, debit, credit FROM journal_line l JOIN journal_entry e ON e.id=l.entry_id WHERE e.invoice_id=%s ORDER BY l.id", self.id)


# Approve ----------------------------------------------------------------------------

def test_a_ready_invoice_is_approved_and_posted_as_shown(office):
    d = Desk(office, "comptoir/01.pdf")
    shown = [(l["account"], l["debit"], l["credit"]) for l in d.now["proposal"]["lines"]]
    assert d.approve().status_code == 204
    assert d.entry() == shown == [("607", 2_000_000, 0), ("4366", 380_000, 0), ("6654", 1_000, 0), ("401", 0, 2_381_000)]
    now = d.now
    assert (now["state"], now["approval"]["by"]) == ("approved", "Responsable Démo")
    assert office.sql("SELECT period, entry_date, label, proposal_id IS NOT NULL FROM journal_entry") == [
        (date.fromisoformat(now["invoice_date"]).replace(day=1), date.fromisoformat(now["invoice_date"]), f"Électro Exemple Import, facture {now['invoice_number']}", True)]
    assert office.sql("SELECT detail->>'outcome', detail->>'seconds' FROM audit_event WHERE action='review.finished' AND subject=%s", d.id) == [("approved", "12")]


def test_an_approval_counts_once_and_only_for_the_version_on_screen(office):
    d = Desk(office, "comptoir/01.pdf")
    version = d.now["version"]
    assert d.post("approve", version=version - 1, seconds=1).json() == {"error": "version_changed"}
    assert d.approve().status_code == 204
    assert d.post("approve", version=version, seconds=1).json() == {"error": "version_changed"}
    assert d.approve().json() == {"error": "wrong_state"}
    assert office.sql("SELECT count(*) FROM journal_entry") == [(1,)]


def test_a_held_or_duplicate_invoice_cannot_be_approved(office):
    for file in ("comptoir/07.pdf", "comptoir/02.pdf", "comptoir/12.jpg"):
        d = Desk(office, file)
        if d.now["state"] != "ready":
            assert d.approve().json() == {"error": "wrong_state"}
    assert office.sql("SELECT count(*) FROM journal_entry") == [(0,)]


def test_a_filed_month_takes_no_new_entry(office):
    d = Desk(office, "comptoir/01.pdf")
    firm, company, owner = office.sql("SELECT i.firm_id, i.company_id, u.id FROM invoice i, app_user u WHERE u.role='owner'")[0]
    month = date.fromisoformat(d.now["invoice_date"]).replace(day=1)
    with psycopg.connect(office.admin_url) as c:
        c.execute("ALTER TABLE period_filed DISABLE TRIGGER ALL")
        c.execute("INSERT INTO period_filed (firm_id, company_id, period, receipt_ref, filed_by) VALUES (%s,%s,%s,'r',%s)", (firm, company, month, owner))
        c.execute("ALTER TABLE period_filed ENABLE TRIGGER ALL")
    try:
        assert (d.approve().status_code, d.approve().json()) == (409, {"error": "month_closed"})
    finally:
        office.sql("TRUNCATE period_filed")


# Correct ----------------------------------------------------------------------------

def test_a_corrected_account_is_kept_only_after_approval_and_used_for_the_next_invoice(office):
    d = Desk(office, "comptoir/01.pdf")
    assert d.correct(account="606", always=True).status_code == 204
    now = d.now
    assert (now["state"], now["proposal"]["lines"][0]["account"], now["review"]["changes"]) == ("ready", "606", {"account": {"read": "607", "kept": "606"}})
    assert office.sql("SELECT count(*) FROM supplier WHERE usual_account IS NOT NULL") == [(0,)]       # nothing is learned from a draft
    assert d.approve().status_code == 204
    assert d.entry()[0] == ("606", 2_000_000, 0)
    other = Desk(office, "comptoir/07.pdf").now                # same supplier
    assert (other["account"], other["account_from"], other["state"]) == ("606", "person", "held")


def test_an_exception_does_not_change_the_usual_account(office):
    d = Desk(office, "comptoir/01.pdf")
    d.correct(account="606")
    d.approve()
    assert Desk(office, "comptoir/07.pdf").now["account"] is None       # two accounts used: no guess
    assert office.sql("SELECT account_code FROM past_purchase WHERE ref=%s", d.id) == [("606",)]


def test_divers_becomes_ready_when_a_person_chooses_the_account(office):
    d = Desk(office, "comptoir/10.jpg")
    assert d.now["form"]["account"] is None
    assert d.correct().json() == {"error": "invalid_values", "fields": {"account": "account"}}
    assert d.correct(account="401").json()["fields"] == {"account": "account"}
    assert d.correct(account="615").status_code == 204
    assert d.now["proposal"]["reasons"]["account"] == {"from": "choice", "words": None, "past": 1}
    assert d.approve().status_code == 204


def test_a_smudged_total_is_typed_by_a_person_and_must_add_up(office):
    d = Desk(office, "comptoir/11.pdf")
    right = ANSWERS["comptoir/11.pdf"]["fields"]["total"]
    assert d.now["form"]["total"] is None
    for typed in ("", "1.369", "1369", "-5,000", "1369,5"):
        assert d.correct(total=typed).json() == {"error": "invalid_values", "fields": {"total": "amount"}}
    assert d.correct(total=tnd(right + 1)).json()["reasons"] == ["total_mismatch"]
    assert d.now["state"] == "held"
    assert d.correct(total="1\u202f369,500").status_code == 204
    now = d.now
    assert (now["state"], now["total"], now["review"]["changes"]["total"]) == ("ready", right, {"read": None, "kept": right})


@pytest.mark.parametrize("file, reason", [("comptoir/07.pdf", "vat_mismatch"), ("comptoir/09.pdf", "unsupported_tax"),
                                          ("services/20.pdf", "wrong_company"), ("services/22.pdf", "vat_mismatch")])
def test_a_person_cannot_wave_a_wrong_invoice_through(office, file, reason):
    d = Desk(office, file)
    r = d.correct(account="607", confirmed=["unusual_amount", "cash_limit"], new_supplier={"name": "X"})
    assert (r.status_code, r.json()["error"]) == (422, "checks_failed") and reason in r.json()["reasons"]
    assert d.now["state"] == "held" and office.sql("SELECT count(*) FROM review") == [(0,)]


def test_a_cash_payment_over_the_limit_needs_a_named_confirmation(office):
    d = Desk(office, "comptoir/08.pdf")
    assert d.correct().json() == {"error": "checks_failed", "reasons": [], "to_confirm": ["cash_limit"]}
    assert d.correct(confirmed=["cash_limit"], deductible=False).status_code == 204
    now, answer = d.now, ANSWERS["comptoir/08.pdf"]["fields"]
    assert now["review"]["confirmed"] == ["cash_limit"]
    assert [(l["account"], l["debit"]) for l in now["proposal"]["lines"][:2]] == [("607", answer["net"] + answer["vat"]), ("6654", 1000)]    # no 4366


def test_a_new_supplier_is_named_by_a_person_then_known(office):
    d = Desk(office, "services/19.pdf")
    assert d.correct(account="623").json()["to_confirm"] == ["new_supplier"]
    assert d.correct(account="623", new_supplier={"name": "  "}).status_code == 422
    assert d.correct(account="623", new_supplier={"name": "Studio Exemple Affiches", "withholding_kind": "supplier_20"}).status_code == 204
    assert d.now["proposal"]["withholding"]["decided_by"] == "rule"
    assert office.sql("SELECT count(*) FROM supplier WHERE name LIKE 'Studio%%'") == [(0,)]
    assert d.approve().status_code == 204
    assert d.now["supplier_name"] == "Studio Exemple Affiches"
    assert office.sql("SELECT account_code FROM past_purchase p JOIN supplier s ON s.tax_id=p.supplier_tax_id AND s.company_id=p.company_id WHERE s.name LIKE 'Studio%%'") == [("623",)]


def test_an_unreadable_photo_can_be_typed_by_hand(office):
    """Nothing stops when the readers do."""
    d = Desk(office, "cafe/30.jpg")
    assert d.now["form"] == {"supplier_tax_id": None, "buyer_tax_id": None, "invoice_number": None, "invoice_date": None, "vat_lines": [], "stamp": None,
                             "total": None, "account": None}
    a = ANSWERS["cafe/30.jpg"]["fields"]
    assert len({x for x in (a["net"], a["vat"], a["total"])}) == 3
    rate = next(r for r in ("19", "13", "7") if abs(a["net"] * int(r) // 100 - a["vat"]) <= 1)
    r = d.correct(supplier_tax_id=" 0000115 R/A/M/000", buyer_tax_id=CAFE, invoice_number=a["invoice_number"], invoice_date=a["invoice_date"],
                  vat_lines=[{"rate": rate, "base": tnd(a["net"]), "vat": tnd(a["vat"])}], stamp=tnd(a["stamp"]), total=tnd(a["total"]), account="601")
    assert r.status_code == 204, r.text
    assert (d.now["supplier_tax_id"], d.approve().status_code) == ("0000115RAM000", 204)


def test_the_second_invoice_with_one_number_cannot_become_ready(office):
    first, copy = Desk(office, "comptoir/02.pdf"), Desk(office, "comptoir/12.jpg")
    assert copy.post("take-back").status_code == 204
    assert copy.now["reasons"] == ["not_duplicate"]
    number = first.now["invoice_number"]
    typed = {"account": "607", "buyer_tax_id": TRADE, "invoice_number": number.lower().replace("/", " / ")}
    assert "duplicate" in copy.correct(**typed).json()["reasons"]


def test_two_people_cannot_overwrite_each_other(office):
    d = Desk(office, "comptoir/01.pdf")
    old = d.body(account="606")
    assert d.correct(account="624").status_code == 204
    r = office.owner.patch(f"{office.url()}/invoices/{d.id}", json=old)
    assert (r.status_code, r.json()) == (409, {"error": "version_changed"})


def test_a_new_reading_replaces_an_old_correction(office):
    d = Desk(office, "comptoir/01.pdf")
    d.correct(account="606")
    d.post("take-back")
    assert d.post("read-again").status_code == 202
    office.run()
    assert (d.now["review"], d.now["proposal"]["lines"][0]["account"]) == (None, "607")


# Reject -------------------------------------------------------------------------------

def test_rejecting_an_invoice_brings_its_copies_back(office):
    first, copy = Desk(office, "comptoir/02.pdf"), Desk(office, "comptoir/12.jpg")
    assert copy.now["state"] == "duplicate"
    assert first.post("reject", reason="unreadable", seconds=3).json() == {"copies_back": 1}
    assert (first.now["state"], first.now["rejected_for"]) == ("rejected", "unreadable")
    assert (copy.now["state"], copy.now["reasons"]) == ("held", ["original_rejected"])


def test_a_rejection_can_be_undone_and_other_needs_a_note(office):
    d = Desk(office, "comptoir/07.pdf")
    assert d.post("reject", reason="other", note="  ", seconds=3).json() == {"error": "note_missing"}
    assert d.post("reject", reason="other", note="Facture à refaire", seconds=3).status_code == 200
    assert d.now["reject_note"] == "Facture à refaire"
    assert d.post("take-back").status_code == 204
    assert (d.now["state"], d.now["reasons"], d.now["rejected_for"]) == ("held", ["reopened"], None)


def test_an_approved_invoice_cannot_be_rejected_or_taken_back(office):
    d = Desk(office, "comptoir/01.pdf")
    d.approve()
    for r in (d.post("reject", reason="duplicate", seconds=1), d.post("take-back"), d.correct(account="606")):
        assert (r.status_code, r.json()) == (409, {"error": "wrong_state"})


# Lists and pictures ---------------------------------------------------------------------

def test_the_inbox_puts_doubts_first_then_large_amounts(office):
    for f in ("comptoir/01.pdf", "comptoir/02.pdf", "comptoir/06.pdf", "comptoir/07.pdf", "services/19.pdf", "comptoir/12.jpg"):
        office.send(f)
    office.run()
    rows = office.owner.get("/v1/inbox").json()
    assert [r["file_name"][-6:] for r in rows][2:] == ["01.pdf", "02.pdf", "06.pdf"]
    assert {r["file_name"][-6:] for r in rows[:2]} == {"07.pdf", "19.pdf"} and all(r["reasons"] for r in rows[:2])
    assert {r["company_name"] for r in office.assistant.get("/v1/inbox").json()} == {"Comptoir Démo Négoce"}


def test_the_board_counts_each_company_apart(office):
    d = Desk(office, "comptoir/01.pdf")
    d.approve()
    Desk(office, "services/19.pdf")
    board = {b["tax_id"]: b["states"] for b in office.owner.get("/v1/board").json()}
    assert board == {TRADE: {"approved": 1}, SERVICES: {"held": 1}, CAFE: {}}
    assert [b["tax_id"] for b in office.assistant.get("/v1/board").json()] == [TRADE]


def test_the_page_is_shown_as_a_picture_made_by_the_worker(office):
    d = Desk(office, "cafe/30.jpg")
    assert [p["page"] for p in d.now["pages"]] == [0]
    r = office.owner.get(f"{office.url(CAFE)}/invoices/{d.id}/pages/0")
    assert r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).size == (d.now["pages"][0]["width"], d.now["pages"][0]["height"])
    assert office.owner.get(f"{office.url(CAFE)}/invoices/{d.id}/pages/1").status_code == 404


def test_nothing_of_this_works_without_access(office):
    d = Desk(office, "services/19.pdf")
    base = f"{office.url(SERVICES)}/invoices/{d.id}"
    for client, code in ((office.assistant, 403), (TestClient(office.app), 401)):
        assert client.patch(base, json=d.body()).status_code == code
        assert client.get(f"{base}/pages/0").status_code == code
        assert client.get(f"{office.url(SERVICES)}/accounts").status_code == code
        for action, body in (("approve", {"seconds": 1}), ("reject", {"seconds": 1, "reason": "duplicate"}), ("take-back", {}), ("reverse", {"reason": "x"})):
            assert client.post(f"{base}/{action}", json={"version": 1, **body}).status_code == code
    wrong = f"{office.url(TRADE)}/invoices/{d.id}"             # right person, wrong company
    assert office.owner.get(f"{wrong}/pages/0").status_code == 404
    assert office.owner.post(f"{wrong}/approve", json={"version": 1, "seconds": 1}).status_code == 404


def test_the_database_keeps_reviews_honest(office, logins):
    d = Desk(office, "comptoir/01.pdf")
    d.correct(account="606")
    firm, company = office.sql("SELECT firm_id, company_id FROM review")[0]
    owner, other = (office.sql("SELECT id FROM app_user WHERE role=%s", r)[0][0] for r in ("owner", "assistant"))
    with pytest.raises(psycopg.Error, match="append-only"):
        office.sql("UPDATE review SET lines='[1,2]'")

    def attempt(kind, role, q, *args):
        with psycopg.connect(logins[kind]) as c:
            c.execute(f"SET LOCAL ROLE {role}")
            for k, v in (("firm_id", firm), ("company_id", company), ("user_id", owner)):
                c.execute("SELECT set_config(%s,%s,true)", (f"app.{k}", str(v)))
            c.execute(q, args)
    review = "INSERT INTO review (firm_id, company_id, invoice_id, run_id, reviewed_by, typed, changes, confirmed, lines, withholding, reasons, engine_versions) " \
             "VALUES (%s,%s,%s,%s,%s,'{}','{}','{}','[1,2]','{}','{}','{}')"
    with pytest.raises(psycopg.Error, match="row-level security"):
        attempt("api", "app_human", review, firm, company, d.id, uuid4(), other)        # in someone else's name
    for q in (review.replace("%s", "NULL"), "SELECT * FROM review", "UPDATE supplier SET usual_account='606'",
              "UPDATE invoice SET rejected_for='x'", "INSERT INTO supplier (tax_id) VALUES ('x')"):
        with pytest.raises(psycopg.Error, match="permission denied"):
            attempt("worker", "app_worker", q)


# Rules ------------------------------------------------------------------------------------

def typed(**k):
    return Typed(**({"supplier_tax_id": "0000101BAM000", "buyer_tax_id": TRADE, "invoice_number": "1", "invoice_date": date(2027, 1, 5),
                     "vat_lines": (("19", 1_000_000, 190_000), ("7", 100_000, 7_000)), "stamp": 1000, "total": 1_298_000, "account": "607", "deductible": True} | k))


def look(t, supplier=Supplier((("607", 1_000_000),)), confirmed=(), **k):
    return examine(t, TRADE, date(2027, 1, 20), supplier, set(confirmed), **k)


def test_several_rates_make_one_entry():
    found = look(typed())
    assert [(l["account"], l["debit"], l["credit"]) for l in found.proposal.lines] == [("607", 1_100_000, 0), ("4366", 197_000, 0), ("6654", 1000, 0), ("401", 0, 1_298_000)]
    assert [r["code"] for r in found.proposal.reasons["rules"]] == ["vat.standard", "vat.reduced_7", "stamp.invoice"]


@pytest.mark.parametrize("change, reason", [({"total": 1_298_001}, "total_mismatch"), ({"invoice_date": date(2027, 1, 21)}, "future_date"),
    ({"supplier_tax_id": "123"}, "supplier_tax_id_format"), ({"buyer_tax_id": SERVICES}, "wrong_company"), ({"invoice_number": " "}, "number_missing"),
    ({"invoice_date": date(2010, 1, 1)}, "rule_missing"), ({"stamp": 600, "total": 1_297_600}, "stamp_mismatch"),
    ({"vat_lines": (("19", 1_000_000, 0),), "total": 1_001_000}, "vat_mismatch"), ({"vat_lines": (("0", 1_000_000, 0),), "total": 1_001_000}, "rule_missing")])
def test_typed_values_meet_the_same_rules(change, reason):
    found = look(typed(**change), confirmed=("new_supplier", "unusual_amount", "cash_limit"))
    assert reason in found.blocking and found.proposal is None


def test_an_unusual_amount_waits_for_a_confirmation():
    small = Supplier((("607", 10_000),))
    assert (look(typed(), small).to_confirm, look(typed(), small).proposal) == (["unusual_amount"], None)
    assert look(typed(), small, ["unusual_amount"]).proposal
