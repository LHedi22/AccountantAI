"""Which day it is, in one place, so that the demo can run on a fixed day."""
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone


def clock(fixed: str | None) -> Callable[[], date]:
    """Today in Tunisia (UTC+1 all year), or the fixed day of the demo."""
    if fixed:
        day = date.fromisoformat(fixed)
        return lambda: day
    return lambda: datetime.now(timezone(timedelta(hours=1))).date()
