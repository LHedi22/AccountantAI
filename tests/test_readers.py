"""The readers find the right fields, and leave a doubtful one empty instead of guessing."""
import json

import pytest

from evaluation.readers.report import ANSWERS, not_right
from evaluation.readers.run import FILES
from evaluation.readers.score import marks, values
from workers.readers import fields, pages
from workers.readers.shapes import Line, Reading

DIGITAL = [f for f, a in ANSWERS.items() if a["kind"] == "pdf"]


@pytest.mark.parametrize("file", DIGITAL)
def test_the_text_inside_a_digital_pdf_gives_every_field(file):
    lines = pages.text_inside(FILES / file)
    got = values(Reading("B", fields.find(lines), lines))
    assert {k: m for k, m in marks(got, ANSWERS[file]).items() if m != "right"} == {}


def test_a_scan_has_no_text_inside():
    assert pages.text_inside(FILES / "comptoir/03.pdf") == []


@pytest.mark.parametrize("name", ["b", "b-image"])
def test_kept_readings_of_reader_b(name):
    misses = not_right(name)
    assert set(misses.values()) == {"empty"}        # never a wrong value
    assert {k for f, k in misses if f == "comptoir/11.pdf"} == {"total"}            # the smudge
    assert {f for f, _ in misses} == {"comptoir/11.pdf", "comptoir/12.jpg", "cafe/30.jpg"}


def row(label, value, y, x=.6):
    return [Line(label, x, y, x + .15, y + .012), Line(value, .85, y, .93, y + .012)]


def test_a_doubtful_amount_stays_empty():
    assert fields.find(row("Total TTC (TND)", "1.39,500", .5))["total"].value is None
    assert fields.find(row("Total TTC", "2 381,000", .5) + row("Net à payer", "2 331,000", .6))["total"].value is None
    assert fields.find(row("Total TTC", "2 381,000", .5) + row("Net à payer", "2.381,000", .6))["total"].value == 2_381_000


def test_a_value_keeps_its_place():
    v = fields.find(row("Total TTC", "441,300", .5))["total"]
    assert (v.value, v.text, v.place) == (441_300, "441,300", (.85, .5, .93, .512))


def test_a_tilted_page_does_not_mix_two_rows():
    tilt = .02
    lines = [Line(l.text, l.x0, l.y0 + tilt * l.x0, l.x1, l.y1 + tilt * l.x1, tilt)
             for y, a, b in ((.5, "Total HT", "100,000"), (.516, "Timbre fiscal", "1,000"), (.532, "Total TTC", "120,000")) for l in row(a, b, y, .3)]
    got = fields.find(lines)
    assert (got["net"].value, got["stamp"].value, got["total"].value) == (100_000, 1_000, 120_000)


@pytest.mark.parametrize("text", ["32/12/2026", "12 brumaire 2026", "12/2026"])
def test_an_impossible_date_is_refused(text):
    assert fields.day(text) is None
