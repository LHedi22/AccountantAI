"""The entry suggested for a ready invoice, the withholding tax to expect, and why. A person approves or changes it."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from core.invoice_checks import Decision, Supplier
from core.money_rules import RULES, Invoice, Rule, RuleError, find, purchase_entry, withholding

VERSION = "1"


@dataclass
class Proposal:
    lines: list[dict]
    withholding: dict
    reasons: dict


def propose(decision: Decision, supplier: Supplier, today: date, rules=RULES) -> Proposal | None:
    """None unless every gate passed: an item that is held gets no entry."""
    invoice = decision.invoice
    if decision.state != "ready" or invoice is None or decision.account is None:
        return None
    lines = [{"account": a, "debit": d, "credit": c} for a, d, c in purchase_entry(invoice, decision.account)]
    used = [find(l.rate_code, invoice.issued, rules) for l in invoice.lines]
    if invoice.stamp:
        used.append(find("stamp.invoice", invoice.issued, rules))
    withheld, more = _withheld(invoice, supplier.withholding_kind, today, rules)
    account = {"from": decision.account_from, "words": decision.words,
               "past": sum(a == decision.account for a, _ in supplier.past)}
    return Proposal(lines, withheld, {"account": account, "rules": [_shown(r) for r in used + more]})


def _withheld(invoice: Invoice, kind: str | None, today: date, rules) -> tuple[dict, list[Rule]]:
    """As if the whole invoice were paid today. The real payment date will select the rule again."""
    if kind is None:
        return {"decided_by": "person"}, []
    paid = invoice.total - invoice.stamp
    try:
        amount = withholding(paid, kind, today, rules)
        used = [find(f"wht.{kind}", today, rules)]
        if kind.startswith("supplier_"):
            used.append(find("wht.threshold", today, rules))
    except RuleError:
        return {"decided_by": "person"}, []
    return {"decided_by": "rule", "amount": amount, "base": paid, "paid_on": today.isoformat()}, used


def _shown(r: Rule) -> dict:
    return {"code": r.code, "value": r.value, "start": r.start.isoformat(), "source": r.source}
