"""Date helpers. Daybook keys days as local-calendar ``YYYY-MM-DD`` strings."""

from __future__ import annotations

import datetime as dt
import os
import re

KEY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

WEEKDAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]
WEEKDAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class DateError(ValueError):
    """Raised for dates the CLI cannot understand."""


def key_of(day: dt.date) -> str:
    return day.strftime("%Y-%m-%d")


def parse_key(key: str) -> dt.date:
    if not is_key(key):
        raise DateError("expected a date like 2026-12-03")
    try:
        return dt.date.fromisoformat(key)
    except ValueError as exc:
        raise DateError("expected a date like 2026-12-03") from exc


def is_key(value: object) -> bool:
    return isinstance(value, str) and bool(KEY_RE.match(value))


def add_days(day: dt.date, count: int) -> dt.date:
    return day + dt.timedelta(days=count)


def mon_idx(day: dt.date) -> int:
    """Monday-based weekday index (Monday = 0)."""
    return day.weekday()


def today_key() -> str:
    """The key for today, respecting the internal DAYBOOK_TODAY override."""
    override = os.environ.get("DAYBOOK_TODAY")
    if override:
        if not is_key(override):
            raise DateError("DAYBOOK_TODAY must be a date like 2026-12-03")
        return override
    return key_of(dt.date.today())


def parse_date_arg(value: str, today: str = None) -> dt.date:
    """Parse ``today``, ``yesterday``, ``tomorrow``, or an ISO date."""
    raw = (value or "").strip()
    lowered = raw.lower()
    base = parse_key(today) if today else parse_key(today_key())

    if lowered in ("today", "now", "t"):
        return base
    if lowered in ("yesterday", "y"):
        return add_days(base, -1)
    if lowered in ("tomorrow", "tom"):
        return add_days(base, 1)
    if is_key(lowered):
        try:
            return dt.date.fromisoformat(lowered)
        except ValueError as exc:
            raise DateError("that is not a real date: %s" % raw) from exc
    raise DateError(
        "invalid date %r (use today, yesterday, tomorrow, or YYYY-MM-DD)" % raw
    )


def fmt_long(day: dt.date) -> str:
    return "%s %d, %d" % (day.strftime("%A, %B"), day.day, day.year)


def fmt_short(day: dt.date) -> str:
    return "%s %d" % (day.strftime("%a, %b"), day.day)
