"""Reporting periods: calendar day, week (Monday to Sunday) or month in the organisation's timezone.

A period is half open: its start is included and its end is excluded.
When a period is still running, the previous period is cut to the same elapsed
time, so "this week so far" is compared with "last week at the same point".
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

PERIOD_KINDS = ("day", "week", "month")
_MINIMUM = timedelta(seconds=1)


@dataclass(frozen=True)
class Period:
    kind: str
    start: datetime            # first instant, in the organisation's timezone
    full_end: datetime         # first instant after the whole calendar period
    in_progress: bool
    compare_start: datetime    # previous period, same elapsed time
    compare_end: datetime
    as_of: datetime | None     # "now" when the period is still running

    @property
    def start_date(self) -> date:
        return self.start.date()

    @property
    def end_date(self) -> date:
        """Last calendar day of the period, inclusive."""
        return (self.full_end - timedelta(days=1)).date()


def period_start(kind: str, anchor: date) -> date:
    if kind == "day":
        return anchor
    if kind == "week":
        return anchor - timedelta(days=anchor.weekday())  # Monday
    if kind == "month":
        return anchor.replace(day=1)
    raise ValueError(f"unknown period kind: {kind}")


def next_start(kind: str, start: date) -> date:
    if kind == "day":
        return start + timedelta(days=1)
    if kind == "week":
        return start + timedelta(days=7)
    if start.month == 12:
        return date(start.year + 1, 1, 1)
    return date(start.year, start.month + 1, 1)


def previous_start(kind: str, start: date) -> date:
    if kind == "day":
        return start - timedelta(days=1)
    if kind == "week":
        return start - timedelta(days=7)
    if start.month == 1:
        return date(start.year - 1, 12, 1)
    return date(start.year, start.month - 1, 1)


def _midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tz)


def resolve_period(kind: str, anchor: date, tz: ZoneInfo, now: datetime) -> Period:
    start_day = period_start(kind, anchor)
    start = _midnight(start_day, tz)
    full_end = _midnight(next_start(kind, start_day), tz)

    now_utc = now.astimezone(timezone.utc)
    in_progress = start.astimezone(timezone.utc) <= now_utc < full_end.astimezone(timezone.utc)

    if in_progress:
        elapsed = max(now_utc - start.astimezone(timezone.utc), _MINIMUM)
    else:
        elapsed = full_end.astimezone(timezone.utc) - start.astimezone(timezone.utc)

    prev_day = previous_start(kind, start_day)
    prev_start = _midnight(prev_day, tz)
    prev_full_end = start  # the previous period ends where this one starts
    prev_end_utc = min(
        prev_start.astimezone(timezone.utc) + elapsed,
        prev_full_end.astimezone(timezone.utc),
    )

    return Period(
        kind=kind,
        start=start,
        full_end=full_end,
        in_progress=in_progress,
        compare_start=prev_start,
        compare_end=prev_end_utc.astimezone(tz),
        as_of=now_utc.astimezone(tz) if in_progress else None,
    )


def day_bounds(start_day: date, end_day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Whole calendar days, end day included, as a half open range."""
    return _midnight(start_day, tz), _midnight(end_day + timedelta(days=1), tz)
