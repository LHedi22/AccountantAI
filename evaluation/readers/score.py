"""Compares readings with the correct answers. For each field: right, empty (a person fills it in) or wrong."""
from __future__ import annotations

import re

CRITICAL = ("supplier_tax_id", "buyer_tax_id", "invoice_number", "invoice_date", "net", "vat", "stamp", "total")
OTHER = ("fodec", "paid_in_cash", "supplier_name", "lines")
FIELDS = CRITICAL + OTHER


def expected(answer: dict) -> dict:
    f = answer["fields"]
    out = {k: f[k] for k in FIELDS if k not in ("vat", "lines", "fodec", "paid_in_cash")}
    out["vat"] = {str(v["rate"]): v["vat"] for v in f["vat_by_rate"]}
    out["lines"] = [{**i, "text": squeeze(i["text"])} for i in f["lines"]]
    out["fodec"] = f["fodec"] or None           # None: nothing of the kind is printed on the page
    out["paid_in_cash"] = f["paid_in_cash"] or None
    return out


def squeeze(text: str) -> str:
    """Spaces do not change the meaning of a description, but every letter and accent must be right."""
    return re.sub(r"\s+", "", text)


def mark(name: str, got, want) -> str:
    if name == "lines" and got:
        got = [{**i, "text": squeeze(i["text"])} for i in got]
        if any(v is None for i in got for v in i.values()):
            return "empty"
    if name == "supplier_name" and got:
        got, want = squeeze(got), squeeze(want)
    if got == want:
        return "right"
    return "empty" if got is None else "wrong"


def values(reading) -> dict:
    """A reading in plain JSON values. A date becomes text and a VAT rate becomes a text key."""
    out = {}
    for k in FIELDS:
        v = reading.fields.get(k)
        v = v.value if v else None
        out[k] = v.isoformat() if hasattr(v, "isoformat") else {str(r): a for r, a in v.items()} if isinstance(v, dict) else v
    return out


def marks(got: dict, answer: dict) -> dict[str, str]:
    want = expected(answer)
    return {k: mark(k, got[k], want[k]) for k in FIELDS}
