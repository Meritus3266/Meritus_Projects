from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.periods import (
    day_bounds,
    next_start,
    period_start,
    previous_start,
    resolve_period,
)

LAGOS = ZoneInfo("Africa/Lagos")
UTC = timezone.utc


def lagos(y, m, d, hh=0, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=LAGOS)


# ---------------------------------------------------------------- calendar maths

def test_weeks_start_on_monday():
    assert period_start("week", date(2026, 11, 5)) == date(2026, 11, 2)   # Thursday
    assert period_start("week", date(2026, 11, 2)) == date(2026, 11, 2)   # Monday itself
    assert period_start("week", date(2026, 11, 8)) == date(2026, 11, 2)   # Sunday belongs to that week
    assert period_start("week", date(2026, 11, 9)) == date(2026, 11, 9)


def test_month_and_day_starts():
    assert period_start("month", date(2026, 11, 28)) == date(2026, 11, 1)
    assert period_start("day", date(2026, 11, 5)) == date(2026, 11, 5)


def test_next_and_previous_cross_year_ends():
    assert next_start("month", date(2026, 12, 1)) == date(2027, 1, 1)
    assert previous_start("month", date(2027, 1, 1)) == date(2026, 12, 1)
    assert next_start("week", date(2026, 12, 28)) == date(2027, 1, 4)
    assert previous_start("week", date(2027, 1, 4)) == date(2026, 12, 28)
    assert next_start("day", date(2026, 12, 31)) == date(2027, 1, 1)


def test_unknown_kind_is_rejected():
    with pytest.raises(ValueError):
        period_start("year", date(2026, 1, 1))


def test_day_bounds_include_the_whole_end_day():
    start, end = day_bounds(date(2026, 10, 1), date(2026, 10, 19), LAGOS)
    assert start == lagos(2026, 10, 1)
    assert end == lagos(2026, 10, 20)
    assert day_bounds(date(2026, 10, 5), date(2026, 10, 5), LAGOS) == (lagos(2026, 10, 5), lagos(2026, 10, 6))


# ---------------------------------------------------------------- periods that are still running

def test_week_in_progress_compares_with_the_same_point_last_week():
    now = lagos(2026, 11, 5, 14, 0)  # Thursday 14:00
    p = resolve_period("week", date(2026, 11, 5), LAGOS, now)
    assert p.in_progress is True
    assert p.start == lagos(2026, 11, 2)
    assert p.full_end == lagos(2026, 11, 9)
    assert (p.start_date, p.end_date) == (date(2026, 11, 2), date(2026, 11, 8))
    assert p.compare_start == lagos(2026, 10, 26)
    assert p.compare_end == lagos(2026, 10, 29, 14, 0)   # last Thursday 14:00
    assert p.as_of == now


def test_day_in_progress_compares_with_yesterday_so_far():
    p = resolve_period("day", date(2026, 11, 5), LAGOS, lagos(2026, 11, 5, 9, 30))
    assert p.compare_start == lagos(2026, 11, 4)
    assert p.compare_end == lagos(2026, 11, 4, 9, 30)


def test_month_in_progress_is_cut_to_the_same_elapsed_time():
    p = resolve_period("month", date(2026, 11, 20), LAGOS, lagos(2026, 11, 20, 12, 0))
    assert p.compare_start == lagos(2026, 10, 1)
    assert p.compare_end == lagos(2026, 10, 20, 12, 0)


def test_month_comparison_never_runs_past_a_shorter_previous_month():
    # 31 March compared with February (28 days): cut at the end of February.
    p = resolve_period("month", date(2026, 3, 31), LAGOS, lagos(2026, 3, 31, 20, 0))
    assert p.compare_start == lagos(2026, 2, 1)
    assert p.compare_end == lagos(2026, 3, 1)
    assert p.compare_end == p.start


def test_leap_february_has_29_days():
    p = resolve_period("month", date(2028, 2, 10), LAGOS, lagos(2028, 3, 20))
    assert p.end_date == date(2028, 2, 29)
    assert p.in_progress is False


def test_exact_start_of_period_still_gives_a_valid_comparison_window():
    now = lagos(2026, 11, 2, 0, 0)  # the first instant of the week
    p = resolve_period("week", date(2026, 11, 2), LAGOS, now)
    assert p.in_progress is True
    assert p.compare_end == p.compare_start + timedelta(seconds=1)


# ---------------------------------------------------------------- finished and future periods

def test_finished_week_compares_with_the_whole_previous_week():
    p = resolve_period("week", date(2026, 10, 21), LAGOS, lagos(2026, 11, 5, 14, 0))
    assert p.in_progress is False and p.as_of is None
    assert p.start == lagos(2026, 10, 19) and p.full_end == lagos(2026, 10, 26)
    assert (p.compare_start, p.compare_end) == (lagos(2026, 10, 12), lagos(2026, 10, 19))


def test_finished_month_compares_with_the_whole_previous_month():
    p = resolve_period("month", date(2026, 10, 15), LAGOS, lagos(2026, 11, 5))
    assert (p.compare_start, p.compare_end) == (lagos(2026, 9, 1), lagos(2026, 10, 1))


def test_future_period_is_not_in_progress():
    p = resolve_period("month", date(2027, 1, 10), LAGOS, lagos(2026, 11, 5))
    assert p.in_progress is False and p.as_of is None


def test_the_boundary_instant_belongs_to_the_next_period():
    # Exactly midnight ending the week: that week is finished, the next one is running.
    now = lagos(2026, 11, 9, 0, 0)
    assert resolve_period("week", date(2026, 11, 5), LAGOS, now).in_progress is False
    assert resolve_period("week", date(2026, 11, 9), LAGOS, now).in_progress is True


def test_now_given_in_utc_is_read_in_the_organisation_timezone():
    now = datetime(2026, 11, 5, 23, 30, tzinfo=UTC)  # already Friday 00:30 in Lagos
    p = resolve_period("day", date(2026, 11, 6), LAGOS, now)
    assert p.in_progress is True and p.as_of == now


# ---------------------------------------------------------------- a timezone with daylight saving

def test_week_containing_a_clock_change_is_one_hour_shorter():
    ny = ZoneInfo("America/New_York")
    p = resolve_period("week", date(2026, 3, 4), ny, datetime(2026, 4, 1, tzinfo=UTC))
    length = p.full_end.astimezone(UTC) - p.start.astimezone(UTC)
    assert length == timedelta(hours=167)          # clocks went forward on 8 March
    assert p.end_date == date(2026, 3, 8)
