# Reference tests for core.money_rules.
from datetime import date
import pytest
from hypothesis import given, strategies as st, settings
from core.money_rules import *

ME, SUP = "1234567A/A/M/000", "7654321B/A/M/000"
def inv(**k):
    d = dict(supplier_tax_id=SUP, buyer_tax_id=ME, number="F-112", issued=date(2026, 11, 3),
             lines=[VatLine(2_000_000, "vat.standard", 380_000)], stamp=1_000, total=2_381_000)
    return Invoice(**(d | k))
def held(i, known=frozenset()): return check(i, ME, date(2026, 12, 29), set(known)).held

def test_clean_invoice_passes(): assert held(inv()) == []
def test_misread_vat_is_held(): assert held(inv(lines=[VatLine(2_000_000, "vat.standard", 330_000)])) == ["total_mismatch", "vat_mismatch"]
def test_misread_vat_and_total_still_held(): assert held(inv(lines=[VatLine(2_000_000, "vat.standard", 330_000)], total=2_331_000)) == ["vat_mismatch"]
def test_wrong_rate_held(): assert "vat_mismatch" in held(inv(lines=[VatLine(2_000_000, "vat.reduced_7", 380_000)]))
def test_wrong_company(): assert held(inv(buyer_tax_id=SUP)) == ["wrong_company"]
def test_duplicate_ignores_format(): assert held(inv(number=" f-112 "), {("7654321BAM000", "F-112")}) == ["duplicate"]
def test_future_date(): assert held(inv(issued=date(2027, 1, 5))) == ["future_date"]
def test_cash_limit_exact():
    a = inv(lines=[VatLine(5_000_000, "vat.standard", 950_000)], total=5_951_000, paid_in_cash=True)
    b = inv(lines=[VatLine(4_999_999, "vat.standard", 950_000)], total=5_950_999, paid_in_cash=True)
    assert held(a) == ["cash_limit"] and held(b) == []
def test_unsupported_tax_held(): assert held(inv(extra_taxes=20_000, total=2_401_000)) == ["unsupported_tax"]
def test_fodec_is_not_reported_as_a_vat_error():      # VAT applies to 1,010 here, which is correct
    assert held(inv(lines=[VatLine(1_000_000, "vat.standard", 191_900)], extra_taxes=10_000, total=1_202_900)) == ["unsupported_tax"]
def test_missing_rule_stops(): assert "rule_missing" in held(inv(issued=date(2017, 6, 1)))
def test_rule_changes_on_the_day():
    assert rule("vat.lawyer", date(2026, 12, 31)) == 1900 and rule("vat.lawyer", date(2027, 1, 1)) == 700
def test_overlapping_rules_stop():
    with pytest.raises(RuleError): rule("x", date(2026, 1, 1), [Rule("x", date(2020, 1, 1), None, 1), Rule("x", date(2025, 1, 1), None, 2)])
def test_entry():
    assert purchase_entry(inv(), "607") == [("607", 2_000_000, 0), ("4366", 380_000, 0), ("6654", 1_000, 0), ("401", 0, 2_381_000)]
def test_non_deductible(): assert purchase_entry(inv(), "607", False)[0] == ("607", 2_380_000, 0)
def test_withholding_matches_workflow_document(): assert withholding(2_380_000, "supplier_20", date(2026, 11, 30)) == 23_800
def test_withholding_threshold():
    assert withholding(999_999, "supplier_20", date(2026, 11, 30)) == 0
    assert withholding(1_000_000, "supplier_20", date(2026, 11, 30)) == 10_000
@pytest.mark.parametrize("kind,want", [("supplier_20", 0), ("rent", 50_000), ("fees_3", 15_000), ("fees_10", 50_000)])
def test_rent_and_fees_have_no_threshold(kind, want): assert withholding(500_000, kind, date(2026, 11, 30)) == want
def test_unknown_kind_stops():
    with pytest.raises(RuleError): withholding(500_000, "dividends", date(2026, 11, 30))
def test_stamp_duty_changed_in_2023():
    assert rule("stamp.invoice", date(2023, 1, 1)) == 1_000
    assert "rule_missing" in held(inv(issued=date(2022, 12, 31)))       # it was 0.600 then, but no source gave its first day
def test_every_rule_has_a_source(): assert all(r.source for r in RULES)
@pytest.mark.parametrize("t,v", [("2 380,000", 2_380_000), ("2.380,000", 2_380_000), ("2380.000", 2_380_000), ("1,000 DT", 1_000), ("12 345 678,900", 12_345_678_900)])
def test_parse(t, v): assert parse_tnd(t) == v
@pytest.mark.parametrize("t", ["2.380", "2380", "2,38", "2 38,000", "O,000", "", "-5,000", "1,234,567"])
def test_parse_refuses(t):
    with pytest.raises(ValueError): parse_tnd(t)
@pytest.mark.parametrize("t,ok", [("1234567A/A/M/000", True), ("1234567AAM000", True), ("1234567M/A/E/001", True), ("1234567A/A/M/001", False),
    ("1234567I/A/M/000", False), ("123456A/A/M/000", False), ("1234567A", False)])
def test_tax_id(t, ok): assert valid_tax_id(t) is ok
def test_samples(): assert [clean_samples_needed(x) for x in (.01, .001, .0001)] == [299, 2995, 29956]

amt = st.integers(1, 10**11)
@given(amt, st.sampled_from(["vat.standard", "vat.reduced_13", "vat.reduced_7"]), st.sampled_from([0, 1000]))
@settings(max_examples=2000, deadline=None)
def test_any_correct_invoice_passes_and_balances(base, code, stamp):
    v = apply_bp(base, rule(code, date(2026, 11, 3)))
    i = inv(lines=[VatLine(base, code, v)], stamp=stamp, total=base + v + stamp)
    assert held(i) == []
    e = purchase_entry(i, "607"); assert sum(d for _, d, _ in e) == sum(c for *_, c in e)
@given(amt, st.integers(-10**9, 10**9).filter(bool))
@settings(max_examples=2000, deadline=None)
def test_any_single_wrong_total_is_held(base, err):
    v = apply_bp(base, 1900)
    assert "total_mismatch" in held(inv(lines=[VatLine(base, "vat.standard", v)], total=base + v + 1000 + err))
@given(amt, st.integers(-10**9, 10**9).filter(bool))
@settings(max_examples=2000, deadline=None)
def test_any_single_wrong_base_is_held(base, err):
    v = apply_bp(base, 1900)
    assert held(inv(lines=[VatLine(base + err, "vat.standard", v)], total=base + v + 1000))
