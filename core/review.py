"""What a person typed goes through the same exact checks as what was read. A person settles a doubt, never the arithmetic."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from core.invoice_checks import Supplier, rate_code, unusual
from core.money_rules import RULES, Invoice, VatLine, check
from core.proposal import Proposal, build

VERSION = "1"
# Warnings that a person may accept by name. Every other reason stops the invoice until its values are right.
MAY_CONFIRM = ("new_supplier", "unusual_amount", "cash_limit")
NOT_EXPENSES = {"401", "4366", "6654"}      # filled in by the entry itself, never chosen


@dataclass(frozen=True)
class Typed:
    supplier_tax_id: str
    buyer_tax_id: str
    invoice_number: str
    invoice_date: date
    vat_lines: tuple[tuple[str, int, int], ...]     # rate, amount before tax, VAT
    stamp: int
    total: int
    account: str
    deductible: bool

    @property
    def net(self) -> int:
        return sum(base for _, base, _ in self.vat_lines)

    @property
    def vat(self) -> int:
        return sum(vat for _, _, vat in self.vat_lines)


@dataclass
class Examined:
    blocking: list[str]
    to_confirm: list[str]           # accepted or not
    proposal: Proposal | None       # only when nothing is left


def tidy_tax_id(text: str) -> str:
    return re.sub(r"[\s/.-]", "", text.upper())


def examine(typed: Typed, company_tax_id: str, today: date, supplier: Supplier | None, confirmed: set[str], *, new_kind: str | None = None,
            twin: bool = False, levy: bool = False, cash: bool = False, why: dict | None = None, rules=RULES) -> Examined:
    """`twin`: a ready or approved invoice has this supplier and number. `levy` and `cash`: what a reader saw on the page.
    `new_kind`: the withholding kind given for a supplier that is not known yet."""
    own_rule = supplier.vat_rule if supplier else None
    invoice = Invoice(typed.supplier_tax_id, typed.buyer_tax_id, typed.invoice_number, typed.invoice_date,
                      [VatLine(base, rate_code(rate, own_rule), vat) for rate, base, vat in typed.vat_lines], typed.stamp, typed.total, cash)
    found = check(invoice, company_tax_id, today, set(), rules).held
    if twin:
        found.append("duplicate")
    if levy:
        found.append("unsupported_tax")
    if supplier is None:
        found.append("new_supplier")
    elif unusual(typed.net, supplier):
        found.append("unusual_amount")
    blocking = [r for r in dict.fromkeys(found) if r not in MAY_CONFIRM]
    to_confirm = [r for r in dict.fromkeys(found) if r in MAY_CONFIRM]
    if blocking or set(to_confirm) - confirmed:
        return Examined(blocking, to_confirm, None)
    return Examined([], to_confirm, build(invoice, typed.account, supplier.withholding_kind if supplier else new_kind, today,
                                          why or {}, typed.deductible, rules))


def changes(read: dict, kept: dict) -> dict:
    """Each value that a person changed or filled in, with what was there before."""
    return {k: {"read": read.get(k), "kept": v} for k, v in kept.items() if read.get(k) != v}
