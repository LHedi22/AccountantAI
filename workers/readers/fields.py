"""Finds the invoice fields among the lines, by label and position. No guessing: a doubtful amount stays empty."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from statistics import median

from core.money_rules import parse_tnd, valid_tax_id
from workers.readers.shapes import Line, Value

MONTHS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()

# Labels are compared without accents, spaces or punctuation, because readers often lose them.
NET = re.compile(r"^(TOTALHT|MONTANTHT|TOTALHORSTAXES|TOTALHTVA)$")
TOTAL = re.compile(r"^(TOTALTTC|MONTANTTTC|NETAPAYER|TOTALAPAYER)(TND|DT)?$")
STAMP = re.compile(r"^(DROITDETIMBRE|TIMBREFISCAL|TIMBRE)$")
FODEC = re.compile(r"^FODEC1?%?$")
VAT = re.compile(r"^TVA(\d{1,2})%$")
BUYER = re.compile(r"^(CLIENT|DOIT|FACTUREA)$")
NUMBER = re.compile(r"^\s*(?:facture\s*)?(?:n\s*[°ºo]|num[ée]ro)\s*[:.]?\s*(\S.*)$", re.I)
DATE = re.compile(r"^\s*(?:date(?:\s*de\s*facture)?|le)\s*[:.]?\s*(\d.*)$", re.I)
TAX_ID = re.compile(r"(?<!\d)\d{7}\s*/?\s*[A-Z]\s*/?\s*[A-Z]\s*/?\s*[A-Z]\s*/?\s*\d{3}(?!\d)", re.I)
CASH = re.compile(r"PAYEENESPECES|REGLEENESPECES")


def plain(text: str) -> str:
    text = unicodedata.normalize("NFD", text.upper())
    return re.sub(r"[^A-Z0-9%]", "", text)


def money(text: str) -> int | None:
    try:
        return parse_tnd(re.sub(r"\s*([.,])\s*", r"\1", text))
    except ValueError:
        return None


def day(text: str) -> date | None:
    try:
        if m := re.fullmatch(r"(\d{2})\s*[/.-]\s*(\d{2})\s*[/.-]\s*(\d{4})", text.strip()):
            return date(int(m[3]), int(m[2]), int(m[1]))
        if m := re.fullmatch(r"(\d{1,2})(?:er)?\s*([^\W\d]+)\s*(\d{4})", text.strip()):
            return date(int(m[3]), MONTHS.index(plain(m[2]).lower()) + 1, int(m[1]))
    except ValueError:
        pass
    return None


def at(line: Line, value, text: str | None = None) -> Value:
    return Value(value, text or line.text, (line.x0, line.y0, line.x1, line.y1), line.page)


class Page:
    def __init__(self, lines: list[Line]):
        self.lines = lines
        wide = [l.slope for l in lines if l.x1 - l.x0 > .1]
        self.slope = median(wide) if wide else 0.0

    def level(self, l: Line) -> float:
        """Height of the line once a tilted page is straightened."""
        return l.y - self.slope * (l.x0 + l.x1) / 2

    def same_row(self, a: Line, b: Line) -> bool:
        return abs(self.level(a) - self.level(b)) < .75 * max(a.y1 - a.y0, b.y1 - b.y0)

    def right_of(self, label: Line) -> Line | None:
        """The nearest text on the same row, if it looks like an amount."""
        row = [l for l in self.lines if l is not label and l.x0 > label.x1 - .01 and self.same_row(label, l)]
        first = min(row, key=lambda l: l.x0, default=None)
        return first if first and re.search(r"\d", first.text) and not re.search(r"[A-Za-z%]{2}", first.text) else None


def find(lines: list[Line]) -> dict[str, Value]:
    """Fields of a one-page invoice. Every value keeps its place on the page."""
    page, out = Page([l for l in lines if l.page == 0]), {}

    def put(name: str, value: Value):
        """A field found twice with different values is doubtful, so it is emptied."""
        old = out.get(name)
        out[name] = value if old is None or old.value == value.value else Value(None, f"{old.text} | {value.text}", old.place, old.page)

    buyer = next((l for l in page.lines if BUYER.match(plain(l.text))), None)
    rates: dict[int, Value] = {}
    for l in page.lines:
        key = plain(l.text)
        for name, label in (("net", NET), ("total", TOTAL), ("stamp", STAMP), ("fodec", FODEC)):
            if label.match(key) and (v := page.right_of(l)):
                put(name, at(v, money(v.text)))
        if (m := VAT.match(key)) and (v := page.right_of(l)):
            rate = int(m[1])
            rates[rate] = at(v, None if rate in rates else money(v.text))
        if m := NUMBER.match(l.text):
            put("invoice_number", at(l, re.sub(r"\s+", " ", m[1]).strip(), m[1]))
        if m := DATE.match(l.text):
            put("invoice_date", at(l, day(m[1]), m[1]))
        if (m := TAX_ID.search(l.text)) and buyer:
            raw = re.sub(r"[\s/]", "", m[0].upper())
            put("buyer_tax_id" if page.level(l) > page.level(buyer) else "supplier_tax_id", at(l, raw if valid_tax_id(raw) else None, m[0]))
        if CASH.search(key):
            put("paid_in_cash", at(l, True))
    if rates:
        some = next(iter(rates.values()))
        known = {r: v.value for r, v in sorted(rates.items())}
        out["vat"] = Value(None if None in known.values() else known, " | ".join(v.text for v in rates.values()), some.place)
    if buyer:
        head = [l for l in page.lines if l.x0 < .5 and page.level(l) < page.level(buyer) and re.search(r"[^\W\d]{3}", l.text)]
        if head:
            top = min(head, key=page.level)
            out["supplier_name"] = at(top, re.sub(r"\s+", " ", top.text).strip())
    if (items := _items(page)) is not None:
        net = out.get("net")
        if net is None or net.value != sum(r["net"] for r in items.value):     # a row was missed or misread
            items = Value(None, items.text, items.place, items.page)
        out["lines"] = items
    return out


def _items(page: Page) -> Value | None:
    """The product table: description, quantity, unit price, VAT rate and amount before tax."""
    head = next((l for l in page.lines if plain(l.text) == "DESIGNATION"), None)
    if not head:
        return None
    titles = [l for l in page.lines if l is not head and page.same_row(head, l) and l.x0 > head.x1]
    names = {"QTE": "quantity", "PUHT": "unit", "TVA": "rate", "MONTANTHT": "net"}
    columns = {names[plain(t.text)]: t.x1 for t in titles if plain(t.text) in names}
    if len(columns) != 4:
        return None
    ends = [page.level(l) for l in page.lines if NET.match(plain(l.text)) and page.right_of(l)]
    if not ends:
        return None
    body = [l for l in page.lines if page.level(head) < page.level(l) < min(ends) and not page.same_row(head, l) and abs(page.level(l) - min(ends)) > .5 * (l.y1 - l.y0)]
    rows: list[dict] = []
    amounts = [l for l in body if abs(l.x1 - columns["net"]) < .04 and money(l.text) is not None]
    for a in sorted(amounts, key=page.level):
        row = {"text": "", "quantity": None, "unit": None, "rate": None, "net": money(a.text)}
        for l in sorted((l for l in body if page.same_row(a, l) and l is not a), key=lambda l: l.x0):
            name = min(columns, key=lambda c: abs(columns[c] - l.x1))
            if abs(columns[name] - l.x1) > .04 or l.x0 < head.x1 and re.search(r"[^\W\d]{3}", l.text):
                row["text"] = f"{row['text']} {l.text}".strip()
            elif name == "unit":
                row["unit"] = money(l.text)
            elif m := re.fullmatch(r"(\d+)\s*%?", l.text.strip()):
                row[name] = int(m[1])
        rows.append(row)
    if not rows:
        return None
    levels = [page.level(a) for a in sorted(amounts, key=page.level)]
    for l in sorted(body, key=page.level):      # a long description continues on the next line
        if l.x0 < head.x1 and not any(page.same_row(l, a) for a in amounts):
            above = [n for n, y in enumerate(levels) if y < page.level(l)]
            if above:
                rows[above[-1]]["text"] += " " + l.text
    whole = (min(l.x0 for l in body), min(l.y0 for l in body), max(l.x1 for l in body), max(l.y1 for l in body))
    return Value(rows, " / ".join(r["text"] for r in rows), whole)
