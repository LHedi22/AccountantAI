"""Writes the 30 files, what the platform may know beforehand, and the correct answers.

Run after a change to catalogue.py or render.py:  uv run python -m evaluation.demo.build path/to/chrome
"""
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.money_rules import Invoice, VatLine, purchase_entry
from evaluation.demo import render
from evaluation.demo.catalogue import ACCOUNTS, CLOCK, COMPANIES, HISTORY, INVOICES, SUPPLIERS, DemoInvoice

HERE = Path(__file__).parent
FILES, REFERENCE, ANSWERS = HERE / "files", HERE / "reference.json", HERE / "answers.json"


def vat_lines(inv: DemoInvoice) -> list[VatLine]:
    codes = {19: SUPPLIERS[inv.supplier].vat_19, 13: "vat.reduced_13", 7: "vat.reduced_7"}
    return [VatLine(sum(i.quantity * i.unit for i in inv.items if i.rate == r), codes[r], v) for r, v in inv.vat.items()]


def as_core(inv: DemoInvoice) -> Invoice:
    return Invoice(SUPPLIERS[inv.supplier].tax_id, inv.buyer.tax_id, inv.number, inv.issued, vat_lines(inv), inv.stamp, inv.total,
                   inv.cash, inv.fodec)


def answer(inv: DemoInvoice) -> dict:
    s = SUPPLIERS[inv.supplier]
    ready = inv.state == "ready"
    return {
        "file": inv.path, "company_tax_id": COMPANIES[inv.company].tax_id, "kind": inv.file, "planted": inv.planted or None,
        "fields": {
            "supplier_name": s.name, "supplier_tax_id": s.tax_id, "buyer_tax_id": inv.buyer.tax_id, "invoice_number": inv.number,
            "invoice_date": inv.issued.isoformat(), "net": inv.net, "fodec": inv.fodec, "vat": sum(inv.vat.values()), "stamp": inv.stamp,
            "total": inv.total, "paid_in_cash": inv.cash,
            "vat_by_rate": [{"rate": r, "base": l.base, "vat": l.vat} for r, l in zip(inv.vat, vat_lines(inv))],
            "lines": [{"text": i.text, "quantity": i.quantity, "unit": i.unit, "rate": i.rate, "net": i.quantity * i.unit} for i in inv.items],
        },
        "expected": {
            "state": inv.state, "reasons": list(inv.reasons), "also_accepted": list(inv.also_accepted), "nature": inv.nature,
            "account": inv.account, "account_from": inv.account_from if inv.account else None, "evidence": inv.evidence or None,
            "entry": [{"account": a, "debit": d, "credit": c} for a, d, c in purchase_entry(as_core(inv), inv.account)] if ready else None,
            "withholding": None if not ready else {"decided_by": "person"} if inv.withheld is None else {"decided_by": "rule", "amount": inv.withheld},
        },
        "note": inv.note or None,
    }


def reference() -> dict:
    return {
        "today": CLOCK.isoformat(), "accounts": ACCOUNTS,
        "companies": [{
            "tax_id": c.tax_id, "name": c.name,
            "suppliers": [{"tax_id": SUPPLIERS[k].tax_id, "name": SUPPLIERS[k].name, "withholding_kind": SUPPLIERS[k].withholding_kind,
                           "vat_rule": None if SUPPLIERS[k].vat_19 == "vat.standard" else SUPPLIERS[k].vat_19,
                           "past_entries": [{"account": a, "net": n} for a, n in past]} for k, past in HISTORY[c.key].items()],
        } for c in COMPANIES.values()],
    }


def printed(inv: DemoInvoice) -> list[str]:
    """Everything a reader must find on the page."""
    s = SUPPLIERS[inv.supplier]
    values = [inv.net, inv.total, inv.stamp, *inv.vat.values(), *(i.unit for i in inv.items), *([inv.fodec] if inv.fodec else [])]
    return [s.name, inv.number, inv.buyer.name, render.day(inv.issued, s.layout), render.tax_id(s.tax_id, s.layout),
            render.tax_id(inv.buyer.tax_id, s.layout), *(i.text for i in inv.items), *(render.amount(v, s.layout) for v in values)]


def missing(inv: DemoInvoice, text: str) -> list[str]:
    flat = "".join(text.split())
    return [p for p in printed(inv) if "".join(p.split()) not in flat]


def dump(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def main(chromium: str) -> None:
    with ThreadPoolExecutor(4) as pool:     # only the browser runs in parallel: the PDF library may not
        pages = list(pool.map(lambda i: render.digital(i, chromium), INVOICES))
    answers = []
    for inv, pdf in zip(INVOICES, pages):
        if gone := missing(inv, render.text_inside(pdf)):
            raise SystemExit(f"{inv.path}: not printed on the page: {gone}")
        content = render.finish(inv, pdf)
        target = FILES / inv.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        answers.append(answer(inv) | {"sha256": hashlib.sha256(content).hexdigest()})
        print(inv.path, len(content) // 1024, "KB")
    dump(REFERENCE, reference())
    dump(ANSWERS, answers)


if __name__ == "__main__":
    main(sys.argv[1])
