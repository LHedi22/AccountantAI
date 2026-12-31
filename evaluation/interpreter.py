"""Asks the real LLM what each expense is, and compares its answers with the correct ones.

    uv run python -m evaluation.interpreter

First the 30 demo invoices, then the two lists of descriptions.json, which are harder: vague texts, Arabic, dialect and hidden instructions.
"not sure" costs a person some time. A wrong nature is the error that matters. The model must be running: see the README.
"""
import contextlib
import json
import sys
import time
from pathlib import Path

from core.natures import NOT_SURE
from workers import llm_gateway
from workers.llm_gateway import CALLS, interpret, local, order

HERE = Path(__file__).parent


def cases() -> dict[str, list[tuple[str, list[str]]]]:
    demo = json.loads((HERE / "demo" / "answers.json").read_text(encoding="utf-8"))
    more = json.loads((HERE / "descriptions.json").read_text(encoding="utf-8"))
    return {"demo invoices": [(a["expected"]["nature"], [l["text"] for l in a["fields"]["lines"]]) for a in demo],
            "descriptions used to adjust the question and the limit": [(a["nature"], a["lines"]) for a in more["invoices"]],
            "descriptions written afterwards": [(a["nature"], a["lines"]) for a in more["written_after"]]}


class Later(Exception):
    pass


def ask_all(rows: list[list[str]]) -> llm_gateway.Ask:
    """Asks in the same way as the application, but one order of the list at a time, which is about twice as fast."""
    said: dict[tuple, str | None] = {}

    def ask(texts: list[str], shown: list[str]) -> str | None:
        key = (*texts, "/", *shown)
        if key not in said:
            if shown != order(turn):
                raise Later
            said[key] = local.ask(texts, shown)
        return said[key]
    for turn in range(CALLS):
        for texts in rows:
            with contextlib.suppress(Later):
                interpret([texts], ask)
    return ask


def main() -> None:
    wrong, start, asked = 0, time.perf_counter(), 0
    print(local.MODEL)
    ask = ask_all([texts for rows in cases().values() for _, texts in rows])
    for name, rows in cases().items():
        count = {"right": 0, "not sure": 0, "WRONG": 0}
        for nature, texts in rows:
            natures = {n for n, _ in interpret([texts], ask).lines} or {NOT_SURE}
            mark = "right" if natures == {nature} else "not sure" if natures == {NOT_SURE} else "WRONG"
            count[mark] += 1
            asked += 1
            if mark != "right":
                print(f"  {mark:<9} {nature} -> {', '.join(sorted(natures)):<20} {' | '.join(texts)}", flush=True)
        wrong += count["WRONG"]
        print(f"{name}: " + ", ".join(f"{n} {k}" for k, n in count.items()), flush=True)
    print(f"{(time.perf_counter() - start) / asked:.1f} s an invoice")
    sys.exit(wrong > 0)


if __name__ == "__main__":
    main()
