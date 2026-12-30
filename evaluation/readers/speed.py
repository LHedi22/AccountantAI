"""Times both readers on this computer, on one PDF, one scan and one photo, and checks what they read.

    uv run --group readers python -m evaluation.readers.speed
"""
from __future__ import annotations

import time

from evaluation.readers.report import ANSWERS
from evaluation.readers.run import FILES
from evaluation.readers.score import marks, values
from workers.readers import reader_a, reader_b

SAMPLE = ("comptoir/02.pdf", "comptoir/03.pdf", "comptoir/04.jpg")


def main() -> None:
    for name, read in (("B", reader_b.read), ("A", reader_a.read)):
        try:
            read(FILES / "comptoir/08.pdf")      # the first page also loads the model, so it is not counted
        except reader_a.ReaderDown as e:
            print(f"Reader {name} is not running: {e}")
            continue
        for file in SAMPLE:
            start = time.perf_counter()
            reading = read(FILES / file)
            seconds = time.perf_counter() - start
            bad = [f"{k} {m}" for k, m in marks(values(reading), ANSWERS[file]).items() if m != "right"]
            print(f"Reader {name}  {ANSWERS[file]['kind']:6}{seconds:6.1f} s   {', '.join(bad) or 'every field right'}", flush=True)


if __name__ == "__main__":
    main()
