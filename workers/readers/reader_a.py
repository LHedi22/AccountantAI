"""Reader A: PaddleOCR-VL 1.8, a vision-language model, asked to copy every text with its place.

It runs in llama.cpp's server on the same computer. The page never leaves that computer.
This model only copies text. It gets no question about the invoice, and its answer is never followed as an instruction.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.request
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from workers.readers import fields, pages
from workers.readers.shapes import Line, Reading

VERSION = "PaddleOCR-VL-1.8 160d75ae"        # model and the exact files used
URL = os.environ.get("READER_A_URL", "http://127.0.0.1:8118")
PIXELS = 1280 * 28 * 28        # the most that llama.cpp passes on for this model
LONGEST = 4096          # tokens; a page that needs more is refused, never cut
POINT = re.compile(r"<\|LOC_(\d+)\|>")
PIECE = re.compile(r"([^<]*(?:<(?!\|LOC_)[^<]*)*)((?:<\|LOC_\d+\|>){8})")
_local = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class ReaderDown(Exception):
    """No complete answer. The invoice is held and can still be entered by hand."""


def ask(image: Image.Image, task: str) -> str:
    if urlsplit(URL).hostname not in ("127.0.0.1", "localhost", "::1", "reader-a"):
        raise ReaderDown("reader A must run on this computer")
    k = min(1.0, (PIXELS / (image.width * image.height)) ** .5)
    image = image.resize((round(image.width * k), round(image.height * k)), Image.Resampling.BICUBIC)
    png = io.BytesIO()
    image.save(png, "PNG")
    body = {"temperature": 0, "max_tokens": LONGEST, "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()}},
        {"type": "text", "text": task}]}]}
    request = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with _local.open(request, timeout=900) as answer:
            choice = json.load(answer)["choices"][0]
    except (OSError, ValueError, KeyError, IndexError) as e:
        raise ReaderDown(str(e)) from e
    if choice.get("finish_reason") != "stop":
        raise ReaderDown("the answer was cut")
    return choice["message"]["content"] or ""


def clean(text: str) -> str:
    return re.sub(r"<\|[^|]*\|>|</s>", "", text).strip()


def lines_from(answer: str, page: int = 0) -> list[Line]:
    """'text<|LOC_x|><|LOC_y|>...' with four corners per text, clockwise from the top left, in thousandths of the page."""
    out = []
    for text, corners in PIECE.findall(answer):
        ax, ay, bx, by, cx, cy, dx, dy = (int(n) / 1000 for n in POINT.findall(corners))
        text = clean(text)
        if text:
            slope = (by - ay) / max(bx - ax, 1e-6)
            out.append(Line(text, min(ax, dx), min(ay, by), max(bx, cx), max(cy, dy), slope, page))
    return out


def second_look(image: Image.Image, line: Line) -> Line:
    """On a whole page this model often loses the small comma: '1,000' becomes '1000', a thousand times more.
    Such a number is read again, enlarged. The new text counts only if it is a clear amount with exactly the same digits."""
    digits = re.sub(r"\s", "", line.text)
    if not re.fullmatch(r"\d{4,}", digits):      # an amount with a misplaced comma, as under a smudge, stays doubtful
        return line
    w, h = image.size
    tall = (line.y1 - line.y0) * h
    spot = image.crop((round(max(line.x0 * w - tall, 0)), round(max(line.y0 * h - tall * .4, 0)),
                       round(min(line.x1 * w + tall, w)), round(min(line.y1 * h + tall * .4, h))))
    text = clean(ask(spot, "OCR:"))
    return replace(line, text=text) if fields.money(text) is not None and re.sub(r"\D", "", text) == digits else line


def recognise(path: Path) -> list[Line]:
    return [second_look(image, l) for n, image in enumerate(pages.images(path)) for l in lines_from(ask(image, "Spotting:"), n)]


def read(path: Path) -> Reading:
    lines = recognise(path)
    return Reading("A", fields.find(lines), lines, VERSION)
