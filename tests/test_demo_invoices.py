"""The demo invoices agree with the money rules, with each other, and with the files on disk."""
import hashlib
import io
import json
import re
from collections import Counter

import pypdfium2 as pdfium
import pytest
from PIL import Image

from core.money_rules import apply_bp, check, parse_tnd, valid_tax_id, withholding
from core.natures import NATURES, NOT_SURE
from db.seed_demo import COMPANIES as SEEDED
from evaluation.demo import build, render
from evaluation.demo.catalogue import ACCOUNTS, CLOCK, COMPANIES, HISTORY, INVOICES, NOT_A_CLIENT, SUPPLIERS

ANSWERS = json.loads(build.ANSWERS.read_text(encoding="utf-8"))
EXACT = {"vat_mismatch", "cash_limit", "unsupported_tax", "wrong_company", "duplicate"}      # found by core/money_rules.py
each = pytest.mark.parametrize("inv", INVOICES, ids=lambda i: f"{i.n:02}")


def test_thirty_invoices_eighteen_clean():
    assert [i.n for i in INVOICES] == list(range(1, 31))
    assert Counter(bool(i.planted) for i in INVOICES) == {False: 18, True: 12}
    assert Counter(i.state for i in INVOICES) == {"ready": 20, "held": 9, "duplicate": 1}
    assert all(i.state == "ready" for i in INVOICES if not i.planted)


def test_companies_are_the_ones_in_the_application():
    assert [(c.name, c.tax_id) for c in COMPANIES.values()] == SEEDED


def test_tax_ids_are_valid_distinct_and_visibly_invented():
    ids = [x.tax_id for x in (*COMPANIES.values(), NOT_A_CLIENT, *SUPPLIERS.values())]
    assert len(set(ids)) == len(ids) and all(valid_tax_id(i) and i.startswith("0000") for i in ids)


@each
def test_amounts_typed_by_hand_add_up(inv):
    assert sum(i.quantity * i.unit for i in inv.items) == inv.net == sum(l.base for l in build.vat_lines(inv))
    assert {i.rate for i in inv.items} == set(inv.vat)
    assert inv.net + inv.fodec + sum(inv.vat.values()) + inv.stamp == inv.total


def test_money_rules_find_exactly_the_planted_errors():
    known = set()
    for inv in INVOICES:
        held = check(build.as_core(inv), COMPANIES[inv.company].tax_id, CLOCK, known).held
        assert held == [r for r in inv.reasons if r in EXACT], inv.path
        known.add((SUPPLIERS[inv.supplier].tax_id, inv.number.upper()))


def test_fodec_invoice_is_correct_in_itself():
    inv = next(i for i in INVOICES if i.fodec)
    assert inv.fodec == apply_bp(inv.net, 100) and inv.vat == {19: apply_bp(inv.net + inv.fodec, 1900)}


@each
def test_expected_answer_is_consistent(inv):
    supplier, past = SUPPLIERS[inv.supplier], HISTORY[inv.company].get(inv.supplier, [])
    assert (not past) == ("new_supplier" in inv.reasons)
    assert {a for a, _ in past} <= ACCOUNTS.keys()
    if inv.state != "ready":
        assert inv.reasons and inv.planted
        return
    assert not inv.reasons and min(n for _, n in past) <= inv.net <= max(n for _, n in past)
    used = {a for a, _ in past}
    if inv.account_from == "history":
        assert used == {inv.account}
    else:
        assert len(used) > 1 and inv.evidence and inv.evidence in inv.items[0].text
    if supplier.withholding_kind:
        assert inv.withheld == withholding(inv.total - inv.stamp, supplier.withholding_kind, CLOCK)
    else:
        assert inv.withheld is None


def test_the_nature_table_leads_to_the_written_account():
    assert {i.nature for i in INVOICES} == NATURES.keys() | {NOT_SURE}
    assert all(NATURES[i.nature][0] == i.account for i in INVOICES if i.account)
    assert {account for account, _ in NATURES.values()} <= ACCOUNTS.keys()


def test_json_files_match_the_catalogue():
    assert json.loads(build.REFERENCE.read_text(encoding="utf-8")) == build.reference()
    assert [{k: v for k, v in a.items() if k != "sha256"} for a in ANSWERS] == json.loads(json.dumps([build.answer(i) for i in INVOICES]))


def test_files_on_disk_are_the_ones_described():
    on_disk = {p.relative_to(build.FILES).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
               for p in build.FILES.rglob("*") if p.is_file()}
    assert on_disk == {a["file"]: a["sha256"] for a in ANSWERS} and len(set(on_disk.values())) == 30


@each
def test_file_is_what_it_claims_to_be(inv):
    content = (build.FILES / inv.path).read_bytes()
    if inv.file == "photo":
        assert Image.open(io.BytesIO(content)).format == "JPEG"
        return
    text = render.text_inside(content)
    assert len(pdfium.PdfDocument(content)) == 1
    if inv.file == "pdf":
        assert build.missing(inv, text) == [] and "Document fictif" in text
    else:
        assert text.strip() == ""        # a scan holds no text, so only a reader can read it


@each
def test_printed_amounts_can_be_read_back(inv):
    for value in (inv.net, inv.total, *(i.unit for i in inv.items)):
        assert parse_tnd(render.amount(value, SUPPLIERS[inv.supplier].layout)) == value


@pytest.mark.parametrize("n,text", [(1, "un"), (21, "vingt et un"), (71, "soixante et onze"), (80, "quatre-vingts"), (81, "quatre-vingt-un"),
    (91, "quatre-vingt-onze"), (99, "quatre-vingt-dix-neuf"), (100, "cent"), (200, "deux cents"), (201, "deux cent un"), (1000, "mille"),
    (2381, "deux mille trois cent quatre-vingt-un"), (80_000, "quatre-vingt mille"), (200_000, "deux cent mille")])
def test_amounts_in_words(n, text):
    assert render.words(n) == text


def test_the_platform_never_reads_the_answers():
    bad = [p.name for folder in ("api", "core", "db", "storage", "workers") for p in (build.HERE.parents[1] / folder).rglob("*.py")
           if re.search(r"\bevaluation\b|answers\.json", p.read_text(encoding="utf-8"))]
    assert bad == []
