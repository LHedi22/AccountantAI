"""The decision rules alone, without a database."""
import json
from datetime import date

import pytest

from core.invoice_checks import Seen, Supplier, Twin, bases, decide, to_interpret
from core.natures import Meaning

US, THEM, TODAY = "0000001AAM000", "0000101BAM000", date(2027, 1, 20)
GOOD = {"supplier_tax_id": THEM, "buyer_tax_id": US, "invoice_number": "F-1", "invoice_date": "2026-12-02", "net": "2000000",
        "vat": '{"19": 380000}', "stamp": "1000", "total": "2381000",
        "lines": json.dumps([{"text": "Cafetières", "rate": 19, "net": 2000000}])}
KNOWN = Supplier((("607", 1_450_000), ("607", 2_300_000)))
SEVERAL = Supplier((("606", 1_450_000), ("615", 2_300_000)))      # only the meaning can settle it


def reader(**changes) -> dict[str, Seen]:
    return {k: v if isinstance(v, Seen) else Seen(v, v) for k, v in (GOOD | changes).items() if v is not None}


def result(a, b=None, supplier=KNOWN, twin=None, today=TODAY):
    d, values = decide(a, a if b is None else b, US, today, supplier, twin)
    return d.state, d.reasons, values


def lines(*rows):
    return json.dumps([{"text": t, "rate": r, "net": n} for t, r, n in rows])


def test_a_correct_invoice_is_ready():
    assert result(reader())[:2] == ("ready", [])


@pytest.mark.parametrize("name", [k for k in GOOD if k != "lines"])
def test_one_reader_is_never_enough(name):
    for b in (reader(**{name: None}), reader(**{name: Seen(None, "?")}), reader(**{name: '{"19": 1}' if name == "vat" else "1"})):
        for pair in ((reader(), b), (b, reader())):
            state, reasons, values = result(*pair)
            assert state == "held" and reasons == ["readers_disagree"] and name not in values


@pytest.mark.parametrize("name, reason", [("supplier_tax_id", "supplier_tax_id_format"), ("buyer_tax_id", "buyer_missing"), ("invoice_number", "number_missing"),
    ("invoice_date", "date_missing"), ("net", "amounts_missing"), ("vat", "amounts_missing"), ("stamp", "amounts_missing"), ("total", "amounts_missing")])
def test_a_field_nobody_can_read(name, reason):
    assert result(reader(**{name: None}))[:2] == ("held", [reason])
    # Uncertain for both, and not even the same text: they saw two different things.
    assert result(reader(**{name: Seen(None, "1.3")}), reader(**{name: Seen(None, "1.8")}))[1] == ["readers_disagree"]


def test_one_whole_reading_missing():
    state, reasons, values = result(reader(), {})
    assert (state, reasons, values) == ("held", ["readers_disagree"], {})


def test_a_value_without_a_place_is_not_kept():
    state, reasons, values = result(reader(total=Seen("2381000", "2 381,000", placed=False)))
    assert reasons == ["no_evidence"] and "total" not in values


@pytest.mark.parametrize("change, reason", [
    ({"total": "2382000"}, "total_mismatch"),
    ({"vat": '{"19": 330000}', "total": "2331000"}, "vat_mismatch"),
    ({"stamp": "500", "total": "2380500"}, "stamp_mismatch"),
    ({"buyer_tax_id": "0000009DAM000"}, "wrong_company"),
    ({"invoice_date": "2027-01-21"}, "future_date"),
    ({"vat": '{"12": 240000}', "total": "2241000", "lines": None}, "rule_missing"),
    ({"lines": lines(("Cafetières", 7, 2000000))}, "vat_mismatch"),
])
def test_exact_checks(change, reason):
    state, reasons, _ = result(reader(**change))
    assert state == "held" and reasons == [reason]


def test_two_vat_rates():
    two = {"net": "184000", "vat": '{"19": 21660, "7": 4900}', "total": "211560"}
    known = Supplier((("601", 184_000),))
    split = lines(("Sucre", 7, 70000), ("Sirop", 19, 114000))
    assert result(reader(**two, lines=split), supplier=known)[:2] == ("ready", [])
    wrong = lines(("Sucre", 7, 114000), ("Sirop", 19, 70000))
    assert result(reader(**two, lines=wrong), supplier=known)[1] == ["vat_mismatch"]
    assert result(reader(**two, lines=split), reader(**two, lines=wrong), supplier=known)[1] == ["readers_disagree"]
    assert result(reader(**two, lines=split), reader(**two, lines=None), supplier=known)[1] == ["readers_disagree"]
    assert result(reader(**two, lines=None), supplier=known)[1] == ["amounts_missing"]


def test_a_supplier_with_its_own_vat_rule():
    lawyer = Supplier((("622", 2_000_000),), "vat.lawyer")
    assert result(reader(), supplier=lawyer)[0] == "ready"
    assert result(reader(invoice_date="2027-01-01"), supplier=lawyer)[1] == ["vat_mismatch"]
    assert result(reader(invoice_date="2027-01-01", vat='{"7": 140000}', total="2141000", lines=None), supplier=lawyer)[0] == "ready"


def test_cash_and_levies_need_only_one_reader():
    big = {"net": "5000000", "vat": '{"19": 950000}', "total": "5951000", "lines": None}
    assert result(reader(**big, paid_in_cash="true"), reader(**big))[1] == ["cash_limit"]
    levy = {"fodec": "20000", "vat": '{"19": 383800}', "total": "2404800"}
    assert result(reader(**levy))[1] == ["unsupported_tax"]
    assert result(reader(**levy), reader(**levy | {"fodec": None}))[1] == ["readers_disagree", "unsupported_tax"]


def test_duplicates():
    same = Twin("2026-12-02", 2_381_000)
    assert result(reader(), twin=same)[:2] == ("duplicate", ["duplicate"])
    # The buyer is not needed to recognise a copy.
    assert result(reader(), reader(buyer_tax_id=None), twin=same)[0] == "duplicate"
    # Same number but another amount or date, or not certain: a person compares them.
    for twin in (Twin("2026-12-02", 1), Twin("2026-12-03", 2_381_000), Twin(None, None)):
        assert result(reader(), twin=twin)[:2] == ("held", ["duplicate"])
    assert result(reader(total=None), twin=same)[0] == "held"


def test_normal_for_this_client():
    assert result(reader(), supplier=None)[1] == ["new_supplier"]
    assert result(reader(buyer_tax_id="0000009DAM000"), supplier=None)[1] == ["wrong_company"]
    assert result(reader(), supplier=Supplier((("607", 600_000),)))[1] == ["unusual_amount"]
    assert result(reader(), supplier=Supplier((("607", 6_100_000),)))[1] == ["unusual_amount"]
    assert result(reader(), supplier=Supplier((("607", 700_000), ("607", 900_000))))[0] == "ready"
    assert result(reader(), supplier=Supplier())[1] == ["nature_unclear"]


def said(*lines, available=True):
    return Meaning(tuple(lines), available)


@pytest.mark.parametrize("meaning, reason", [
    (said(("maintenance", "Entretien")), None),
    (said(("maintenance", "Entretien"), ("maintenance", "Réparation")), None),
    (said(("maintenance", "Entretien"), ("energy", "gaz")), "nature_unclear"),      # two accounts
    (said(("goods", "Climatiseur")), "nature_unclear"),                             # an account never used for this supplier
    (said(("not_sure", "")), "nature_unclear"),
    (said(("invented", "Entretien")), "nature_unclear"),
    (said(), "nature_unclear"),
    (None, "nature_unclear"),
    (said(available=False), "interpreter_down")])
def test_the_meaning_decides_only_when_history_does_not(meaning, reason):
    d, _ = decide(reader(), reader(), US, TODAY, SEVERAL, None, meaning)
    want = ("ready", [], "615", "nature", "Entretien") if reason is None else ("held", [reason], None, None, None)
    assert (d.state, d.reasons, d.account, d.account_from, d.words) == want
    d, _ = decide(reader(), reader(), US, TODAY, KNOWN, None, meaning)
    assert (d.state, d.account, d.account_from) == ("ready", "607", "history")
    d, _ = decide(reader(), reader(), US, TODAY, None, None, meaning)
    assert (d.reasons, d.account) == (["new_supplier"], None)


def test_the_question_is_asked_only_when_it_can_help():
    one = reader()
    assert to_interpret(one, one, US, SEVERAL) == [["Cafetières"]]
    seen_otherwise = reader(lines=lines(("Cafetiere", 19, 2000000)))
    assert to_interpret(one, seen_otherwise, US, SEVERAL) == [["Cafetières"], ["Cafetiere"]]
    for supplier in (None, KNOWN, Supplier()):
        assert to_interpret(one, one, US, supplier) == []
    for other in (reader(lines=None), reader(lines="[]"), reader(lines=lines(("", 19, 1)))):
        assert to_interpret(one, other, US, SEVERAL) == []
    stranger = reader(buyer_tax_id="0000009DAM000")
    assert to_interpret(stranger, stranger, US, SEVERAL) == []


def test_bases_refuses_an_incomplete_line():
    assert bases(Seen(lines(("x", None, 5)))) is None
    assert bases(Seen(lines(("x", 7, 5), ("y", 7, 6)))) == {"7": 11}
