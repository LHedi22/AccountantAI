"""Opens an uploaded file: page images for the readers, or the text that a digital PDF already holds."""
from __future__ import annotations

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

from workers.readers.shapes import Line

DPI = 200


def images(path: Path) -> list[Image.Image]:
    if path.suffix.lower() == ".pdf":
        with pdfium.PdfDocument(path) as doc:
            return [p.render(scale=DPI / 72).to_pil().convert("RGB") for p in doc]
    return [ImageOps.exif_transpose(Image.open(path, formats=("JPEG", "PNG"))).convert("RGB")]


def text_inside(path: Path) -> list[Line]:
    """Lines from the PDF's own text. Empty for a scan or a photo."""
    if path.suffix.lower() != ".pdf":
        return []
    out = []
    with pdfium.PdfDocument(path) as doc:
        for n, page in enumerate(doc):
            w, h = page.get_size()
            text = page.get_textpage()
            for words, left, bottom, right, top in _runs(text):
                out.append(Line(words, left / w, (h - top) / h, right / w, (h - bottom) / h, page=n))
    return out


def _runs(text) -> list[tuple[str, float, float, float, float]]:
    """Characters that follow each other on one line, until a gap wider than a normal space."""
    runs = []
    for i in range(text.count_chars()):
        char = text.get_text_range(i, 1)
        if not char.strip():
            if runs and char not in "\r\n":
                runs[-1][0] += " "
            continue
        left, bottom, right, top = text.get_charbox(i, loose=True)      # full letter height, the same for "." and "E"
        if runs:
            r, size = runs[-1], top - bottom
            if abs(bottom - r[2]) < size * .2 and -size * .3 < left - r[3] < size * .6:
                r[0], r[3], r[4] = r[0] + char, max(right, r[3]), max(top, r[4])
                continue
        runs.append([char, left, bottom, right, top])
    return [(r[0].strip(), *r[1:]) for r in runs]
