"""Opens an uploaded file for the first time, counts its pages, and judges whether it can be read at all."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageFilter

from workers.readers import pages

VERSION = "1"
MAX_PIXELS = 60_000_000         # a small file can unfold into an enormous picture
MAX_POINTS = 2400               # longest side of a PDF page: twice A3
MIN_SIDE = 900                  # pixels. Below this, small print on an A4 page is lost
SHOWN = 5                       # pages shown to a person
SHOWN_SIDE = 2400               # pixels, longest side of a picture shown to a person
SHARP = 30                      # see sharpness(). Set on invented photos; real ones may need another limit


@dataclass(frozen=True)
class Opened:
    page_count: int | None
    problem: str | None = None      # a hold reason


def sharpness(image: Image.Image) -> int:
    """Strength of the strongest 1% of edges, from 0 to 255, at a fixed page width.
    Printed letters give about 70 or more on a clear photo, whatever the amount of text, and under 10 when it is blurred."""
    grey = image.convert("L").resize((1000, max(3, round(image.height * 1000 / image.width))), Image.Resampling.LANCZOS)
    counts = grey.filter(ImageFilter.GaussianBlur(1)).filter(ImageFilter.FIND_EDGES).crop((1, 1, 999, grey.height - 1)).histogram()
    left = sum(counts) // 100
    for level in range(255, -1, -1):
        left -= counts[level]
        if left < 0:
            return level
    return 0


def inspect(path: Path) -> Opened:
    try:
        if path.suffix == ".pdf":
            with pdfium.PdfDocument(path) as doc:
                count = len(doc)
                if count == 0:
                    return Opened(None, "unreadable")
                if count > 1:       # only one page is read, so a second one could hold another invoice
                    return Opened(count, "several_pages")
                if max(doc[0].get_size()) > MAX_POINTS:
                    return Opened(count, "unreadable")
        else:
            with Image.open(path, formats=("JPEG", "PNG")) as image:
                if image.width * image.height > MAX_PIXELS:
                    return Opened(1, "unreadable")
        image = pages.images(path)[0]
        bad = min(image.size) < MIN_SIDE or sharpness(image) < SHARP
        return Opened(1, "unreadable" if bad else None)
    except (pdfium.PdfiumError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        return Opened(None, "unreadable")       # damaged, locked with a password, or not what it claims to be


def pictures(path: Path) -> list[tuple[bytes, int, int]]:
    """The first pages as (JPEG, width, height) for a person to look at, also when the readers cannot use them.
    Empty when the file does not open."""
    out = []
    try:
        if path.suffix == ".pdf":
            with pdfium.PdfDocument(path) as doc:
                for n in range(min(len(doc), SHOWN)):
                    longest = max(doc[n].get_size())
                    out.append(_jpeg(doc[n].render(scale=min(pages.DPI / 72, SHOWN_SIDE / longest)).to_pil()))
        else:
            with Image.open(path, formats=("JPEG", "PNG")) as image:
                if image.width * image.height > MAX_PIXELS:
                    return []
            out.append(_jpeg(pages.images(path)[0]))
    except (pdfium.PdfiumError, Image.DecompressionBombError, OSError, ValueError, SyntaxError, ZeroDivisionError):
        pass
    return out


def _jpeg(image: Image.Image) -> tuple[bytes, int, int]:
    image = image.convert("RGB")
    image.thumbnail((SHOWN_SIDE, SHOWN_SIDE), Image.Resampling.LANCZOS)
    kept = io.BytesIO()
    image.save(kept, "JPEG", quality=85)
    return kept.getvalue(), image.width, image.height
