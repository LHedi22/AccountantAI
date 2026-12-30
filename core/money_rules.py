"""AccountantAI: reference money rules for purchase invoices. Integers only, 1 TND = 1000 millimes.

Every rate comes from a dated rule. A missing or doubled rule stops the calculation.
The application reads its rules from the tax_rule table. RULES below fills that table for the demo, and serves the tests.
They were taken from published summaries, not from the official texts. A professional must confirm each one before real use.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date
import re

class RuleError(Exception):
    """No single active rule for this date. The item is held for a person."""

@dataclass(frozen=True)
class Rule:
    code: str
    start: date            # included
    end: date | None       # excluded; None means still in force
    value: int             # rates in basis points (19% = 1900), amounts in millimes
    source: str = ""

PWC = "PwC Tax Summaries, Tunisia, 29/06/2026"

RULES = [
    Rule("vat.standard", date(2018, 1, 1), None, 1900, PWC),
    Rule("vat.reduced_13", date(2018, 1, 1), None, 1300, PWC),
    Rule("vat.reduced_7", date(2018, 1, 1), None, 700, PWC),
    Rule("vat.lawyer", date(2018, 1, 1), date(2027, 1, 1), 1900, PWC),
    Rule("vat.lawyer", date(2027, 1, 1), None, 700, "Loi de finances 2027 (n° 2026-22), art. 66"),
    Rule("stamp.invoice", date(2023, 1, 1), None, 1_000, "Loi de finances 2023, art. 69 ; note commune n° 2/2023"),
    Rule("cash.limit", date(2022, 1, 1), None, 5_000_000, "Loi de finances 2022 ; chaexpert.com, 14/05/2022"),
    Rule("wht.threshold", date(2021, 1, 1), None, 1_000_000, "Code IRPP et IS, art. 52 ; " + PWC),
    Rule("wht.supplier_20", date(2021, 1, 1), None, 100, "Code IRPP et IS, art. 52 ; note commune n° 8/2025"),
    Rule("wht.supplier_10", date(2021, 1, 1), None, 50, "Code IRPP et IS, art. 52 ; " + PWC),
    Rule("wht.supplier_other", date(2021, 1, 1), None, 150, "Code IRPP et IS, art. 52 ; " + PWC),
    Rule("wht.rent", date(2021, 1, 1), None, 1000, "Code IRPP et IS, art. 52 ; " + PWC),
    Rule("wht.fees_3", date(2021, 1, 1), None, 300, "Code IRPP et IS, art. 52 ; " + PWC),     # company, or person who keeps full accounts
    Rule("wht.fees_10", date(2021, 1, 1), None, 1000, "Code IRPP et IS, art. 52 ; " + PWC),   # anyone else
]
AMOUNTS = {"stamp.invoice", "cash.limit", "wht.threshold"}      # in millimes; every other rule is a rate

def find(code: str, on: date, rules=RULES) -> Rule:
    hits = [r for r in rules if r.code == code and r.start <= on and (r.end is None or on < r.end)]
    if len(hits) != 1:
        raise RuleError(f"{code} on {on}: {len(hits)} rules")
    return hits[0]

def rule(code: str, on: date, rules=RULES) -> int:
    return find(code, on, rules).value

def apply_bp(amount: int, bp: int) -> int:
    """Percentage of a non-negative amount, rounded half up to the millime."""
    if amount < 0 or bp < 0:
        raise ValueError("negative")
    return (amount * bp + 5_000) // 10_000

_AMOUNT = re.compile(r"^\d{1,3}(?:[ \u00a0\u202f.]\d{3})*,\d{3}$|^\d+,\d{3}$|^\d+\.\d{3}$")

def parse_tnd(text: str) -> int:
    """'2 380,000' or '2380.000' to millimes. Anything ambiguous is refused, never guessed."""
    t = text.strip().removesuffix("TND").removesuffix("DT").strip()
    if not _AMOUNT.match(t):
        raise ValueError(f"ambiguous amount: {text!r}")
    whole, mill = (t.split(",") if "," in t else t.rsplit(".", 1))
    if "," not in t and len(whole) <= 3:      # '2.380' may be 2 dinars or 2 thousand
        raise ValueError(f"ambiguous amount: {text!r}")
    return int(re.sub(r"\D", "", whole)) * 1000 + int(mill)

_MF = re.compile(r"^\d{7}[A-HJ-NP-TV-Z][ABDNP][CEMNP]\d{3}$")

def valid_tax_id(raw: str) -> bool:
    """Format only. No official formula for the control letter was found, so it is not checked."""
    t = re.sub(r"[\s/.-]", "", raw.upper())
    return bool(_MF.match(t)) and (t[10:] == "000" or t[9] == "E")

@dataclass
class VatLine:
    base: int
    rate_code: str
    vat: int

@dataclass
class Invoice:
    supplier_tax_id: str
    buyer_tax_id: str
    number: str
    issued: date
    lines: list[VatLine]
    stamp: int
    total: int
    paid_in_cash: bool = False
    extra_taxes: int = 0       # FODEC, consumption duty: outside this version, so held

@dataclass
class Result:
    held: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

def check(inv: Invoice, company_tax_id: str, today: date, known: set[tuple[str, str]], rules=RULES) -> Result:
    r = Result()
    norm = lambda s: re.sub(r"[\s/.-]", "", s.upper())
    if not valid_tax_id(inv.supplier_tax_id): r.held.append("supplier_tax_id_format")
    if norm(inv.buyer_tax_id) != norm(company_tax_id): r.held.append("wrong_company")
    if not inv.number.strip(): r.held.append("number_missing")
    if inv.issued > today: r.held.append("future_date")
    if (norm(inv.supplier_tax_id), inv.number.strip().upper()) in known: r.held.append("duplicate")
    if inv.extra_taxes: r.held.append("unsupported_tax")
    if not inv.lines or any(l.base <= 0 or l.vat < 0 for l in inv.lines): r.held.append("amounts_missing")
    if sum(l.base + l.vat for l in inv.lines) + inv.extra_taxes + inv.stamp != inv.total:
        r.held.append("total_mismatch")
    try:
        for l in inv.lines:
            # Printed VAT may differ by one millime when a supplier rounds each product line.
            # A levy such as FODEC joins the VAT base, which this version cannot compute. The item is held above.
            if not inv.extra_taxes and l.base > 0 and abs(apply_bp(l.base, rule(l.rate_code, inv.issued, rules)) - l.vat) > 1:
                r.held.append("vat_mismatch"); break
        if inv.stamp not in (0, rule("stamp.invoice", inv.issued, rules)): r.held.append("stamp_mismatch")
        net = sum(l.base for l in inv.lines)
        if inv.paid_in_cash and net >= rule("cash.limit", inv.issued, rules): r.held.append("cash_limit")
    except RuleError:
        r.held.append("rule_missing")
    return r

def purchase_entry(inv: Invoice, expense_account: str, deductible: bool = True) -> list[tuple[str, int, int]]:
    """(account, debit, credit). VAT that is not deductible joins the expense. Codes need confirming."""
    net = sum(l.base for l in inv.lines); vat = sum(l.vat for l in inv.lines)
    out = [(expense_account, net + (0 if deductible else vat), 0)]
    if deductible and vat: out.append(("4366", vat, 0))
    if inv.stamp: out.append(("6654", inv.stamp, 0))
    out.append(("401", 0, inv.total))
    if sum(d for _, d, _ in out) != sum(c for _, _, c in out):
        raise ValueError("unbalanced")
    return out

def withholding(paid: int, supplier_kind: str, paid_on: date, rules=RULES) -> int:
    """Tax withheld on payment. The payment date selects the rule. `paid` includes VAT, not stamp duty.
    The threshold is for goods and services. Rent and fees have none."""
    if supplier_kind.startswith("supplier_") and paid < rule("wht.threshold", paid_on, rules):
        return 0
    return apply_bp(paid, rule(f"wht.{supplier_kind}", paid_on, rules))

def clean_samples_needed(max_error: float, confidence: float = 0.95) -> int:
    """Independent checked items, with no error at all, needed to claim error <= max_error."""
    import math
    return math.ceil(math.log(1 - confidence) / math.log(1 - max_error))
