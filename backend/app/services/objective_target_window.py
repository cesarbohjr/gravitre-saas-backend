"""Resolve stated calendar horizons without inventing a target or a rolling window."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone

_STATED = re.compile(r"\b(next|this|current)\s+(week|month|quarter|year)\b")


def _period(day: date, unit: str) -> tuple[date, date]:
    if unit == "week":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=6)
    if unit == "year":
        return date(day.year, 1, 1), date(day.year, 12, 31)
    first = day.month if unit == "month" else ((day.month - 1) // 3) * 3 + 1
    last = first if unit == "month" else first + 2
    return date(day.year, first, 1), date(day.year, last, calendar.monthrange(day.year, last)[1])


def explicit_calendar_window(statement: str, now: datetime) -> dict[str, str] | None:
    """Use an explicit UTC calendar, inclusive boundaries, and no unstated estimate."""
    if now.utcoffset() is None:
        raise ValueError("Calendar resolution requires an aware clock")
    match = _STATED.search(str(statement or "").lower())
    if match is None:
        return None
    direction, unit = match.groups()
    today = now.astimezone(timezone.utc).date()
    start, end = _period(today, unit)
    if direction == "next":
        start, end = _period(end + timedelta(days=1), unit)
    else:
        start = today
    return {"kind":"dated", "period":unit, "start":start.isoformat(), "end":end.isoformat(),
            "timezone":"UTC", "source":"stated"}
