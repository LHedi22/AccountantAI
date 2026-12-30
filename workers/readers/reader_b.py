"""Reader B: the text inside a digital PDF, or PP-OCRv6, which recognises characters line by line."""
from __future__ import annotations

from functools import cache
from importlib.metadata import version
from pathlib import Path

import numpy as np

from workers.readers import fields, pages
from workers.readers.shapes import Line, Reading


@cache
def _engine():
    from rapidocr import RapidOCR       # PP-OCRv6 small, shipped inside the package: no download, works offline
    return RapidOCR(params={"Global.log_level": "error"})


def recognise(path: Path) -> list[Line]:
    """Reads the page image, even when the PDF holds its own text."""
    out = []
    for n, image in enumerate(pages.images(path)):
        w, h = image.size
        found = _engine()(np.asarray(image)[:, :, ::-1])
        for text, box in zip(found.txts or (), found.boxes if found.boxes is not None else ()):
            (ax, ay), (bx, by), (cx, cy), (dx, dy) = box.tolist()       # clockwise from the top left
            slope = ((by - ay) / h) / max((bx - ax) / w, 1e-6)
            out.append(Line(text, min(ax, dx) / w, min(ay, by) / h, max(bx, cx) / w, max(cy, dy) / h, slope, n))
    return out


def read(path: Path) -> Reading:
    if lines := pages.text_inside(path):
        return Reading("B", fields.find(lines), lines, "pdf-text")
    lines = recognise(path)
    return Reading("B", fields.find(lines), lines, f"PP-OCRv6-small rapidocr {version('rapidocr')}")
