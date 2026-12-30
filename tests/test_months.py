"""Undoing an approval, verifying a month, signing it and exporting it, through the real API and database."""
import csv
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from fastapi.testclient import TestClient

from core.export import Entry, harmless, plain, to_csv
from office import PASSWORD
from test_review import SERVICES, TRADE, Desk

DECEMBER = "2026-12"


class Month:
    def __init__(self, office, company=TRADE, month=DECEMBER):
        self.office, self.url = office, f"{office.url(company)}/months"
        self.month = month

    def see(self, client=None):
        r = (client or self.office.owner).get(f"{self.url}/{self.month}/verification")
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, action, client=None, **body):
        return (client or self.office.owner).post(f"{self.url}/{self.month}/{action}", json=body)

    def check_sample(self, client=None):
        page = self.see()
        for x in page["sample"]:
            assert self.post(f"sample/{x['id']}", client, snapshot=page["snapshot"]).status_code == 204
        return page["snapshot"]

    def sign(self, snapshot=None, password=PASSWORD, client=None):
        return self.post("sign", client, snapshot=snapshot or self.see()["snapshot"], password=password)

    def signed(self):
        assert self.sign(self.check_sample()).status_code == 204

    def rows(self, batch):
        r = self.office.owner.get(f"{self.url}/{self.month}/exports/{batch}")
        assert r.content.startswith(b"\xef\xbb\xbf")
        return list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))


@pytest.fixture
def office(office):
    office.sql("TRUNCATE login_attempt")
    return office


def approved(office, *files):
    out = [Desk(office, f, run=False) for f in files]
    office.run()
    for d in out:
        assert d.approve().status_code == 204
    return out


# Undoing an approval ------------------------------------------------------------------

def test_an_approval_is_undone_by_a_mirror_entry_then_corrected(office):
    d, = approved(office, "comptoir/01.pdf")
    assert d.post("reverse", reason=" Mauvais compte ").status_code == 204
    now = d.now
    assert (now["state"], now["reasons"], now["approval"]) == ("held", ["entry_reversed"], None)
    assert [(r["by"], r["reason"]) for r in now["reversals"]] == [("Responsable Démo", "Mauvais compte")]
    assert d.entry()[4:] == [("607", 0, 2_000_000), ("4366", 0, 380_000), ("6654", 0, 1_000), ("401", 2_381_000, 0)]
    assert d.approve().json() == {"error": "wrong_state"}                    # it must be looked at again
    assert d.correct(account="606").status_code == 204
    assert d.approve().status_code == 204
    first, back, new = office.sql("SELECT id, reverses, corrects, label, entry_date FROM journal_entry ORDER BY approved_at")
    assert (back[1], new[2], back[3], back[4]) == (first[0], first[0], f"Annulation : {first[3]}", first[4])
    assert [(l["account"], l["debit"]) for l in d.now["proposal"]["lines"]][0] == ("606", 2_000_000)
    assert d.post("reverse", reason="Encore").status_code == 204             # and again, any number of times
    d.correct(account="607")
    assert d.approve().status_code == 204
    assert office.sql("SELECT account_code, sum(debit)-sum(credit) FROM journal_line GROUP BY 1 HAVING sum(debit)<>sum(credit) ORDER BY 1") == [
        ("401", -2_381_000), ("4366", 380_000), ("607", 2_000_000), ("6654", 1000)]


def test_a_wrong_approval_teaches_nothing(office):
    d = Desk(office, "comptoir/01.pdf")
    d.correct(account="606", always=True)
    d.approve()
    assert office.sql("SELECT usual_account FROM supplier WHERE usual_account IS NOT NULL") == [("606",)]
    before = office.sql("SELECT count(*) FROM past_purchase")[0][0]
    d.post("reverse", reason="Mauvais compte")
    assert office.sql("SELECT count(*) FROM past_purchase") == [(before - 1,)]
    assert office.sql("SELECT count(*) FROM supplier WHERE usual_account IS NOT NULL") == [(0,)]
    other = Desk(office, "comptoir/07.pdf").now                               # same supplier
    assert (other["account"], other["account_from"]) == ("607", "history")


def test_a_reversal_needs_a_reason_the_right_person_and_the_version_on_screen(office):
    d, = approved(office, "comptoir/01.pdf")
    version = d.now["version"]
    assert d.post("reverse", reason="  ").status_code == 422
    assert d.post("reverse", office.assistant, reason="x").json() == {"error": "role_not_allowed"}
    assert d.post("reverse", version=version - 1, reason="x").json() == {"error": "version_changed"}
    assert d.post("reverse", reason="x").status_code == 204
    assert d.post("reverse", version=version, reason="x").json() == {"error": "version_changed"}
    assert d.post("reverse", reason="x").json() == {"error": "wrong_state"}
    assert office.sql("SELECT count(*) FROM journal_entry") == [(2,)]


def test_an_undone_invoice_can_be_rejected_and_its_copy_takes_its_place(office):
    first, = approved(office, "comptoir/02.pdf")
    copy = Desk(office, "comptoir/12.jpg")
    assert copy.now["state"] == "duplicate"
    first.post("reverse", reason="Photo plus lisible")
    assert first.post("reject", reason="unreadable", seconds=1).json() == {"copies_back": 1}
    assert copy.now["state"] == "held"


# Verification ---------------------------------------------------------------------------

def test_the_page_shows_everything_that_is_signed(office):
    approved(office, "comptoir/01.pdf", "comptoir/03.pdf")
    cash, wrong, copied = Desk(office, "comptoir/08.pdf"), Desk(office, "comptoir/07.pdf"), None
    cash.correct(confirmed=["cash_limit"], deductible=False)
    cash.approve()
    wrong.post("reject", reason="supplier_error", note="TVA à 330", seconds=8)
    page = Month(office).see()
    assert (page["entries"], len(page["invoices"]), page["open"], page["agrees"], page["over"]) == (3, 3, [], True, True)
    accounts = {a["code"]: (a["debit"], a["credit"]) for a in page["accounts"]}
    assert accounts == {"401": (0, 2_381_000 + 441_300 + 6_189_000), "4366": (450_300, 0), "607": (2_000_000 + 6_188_000, 0), "624": (370_000, 0), "6654": (3000, 0)}
    (resolved,), (aside,) = page["resolved"], page["aside"]
    assert (resolved["confirmed"], resolved["changes"]["deductible"]) == (["cash_limit"], {"read": True, "kept": False})
    assert (aside["file_name"], aside["rejected_for"], aside["reject_note"]) == ("comptoir/07.pdf".split("/")[-1], "supplier_error", "TVA à 330")
    assert page["review_seconds"] == 12 * 3 + 8
    assert len(page["sample"]) == 3 and not any(x["checked"] for x in page["sample"])
    (row,) = office.owner.get(Month(office).url).json()
    assert (row["month"], row["entries"], row["open"], row["signed_by"], row["to_export"]) == (DECEMBER, 3, 0, None, 3)


def test_the_sample_is_chosen_by_the_figures(office):
    approved(office, "comptoir/01.pdf", "comptoir/02.pdf", "comptoir/03.pdf", "comptoir/04.jpg", "comptoir/05.pdf")
    m = Month(office)
    first = m.see()
    assert [x["id"] for x in m.see()["sample"]] == [x["id"] for x in first["sample"]] and len(first["sample"]) == 3
    left = {x["id"] for x in first["invoices"]} - {x["id"] for x in first["sample"]}
    assert m.post(f"sample/{left.pop()}", snapshot=first["snapshot"]).json() == {"error": "figures_changed"}
    m.check_sample()
    approved(office, "comptoir/06.pdf")
    now = m.see()
    assert now["snapshot"] != first["snapshot"] and not any(x["checked"] for x in now["sample"])
    old = first["sample"][0]["id"]
    assert m.post(f"sample/{old}", snapshot=first["snapshot"]).json() == {"error": "figures_changed"}


# Signature --------------------------------------------------------------------------------

def test_a_month_is_signed_only_when_everything_is_settled(office):
    held, = [Desk(office, "comptoir/07.pdf")]
    approved(office, "comptoir/01.pdf")
    m = Month(office)
    assert m.sign().json() == {"error": "open_items"}
    held.post("reject", reason="supplier_error", seconds=1)
    assert m.sign().json() == {"error": "sample_unchecked"}
    snapshot = m.check_sample()
    assert m.sign("0" * 64).json() == {"error": "figures_changed"}
    assert m.sign(snapshot, "a wrong password").json() == {"error": "wrong_password"}
    assert m.see()["signatures"] == []
    assert m.sign(snapshot).status_code == 204
    assert m.sign(snapshot).json() == {"error": "already_signed"}
    (s,) = m.see()["signatures"]
    assert (s["by"], s["voided_at"]) == ("Responsable Démo", None)
    board = {b["tax_id"]: b["signed_until"] for b in office.owner.get("/v1/board").json()}
    assert board[TRADE] == "2026-12-01" and board[SERVICES] is None


def test_a_later_entry_cancels_the_signature(office):
    approved(office, "comptoir/01.pdf")
    m = Month(office)
    m.signed()
    late = Desk(office, "comptoir/03.pdf")
    assert late.now["month_signed"]["by"] == "Responsable Démo"               # the person is told before approving
    assert m.see()["signatures"][0]["voided_at"] is None and len(m.see()["open"]) == 1
    late.approve()
    (s,) = m.see()["signatures"]
    assert s["voided_at"] and s["voided_by"].startswith("Transports Exemple Sahel")
    assert late.now["month_signed"] is None
    assert m.post("exports").json() == {"error": "not_signed"}
    m.signed()
    assert [bool(s["voided_at"]) for s in m.see()["signatures"]] == [False, True]


def test_undoing_an_approval_cancels_the_signature(office):
    d, = approved(office, "comptoir/01.pdf")
    m = Month(office)
    m.signed()
    d.post("reverse", reason="Mauvais compte")
    page = m.see()
    assert page["signatures"][0]["voided_by"].startswith("Annulation") and page["reversed"][0]["reason"] == "Mauvais compte"
    assert [x["id"] for x in page["open"]] == [d.id]
    assert m.sign().json() == {"error": "open_items"}


def test_rejecting_or_reopening_changes_what_is_signed(office):
    approved(office, "comptoir/01.pdf")
    wrong = Desk(office, "comptoir/07.pdf")
    wrong.post("reject", reason="supplier_error", seconds=1)
    m = Month(office)
    snapshot = m.check_sample()
    wrong.post("take-back")
    wrong.post("reject", reason="duplicate", seconds=1)
    assert m.sign(snapshot).json() == {"error": "figures_changed"}


def test_a_blurred_photo_without_a_date_blocks_every_month_until_settled(office):
    d = Desk(office, "cafe/23.pdf")
    d.approve()
    blurred = Desk(office, "cafe/30.jpg")
    m = Month(office, d.company)
    assert [x["id"] for x in m.see()["open"]] == [blurred.id]
    blurred.post("reject", reason="unreadable", seconds=1)
    assert [(x["id"], x["invoice_date"]) for x in m.see()["aside"]] == [(blurred.id, None)]
    m.signed()


def test_only_an_owner_or_senior_signs_and_exports(office):
    approved(office, "comptoir/01.pdf")
    m = Month(office)
    page = m.see(office.assistant)
    assert page["may_sign"] is False and m.see()["may_sign"] is True
    snapshot = m.check_sample()
    for action, body in (("sign", {"snapshot": snapshot, "password": PASSWORD}), ("exports", {}), (f"sample/{page['sample'][0]['id']}", {"snapshot": snapshot})):
        r = m.post(action, office.assistant, **body)
        assert (r.status_code, r.json()) == (403, {"error": "role_not_allowed"})
    assert office.assistant.get(f"{m.url}/{DECEMBER}/exports/1").status_code == 403
    office.sql("UPDATE app_user SET role='senior' WHERE role='assistant'")
    try:
        assert m.sign(snapshot, client=office.assistant).json() == {"error": "sample_unchecked"}      # the owner's check is not theirs
        m.check_sample(office.assistant)
        assert m.sign(snapshot, client=office.assistant).status_code == 204
    finally:
        office.sql("UPDATE app_user SET role='assistant' WHERE role='senior'")


def test_wrong_passwords_at_signing_are_limited(office):
    approved(office, "comptoir/01.pdf")
    m = Month(office)
    snapshot = m.check_sample()
    for _ in range(5):
        assert m.sign(snapshot, "a wrong password").status_code == 403
    assert m.sign(snapshot).status_code == 429
    assert m.see()["signatures"] == []


def test_a_month_that_is_not_over_or_is_empty_cannot_be_signed(office):
    now = Month(office, month="2027-01")
    assert now.see()["over"] is False and now.sign().json() == {"error": "month_not_over"}
    assert Month(office, month="2026-11").sign().json() == {"error": "nothing_to_sign"}
    for bad in ("2026-13", "2026-1", "x"):
        assert office.owner.get(f"{now.url}/{bad}/verification").status_code == 422


def test_months_need_access(office):
    m = Month(office, SERVICES)
    for client, code in ((office.assistant, 403), (TestClient(office.app), 401)):
        assert client.get(m.url).status_code == code
        assert client.get(f"{m.url}/{DECEMBER}/verification").status_code == code
        assert client.get(f"{m.url}/{DECEMBER}/exports/1").status_code == code
        for action in ("sign", "exports", "sample/00000000-0000-0000-0000-000000000000"):
            assert m.post(action, client, snapshot="x", password="x").status_code == code


# Export --------------------------------------------------------------------------------------

def test_only_a_signed_month_is_exported_and_only_once(office):
    d, _ = approved(office, "comptoir/01.pdf", "comptoir/03.pdf")
    m = Month(office)
    assert m.post("exports").json() == {"error": "not_signed"}
    m.signed()
    assert m.post("exports").json() == {"batch": 1, "entries": 2}
    assert m.post("exports").json() == {"error": "nothing_to_export"}
    assert d.now["state"] == "exported" and m.see()["signatures"][0]["voided_at"] is None
    r = office.owner.get(f"{m.url}/{DECEMBER}/exports/1")
    assert r.headers["content-disposition"] == 'attachment; filename="ecritures_0000001AAM000_2026-12_lot-1.csv"'
    assert r.content == office.owner.get(f"{m.url}/{DECEMBER}/exports/1").content
    rows = [x for x in m.rows(1) if x["Écriture"] == "ACH-2026-12-0001"]
    assert [(x["Compte"], x["Débit"], x["Crédit"]) for x in rows] == [("607", "2000,000", "0,000"), ("4366", "380,000", "0,000"), ("6654", "1,000", "0,000"), ("401", "0,000", "2381,000")]
    assert (rows[0]["Date"], rows[0]["Pièce"], rows[0]["Matricule du tiers"], rows[0]["Approuvée par"]) == ("02/12/2026", "EX-2026-0412", "0000101BAM000", "Responsable Démo")
    assert office.owner.get(f"{m.url}/{DECEMBER}/exports/2").status_code == 404


def test_the_next_export_holds_only_what_changed(office):
    d, _ = approved(office, "comptoir/01.pdf", "comptoir/03.pdf")
    m = Month(office)
    m.signed()
    m.post("exports")
    first = m.rows(1)
    assert d.post("reverse", reason="Mauvais compte").status_code == 204
    d.correct(account="606")
    d.approve()
    m.signed()
    assert m.post("exports").json() == {"batch": 2, "entries": 2}
    rows = m.rows(2)
    assert {(x["Écriture"], x["Annule"], x["Remplace"]) for x in rows} == {("ACH-2026-12-0003", first[0]["Écriture"], ""), ("ACH-2026-12-0004", "", first[0]["Écriture"])}
    assert m.rows(1) == first
    total = lambda col, code: sum(int(x[col].replace(",", "")) for x in first + rows if x["Compte"] == code)
    books = {a["code"]: (a["debit"], a["credit"]) for a in m.see()["accounts"]}
    assert {c: (total("Débit", c), total("Crédit", c)) for c in books} == books       # the files together are the books


def test_two_exports_at_once_make_one_file(office):
    approved(office, "comptoir/01.pdf")
    m = Month(office)
    m.signed()
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: m.post("exports").status_code, range(4)))
    assert sorted(codes) == [201, 409, 409, 409]


# The file itself --------------------------------------------------------------------------------

def test_the_file_cannot_run_a_formula_or_lose_a_millime():
    assert [plain(n) for n in (0, 1, 1000, 1_234_567_890)] == ["0,000", "0,001", "1,000", "1234567,890"]
    with pytest.raises(ValueError):
        plain(-1)
    assert harmless('=HYPERLINK("x")')[0] == harmless(" @x")[0] == harmless("+1")[0] == harmless("-1")[0] == "'"
    assert harmless("Café;\n Démo") == "Café; Démo"
    lines = (("607", "Achats", 5, 0), ("401", "Fournisseurs", 0, 5))
    e = Entry(1, date(2026, 12, 2), "ACH", 'Un "fournisseur"; bis', "=1+1", "0000101BAM000", "A", lines)
    row = list(csv.reader(io.StringIO(to_csv(date(2026, 12, 1), [e]).decode("utf-8-sig")), delimiter=";"))[1]
    assert row[5:7] == ['Un "fournisseur"; bis', "'=1+1"]
    with pytest.raises(ValueError):
        to_csv(date(2026, 12, 1), [Entry(1, date(2026, 12, 2), "ACH", "x", "x", "x", "x", lines[:1])])
