"""Asks the real LLM about the 30 demo invoices and compares its answers with the correct ones.

    uv run --env-file .env python -m evaluation.interpreter

Needs ANTHROPIC_API_KEY in .env. It makes 90 calls. "not sure" costs a person some time. A wrong nature is the error that matters.
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.natures import NOT_SURE
from workers.llm_gateway import claude, interpret

ANSWERS = Path(__file__).parent / "demo" / "answers.json"


def main() -> None:
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise SystemExit(__doc__)
    ask, answers = claude.connect(key), json.loads(ANSWERS.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda a: interpret([[l["text"] for l in a["fields"]["lines"]]], ask), answers))
    count = {"right": 0, "not sure": 0, "wrong": 0}
    for a, answer in zip(answers, got):
        natures = {n for n, _ in answer.lines} or {NOT_SURE}
        mark = "right" if natures == {a["expected"]["nature"]} else "not sure" if natures == {NOT_SURE} else "wrong"
        count[mark] += 1
        print(f"{a['file']:<16} {mark:<9} {', '.join(sorted(natures)):<20} {' | '.join(l['text'] for l in a['fields']['lines'])}")
    print(f"\n{claude.MODEL}: " + ", ".join(f"{n} {k}" for k, n in count.items()))
    sys.exit(count["wrong"] > 0)


if __name__ == "__main__":
    main()
