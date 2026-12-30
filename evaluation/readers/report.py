"""Scores the kept readings against the correct answers.   uv run python -m evaluation.readers.report"""
from __future__ import annotations

import json
from collections import Counter

from evaluation.readers.run import HERE, READINGS
from evaluation.readers.score import CRITICAL, FIELDS, marks, values
from workers.readers import fields
from workers.readers.shapes import Line, Reading

ANSWERS = {a["file"]: a for a in json.loads((HERE.parent / "demo" / "answers.json").read_text(encoding="utf-8"))}


def load(name: str) -> dict[str, dict]:
    """The fields that the current rules find in the kept lines of one reader."""
    kept = json.loads((READINGS / f"{name}.json").read_text(encoding="utf-8"))["files"]
    out = {}
    for file, r in kept.items():
        lines = [Line(*l) for l in r["lines"]]
        out[file] = values(Reading(name, fields.find(lines), lines))
    return out


def not_right(name: str) -> dict[tuple[str, str], str]:
    return {(file, k): m for file, got in load(name).items() for k, m in marks(got, ANSWERS[file]).items() if m != "right"}


def together(a: str, b: str) -> dict[str, Counter]:
    """Per critical field: both readers agree and are right, agree and are wrong, or a person must look."""
    first, second, out = load(a), load(b), {k: Counter() for k in CRITICAL}
    for file, answer in ANSWERS.items():
        right = marks(first[file], answer)
        for k in CRITICAL:
            x, y = first[file][k], second[file][k]
            out[k]["person" if x is None or x != y else "agreed" if right[k] == "right" else "agreed_wrong"] += 1
    return out


def main() -> None:
    names = sorted(p.stem for p in READINGS.glob("*.json"))
    for name in names:
        misses = not_right(name)
        count = Counter(misses.values())
        files = {f for f, _ in misses}
        kept = json.loads((READINGS / f"{name}.json").read_text(encoding="utf-8"))
        if set(kept["files"]) != set(ANSWERS):
            print(f"\nReader {name}: only {len(kept['files'])} invoices read so far")
            continue
        print(f"\nReader {name}: {len(ANSWERS) - len(files)} of {len(ANSWERS)} invoices fully right; "
              f"{count['empty']} fields empty, {count['wrong']} wrong, of {len(ANSWERS) * len(FIELDS)}")
        for (file, k), m in misses.items():
            print(f"  {file:18}{k:18}{m}{'  (critical)' if k in CRITICAL else ''}")
    if {"a", "b"} <= set(names):
        print("\nBoth readers together, critical fields, 30 invoices:")
        for k, c in together("a", "b").items():
            print(f"  {k:18}agreed and right {c['agreed']:3}   a person must look {c['person']:3}   agreed but wrong {c['agreed_wrong']:3}")


if __name__ == "__main__":
    main()
