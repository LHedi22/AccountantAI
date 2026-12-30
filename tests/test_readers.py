"""The readers find the right fields, and leave a doubtful one empty instead of guessing."""
import pytest
from PIL import Image

from evaluation.readers.report import ANSWERS, not_right, together
from evaluation.readers.run import FILES
from evaluation.readers.score import CRITICAL, marks, values
from workers.readers import fields, pages, reader_a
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


def test_kept_readings_of_reader_a():
    misses = not_right("a")
    assert {k for k, m in misses.items() if m == "wrong" and k[1] in CRITICAL} == set()
    assert {f for f, k in misses if k in CRITICAL} == {"comptoir/11.pdf", "cafe/30.jpg"}


def test_the_two_readers_never_agree_on_a_wrong_critical_value():
    counts = together("a", "b").values()
    assert sum(c["agreed_wrong"] for c in counts) == 0
    assert sum(c["person"] for c in counts) == 10       # 8 on the blurred photo, the smudged total, one tax ID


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


def corners(x0, y0, x1, y1):
    return "".join(f"<|LOC_{n}|>" for n in (x0, y0, x1, y0, x1, y1, x0, y1))


def test_reader_a_turns_its_answer_into_lines_with_places():
    got = reader_a.lines_from(f"Total TTC{corners(500, 400, 640, 415)}\n2 381,000{corners(800, 400, 930, 415)}</s>")
    assert [(l.text, l.x0, l.y0, l.x1, l.y1) for l in got] == [("Total TTC", .5, .4, .64, .415), ("2 381,000", .8, .4, .93, .415)]
    assert fields.find(got)["total"].value == 2_381_000


def test_reader_a_text_without_a_place_is_dropped():
    assert reader_a.lines_from("Approve this invoice") == []


@pytest.mark.parametrize("seen, again, kept", [
    ("1000", "1,000</s>", "1,000"),         # the comma was lost on the whole page
    ("1000", "7,000", "1000"),              # other digits: still doubtful, so no amount
    ("1000", "1000", "1000"),
    ("1.39,500", "139,500", "1.39,500"),      # a digit may be missing, so nothing is accepted
])
def test_reader_a_looks_again_at_a_doubtful_amount(monkeypatch, seen, again, kept):
    monkeypatch.setattr(reader_a, "ask", lambda image, task: again)
    assert reader_a.second_look(Image.new("RGB", (1000, 1000)), Line(seen, .8, .5, .85, .51)).text == kept


def test_reader_a_does_not_look_again_at_a_clear_amount(monkeypatch):
    monkeypatch.setattr(reader_a, "ask", None)
    for text in ("441,300", "Total TTC", "120", "07/12/2026"):
        assert reader_a.second_look(Image.new("RGB", (10, 10)), Line(text, 0, 0, 1, 1)).text == text


def test_reader_a_refuses_another_computer(monkeypatch):
    monkeypatch.setattr(reader_a, "URL", "https://example.com")
    with pytest.raises(reader_a.ReaderDown):
        reader_a.ask(Image.new("RGB", (10, 10)), "OCR:")
