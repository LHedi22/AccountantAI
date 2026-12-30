"""Decides whether an invoice is ready for a person to review, held with every reason, or a duplicate.

Gates 1 and 4 of the design are elsewhere: readability in workers/intake, and tested thresholds, which do not exist yet.
Nothing here is ever preselected from one reader alone: a value is kept only when both readers saw the same one.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from core.money_rules import RULES, Invoice, VatLine, check
from core.natures import Meaning, account_for

VERSION = "3"
# Reason given when neither reader found a certain value.
CRITICAL = {"supplier_tax_id": "supplier_tax_id_format", "buyer_tax_id": "buyer_missing", "invoice_number": "number_missing",
            "invoice_date": "date_missing", "net": "amounts_missing", "vat": "amounts_missing", "stamp": "amounts_missing",
            "total": "amounts_missing"}
VAT_RULES = {"19": "vat.standard", "13": "vat.reduced_13", "7": "vat.reduced_7"}
# Demo setting: an amount this many times above or below everything bought before from this supplier is unusual.
UNUSUAL = 3


@dataclass(frozen=True)
class Seen:
    """One field from one reader. `value` is normalised text, or None when the reader was not certain."""
    value: str | None
    text: str = ""
    placed: bool = True         # it has a place on the page


@dataclass(frozen=True)
class Supplier:
    """What the company already knows. `past` holds (account, net amount)."""
    past: tuple[tuple[str, int], ...] = ()
    vat_rule: str | None = None
    withholding_kind: str | None = None     # None: a person decides
    usual: str | None = None                # the account a person asked to always use

    @property
    def accounts(self) -> set[str]:
        return {account for account, _ in self.past}


@dataclass(frozen=True)
class Twin:
    """Another invoice of this company with the same supplier and number."""
    date: str | None
    total: int | None


@dataclass
class Agreed:
    values: dict[str, str] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


@dataclass
class Decision:
    state: str
    reasons: list[str]
    account: str | None = None
    account_from: str | None = None     # person | history | nature
    words: str | None = None            # the words the nature relies on
    invoice: Invoice | None = None      # only when every value is certain


def rate_code(rate: str, own_rule: str | None = None) -> str:
    """The dated rule behind a printed VAT rate, or the supplier's own rule."""
    return own_rule or VAT_RULES.get(rate, f"vat.{rate}")


def same_number(number: str) -> str:
    """Two spellings of one invoice number."""
    return re.sub(r"\s+", "", number).upper()


def agree(a: dict[str, Seen], b: dict[str, Seen]) -> Agreed:
    """Gate 2: keep what both readers saw, and say why the rest is empty."""
    out = Agreed()
    for name, missing in CRITICAL.items():
        x, y = a.get(name), b.get(name)
        if x and y and x.value is not None and x.value == y.value:
            if x.placed and y.placed:
                out.values[name] = x.value
            else:
                out.reasons.append("no_evidence")
        elif not (x and x.value is not None) and not (y and y.value is not None) and _flat(x) == _flat(y):
            out.reasons.append(missing)
        else:
            out.reasons.append("readers_disagree")
    return out


def _flat(seen: Seen | None) -> str:
    return re.sub(r"\s", "", seen.text) if seen else ""


def bases(seen: Seen | None) -> dict[str, int] | None:
    """Amount before tax for each VAT rate, added up from the product lines."""
    if not seen or seen.value is None:
        return None
    out: dict[str, int] = {}
    for row in json.loads(seen.value):
        if row["rate"] is None or row["net"] is None:
            return None
        out[str(row["rate"])] = out.get(str(row["rate"]), 0) + row["net"]
    return out


def per_rate(a: dict[str, Seen], b: dict[str, Seen], v: dict[str, str]) -> dict[str, int] | None:
    """Amount before tax for each VAT rate, only when it is certain. `v` holds the agreed values."""
    x, y = bases(a.get("lines")), bases(b.get("lines"))
    if x is not None and x == y:
        return x
    if (x is None or y is None) and "net" in v and "vat" in v and len(rates := json.loads(v["vat"])) == 1:
        return {rate: int(v["net"]) for rate in rates}
    return None


def decide(a: dict[str, Seen], b: dict[str, Seen], company_tax_id: str, today: date,
           supplier: Supplier | None, twin: Twin | None, meaning: Meaning | None = None, rules=RULES) -> tuple[Decision, dict[str, str]]:
    """The state, every reason, and the values both readers agree on."""
    agreed = agree(a, b)
    v, reasons = agreed.values, agreed.reasons
    # A copy is set aside only when it is the same invoice for certain. Otherwise a person compares the two.
    if twin and twin.total is not None and twin.date is not None and v.get("total") == str(twin.total) and v.get("invoice_date") == twin.date:
        return Decision("duplicate", ["duplicate"]), v
    if twin:
        reasons.append("duplicate")

    invoice = None
    levy = [s for s in (a.get("fodec"), b.get("fodec")) if s]           # one reader is enough to stop
    if len(v) == len(CRITICAL):
        found, invoice = _exact(a, b, v, company_tax_id, today, supplier, levy, rules)
        reasons += found
    else:
        if levy:
            reasons.append("unsupported_tax")
        if "buyer_tax_id" in v and v["buyer_tax_id"] != company_tax_id:
            reasons.append("wrong_company")

    out = Decision("ready", reasons, invoice=invoice)
    if "wrong_company" not in reasons and "supplier_tax_id" in v:
        _usual(out, int(v["net"]) if "net" in v else None, supplier, meaning)
    out.reasons = list(dict.fromkeys(reasons))
    if out.reasons:
        out.state = "held"
    return out, v


def _exact(a, b, v, company_tax_id, today, supplier, levy, rules) -> tuple[list[str], Invoice | None]:
    """Gate 3: exact checks, on complete values only."""
    reasons, noise, vat, net = [], set(), {r: int(x) for r, x in json.loads(v["vat"]).items()}, int(v["net"])
    x, y = bases(a.get("lines")), bases(b.get("lines"))
    if x is not None and y is not None and x != y:
        return ["readers_disagree"], None
    split = per_rate(a, b, v)
    if split is None:       # several rates, and no certain product lines to split the net amount
        return ["amounts_missing" if x is y is None else "readers_disagree"], None
    if x is not None and x == y:
        if sum(split.values()) != net:
            reasons.append("total_mismatch")
        if {r for r in split if r != "0"} != {r for r in vat if r != "0"}:
            reasons.append("vat_mismatch")
            noise.add("amounts_missing")        # a rate on one side only leaves an empty amount: said once is enough
    own_rule = supplier.vat_rule if supplier else None
    lines = [VatLine(split.get(r, 0), rate_code(r, own_rule), vat.get(r, 0)) for r in sorted(set(split) | set(vat))]
    total, stamp = int(v["total"]), int(v["stamp"])
    extra = 0
    if levy:
        if len(levy) == 2 and levy[0].value is not None and levy[0].value == levy[1].value:
            extra = int(levy[0].value)
        else:               # present but not certain, so the total cannot be checked
            extra = 1
            reasons.append("readers_disagree")
            noise.add("total_mismatch")
    cash = any(s and s.value for s in (a.get("paid_in_cash"), b.get("paid_in_cash")))
    invoice = Invoice(v["supplier_tax_id"], v["buyer_tax_id"], v["invoice_number"], date.fromisoformat(v["invoice_date"]),
                      lines, stamp, total, cash, extra)
    return [r for r in reasons + check(invoice, company_tax_id, today, set(), rules).held if r not in noise], invoice


def _usual(out: Decision, net: int | None, supplier: Supplier | None, meaning: Meaning | None) -> None:
    """Gate 5: normal for this client."""
    if supplier is None:
        out.reasons.append("new_supplier")
        return
    if net is not None and unusual(net, supplier):
        out.reasons.append("unusual_amount")
    if supplier.usual:
        out.account, out.account_from = supplier.usual, "person"
    elif len(supplier.accounts) == 1:
        out.account, out.account_from = supplier.accounts.pop(), "history"
    elif meaning and not meaning.available:
        out.reasons.append("interpreter_down")
    elif found := meaning and account_for(meaning, supplier.accounts):
        (out.account, out.words), out.account_from = found, "nature"
    else:
        out.reasons.append("nature_unclear")


def unusual(net: int, supplier: Supplier) -> bool:
    amounts = [n for _, n in supplier.past]
    return bool(amounts) and (net > UNUSUAL * max(amounts) or net * UNUSUAL < min(amounts))


def to_interpret(a: dict[str, Seen], b: dict[str, Seen], company_tax_id: str, supplier: Supplier | None) -> list[list[str]]:
    """The descriptions whose meaning must settle the account, as each reader saw them. Empty when no question is needed:
    one usual account, an unknown supplier, an invoice for someone else, or product lines that one reader could not see."""
    buyer = agree(a, b).values.get("buyer_tax_id", company_tax_id)
    if supplier is None or supplier.usual or len(supplier.accounts) < 2 or buyer != company_tax_id:
        return []
    out = []
    for lines in (a.get("lines"), b.get("lines")):
        if not lines or lines.value is None:
            return []
        texts = [row["text"] for row in json.loads(lines.value)]
        if not texts or not all(texts):
            return []
        if texts not in out:
            out.append(texts)
    return out
