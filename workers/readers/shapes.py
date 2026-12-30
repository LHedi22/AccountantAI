"""The one output format that both readers share."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Line:
    """Text printed in one piece. Positions are fractions of the page, from its top left corner."""
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    slope: float = 0.0          # how much the line drops from left to right, in page heights per page width
    page: int = 0

    @property
    def y(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass(frozen=True)
class Value:
    """A value with the text and the place it came from. `value` is None when the text is there but not certain."""
    value: Any
    text: str
    place: tuple[float, float, float, float]
    page: int = 0


@dataclass
class Reading:
    reader: str
    fields: dict[str, Value] = field(default_factory=dict)      # a field that was not found is absent
    lines: list[Line] = field(default_factory=list)
    version: str = ""
