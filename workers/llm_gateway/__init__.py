"""The only place that may use an LLM. It answers one question: what is this expense?

It receives the product descriptions only, never the supplier, the client or an amount. It can only choose from a fixed list
or say "not sure", and code decides whether to accept that:

- three calls, each with the list in another order, must all give the same answer
- each answer must quote words that are really in the description
- anything else, such as a refusal or a malformed answer, becomes "not sure"
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from core.natures import NATURES, NOT_SURE

PROMPT = "1"        # raise it with any change to the question, the list or the rules below
CALLS = 3
HIDDEN = "[…]"
# Emails, then anything with six digits or more: phone numbers, tax IDs, bank accounts, contract numbers.
PRIVATE = re.compile(r"\S+@\S+|\+?\d(?:[\s./-]?\d){5,}\w*")

Ask = Callable[[list[str], list[str]], str | None]      # descriptions, natures in the order to show: the answer, or None


class NotAvailable(Exception):
    """No key, a refused key or a refused request. Asking again would give the same result."""


@dataclass
class Answer:
    lines: list[tuple[str, str]] = field(default_factory=list)      # nature and quoted words; empty means "not sure"
    said: list[str | None] = field(default_factory=list)            # every answer, word for word


def interpret(versions: list[list[str]], ask: Ask) -> Answer:
    """`versions` holds the same descriptions as each reader saw them. Every version must lead to the same answer."""
    calls = [([PRIVATE.sub(HIDDEN, t) for t in texts], order(n)) for texts in versions for n in range(CALLS)]
    with ThreadPoolExecutor(CALLS) as pool:
        said = list(pool.map(lambda call: ask(*call), calls))
    accepted = [accept(answer, texts) for answer, (texts, _) in zip(said, calls)]
    natures = {tuple(n for n, _ in a) if a else None for a in accepted}
    return Answer(accepted[0] if len(natures) == 1 and accepted[0] else [], said)


def order(n: int) -> list[str]:
    """The list, starting from another place each time, so that a habit of choosing by position shows."""
    names = [*NATURES, NOT_SURE]
    start = n * len(names) // CALLS
    return names[start:] + names[:start]


def accept(answer: str | None, texts: list[str]) -> list[tuple[str, str]] | None:
    """The nature and words for every description, or None if anything is missing, unsure, unlisted or misquoted."""
    try:
        rows = {row["line"]: (row["nature"], row["quote"].strip()) for row in json.loads(answer)["lines"]}
        if len(rows) != len(texts):
            return None
        out = [rows[n] for n in range(1, len(texts) + 1)]
    except (TypeError, ValueError, KeyError, AttributeError):
        return None
    for (nature, quote), text in zip(out, texts):
        if nature not in NATURES or len(re.findall(r"[^\W\d_]", quote)) < 3 or quote not in text:
            return None
    return out
