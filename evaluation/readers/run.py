"""Runs one reader on the 30 demo invoices and keeps what it read, so that scoring needs no AI model.

    uv run --group readers python -m evaluation.readers.run a          reader A, with its server started
    uv run --group readers python -m evaluation.readers.run b          reader B
    uv run --group readers python -m evaluation.readers.run b-image    reader B on page images only, digital PDFs included
"""
from __future__ import annotations

import json
import platform
import sys
import time
from dataclasses import astuple
from pathlib import Path

from workers.readers.reader_a import ReaderDown

HERE = Path(__file__).parent
FILES = HERE.parent / "demo" / "files"
READINGS = HERE / "readings"


def reader(name: str):
    if name in ("b", "b-image"):
        from workers.readers import pages, reader_b
        reader_b.recognise(FILES / "comptoir/03.pdf")       # loads the model, so that loading is not counted
        if name == "b-image":
            return reader_b.recognise
        return lambda path: pages.text_inside(path) or reader_b.recognise(path)
    if name == "a":
        from workers.readers import reader_a
        return reader_a.recognise
    raise SystemExit(f"unknown reader: {name}")


def main(name: str, *only: str) -> None:
    """Reads every invoice, or only the given files. Saves after each one, because reader A can take long."""
    lines_of, target = reader(name), READINGS / f"{name}.json"
    READINGS.mkdir(exist_ok=True)
    out = json.loads(target.read_text(encoding="utf-8"))["files"] if only and target.exists() else {}
    paths = sorted(p for p in FILES.glob("*/*") if p.is_file())
    for path in [p for p in paths if not only or p.relative_to(FILES).as_posix() in only]:
        start = time.perf_counter()
        failed = None
        try:
            lines = lines_of(path)
        except ReaderDown as e:         # kept as "nothing read", with the reason
            lines, failed = [], str(e)
        seconds = time.perf_counter() - start
        out[path.relative_to(FILES).as_posix()] = {
            "seconds": round(seconds, 2), "failed": failed,
            "lines": [[v if isinstance(v, (str, int)) else round(v, 5) for v in astuple(l)] for l in lines]}
        target.write_text(json.dumps({"machine": platform.platform(), "files": dict(sorted(out.items()))}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{path.name}  {seconds:.1f} s  {len(lines)} lines  {failed or ''}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
