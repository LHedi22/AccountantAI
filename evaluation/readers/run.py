"""Runs one reader on the 30 demo invoices and keeps what it read, so that scoring needs no AI model.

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
    raise SystemExit(f"unknown reader: {name}")


def main(name: str) -> None:
    lines_of, out = reader(name), {}
    for path in sorted(p for p in FILES.glob("*/*") if p.is_file()):
        start = time.perf_counter()
        lines = lines_of(path)
        seconds = time.perf_counter() - start
        out[path.relative_to(FILES).as_posix()] = {
            "seconds": round(seconds, 2),
            "lines": [[v if isinstance(v, (str, int)) else round(v, 5) for v in astuple(l)] for l in lines]}
        print(f"{path.name}  {seconds:.1f} s  {len(lines)} lines", flush=True)
    READINGS.mkdir(exist_ok=True)
    (READINGS / f"{name}.json").write_text(json.dumps({"machine": platform.platform(), "files": out}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
