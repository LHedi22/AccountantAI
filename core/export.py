"""The file that takes signed entries to the accounting software: one row per entry line, amounts with exactly three decimals."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date

VERSION = "1"
HEADER = ("Écriture", "Date", "Journal", "Compte", "Libellé du compte", "Libellé", "Pièce", "Matricule du tiers", "Débit", "Crédit",
          "Annule", "Remplace", "Approuvée par")


@dataclass(frozen=True)
class Entry:
    number: int
    day: date
    journal: str
    label: str
    piece: str
    supplier_tax_id: str
    approved_by: str
    lines: tuple[tuple[str, str, int, int], ...]    # account, its label, debit, credit
    reverses: str = ""          # the reference of the entry that this one cancels
    corrects: str = ""          # the reference of the entry that this one replaces


def reference(journal: str, period: date, number: int) -> str:
    """Never used twice in a company, so an entry imported twice can be seen."""
    return f"{journal}-{period:%Y-%m}-{number:04}"


def plain(millimes: int) -> str:
    """1234567 to '1234,567': no thousands separator, because software reads this."""
    if millimes < 0:
        raise ValueError("negative")
    return f"{millimes // 1000},{millimes % 1000:03}"


def harmless(text: str) -> str:
    """A spreadsheet runs a cell that starts like a formula. This text comes from an invoice, so it must stay text."""
    text = " ".join(text.split())
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def to_csv(period: date, entries: list[Entry]) -> bytes:
    """Semicolons, decimal commas and a byte-order mark, so that Excel in French opens it as it is."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(HEADER)
    for e in entries:
        if sum(d for _, _, d, _ in e.lines) != sum(c for _, _, _, c in e.lines) or len(e.lines) < 2:
            raise ValueError(f"entry {e.number} is not balanced")
        for account, label, debit, credit in e.lines:
            w.writerow([reference(e.journal, period, e.number), f"{e.day:%d/%m/%Y}", e.journal, account, harmless(label), harmless(e.label),
                        harmless(e.piece), harmless(e.supplier_tax_id), plain(debit), plain(credit), e.reverses, e.corrects, harmless(e.approved_by)])
    return out.getvalue().encode("utf-8-sig")
