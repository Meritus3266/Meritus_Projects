import asyncio
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.assistant_exec import AssistantUserError, execute, resolve_time
from app.services.assistant_plan import Plan, TimeSpec

LAGOS = ZoneInfo("Africa/Lagos")
NOW = datetime(2026, 11, 5, 13, 0, tzinfo=timezone.utc)   # Thursday 5 November 2026, 14:00 in Lagos
TOKEN = "supervisor-token"


def at(spec):
    return resolve_time(spec, LAGOS, NOW)


# ---------------------------------------------------------------- working out the dates

def test_today_and_yesterday():
    today = at(TimeSpec("day", 0))
    assert today.label == "today (Thu 5 Nov 2026)"
    assert today.start.isoformat() == "2026-11-05T00:00:00+01:00"
    assert today.end.isoformat() == "2026-11-06T00:00:00+01:00"
    assert today.in_progress is True
    assert today.compare_start.isoformat() == "2026-11-04T00:00:00+01:00"
    assert today.compare_end.isoformat() == "2026-11-04T14:00:00+01:00"
    assert today.compare_label == "the same point in the previous day (Wed 4 Nov 2026)"

    yesterday = at(TimeSpec("day", -1))
    assert yesterday.label == "yesterday (Wed 4 Nov 2026)"
    assert yesterday.in_progress is False
    assert yesterday.compare_label == "the previous day (Tue 3 Nov 2026)"


def test_weeks_run_monday_to_sunday():
    this_week = at(TimeSpec("week", 0))
    assert this_week.label == "this week (Mon 2 Nov to Sun 8 Nov 2026)"
    assert (this_week.start_date, this_week.end_date) == (date(2026, 11, 2), date(2026, 11, 8))
    assert this_week.compare_label == "the same point in the previous week (Mon 26 Oct to Thu 29 Oct 2026)"

    last_week = at(TimeSpec("week", -1))
    assert last_week.label == "last week (Mon 26 Oct to Sun 1 Nov 2026)"
    assert last_week.end.isoformat() == "2026-11-02T00:00:00+01:00"
    assert last_week.compare_label == "the previous week (Mon 19 Oct to Sun 25 Oct 2026)"

    assert at(TimeSpec("week", -3)).label == "the week of Mon 12 Oct to Sun 18 Oct 2026"


def test_months_including_across_a_year_boundary():
    assert at(TimeSpec("month", 0)).label == "this month (November 2026)"
    assert at(TimeSpec("month", -1)).label == "last month (October 2026)"
    assert at(TimeSpec("month", -2)).label == "September 2026"
    assert at(TimeSpec("month", -10)).label == "January 2026"
    december = at(TimeSpec("month", -11))
    assert december.label == "December 2025"
    assert (december.start_date, december.end_date) == (date(2025, 12, 1), date(2025, 12, 31))


def test_last_n_days_include_today_and_compare_with_the_n_days_before():
    r = at(TimeSpec("last_days", days=7))
    assert r.label == "the last 7 days (Fri 30 Oct to Thu 5 Nov 2026)"
    assert r.start.isoformat() == "2026-10-30T00:00:00+01:00"
    assert r.end.isoformat() == "2026-11-06T00:00:00+01:00"
    assert r.compare_start.isoformat() == "2026-10-23T00:00:00+01:00"
    assert r.compare_end.isoformat() == "2026-10-30T00:00:00+01:00"
    assert r.compare_label == "the 7 days before that (Fri 23 Oct to Thu 29 Oct 2026)"


def test_explicit_ranges():
    r = at(TimeSpec("range", start=date(2026, 10, 1), end=date(2026, 10, 19)))
    assert r.label == "Thu 1 Oct to Mon 19 Oct 2026"
    assert r.end.isoformat() == "2026-10-20T00:00:00+01:00"          # the end day is included
    assert r.compare_label == "the 19 days before that (Sat 12 Sep to Wed 30 Sep 2026)"
    assert r.compare_end == r.start

    assert at(TimeSpec("range", start=date(2026, 10, 19), end=date(2026, 10, 19))).label == "Mon 19 Oct 2026"
    across = at(TimeSpec("range", start=date(2026, 12, 15), end=date(2027, 1, 8)))
    assert across.label == "Tue 15 Dec 2026 to Fri 8 Jan 2027"


def test_a_range_over_400_days_is_refused_with_a_message():
    with pytest.raises(AssistantUserError) as info:
        at(TimeSpec("range", start=date(2025, 1, 1), end=date(2026, 10, 1)))
    assert "400 days" in str(info.value)


def test_a_moment_just_after_midnight_in_lagos_is_the_new_day():
    just_after = datetime(2026, 11, 5, 23, 30, tzinfo=timezone.utc)   # 00:30 on Friday 6 November in Lagos
    assert resolve_time(TimeSpec("day", 0), LAGOS, just_after).label == "today (Fri 6 Nov 2026)"


# ---------------------------------------------------------------- running a plan

class FakeSB:
    def __init__(self, **results):
        self.results = results
        self.calls = []

    async def user_rpc(self, token, function, body):
        self.calls.append((token, function, body))
        result = self.results[function]
        return result(body) if callable(result) else result


def run(plan, sb, spec=None, categories=None):
    resolved = at(spec) if spec else None
    return asyncio.run(
        execute(plan, sb=sb, token=TOKEN, resolved=resolved, categories=categories or CATEGORIES, tz_name="Africa/Lagos")
    )


CATEGORIES = [
    {"id": "cat-feedback", "name": "Customer Feedback"},
    {"id": "cat-member", "name": "Not a Member of APC"},
    {"id": "cat-wrong", "name": "Wrong Number / Incorrect Contact Details"},
]


def counts_row(total=0, feedback=0, positive=0, negative=0, neutral=0, pending=0, failed=0, review=0):
    return [{"total_reports": total, "feedback_reports": feedback, "positive": positive, "negative": negative,
             "neutral": neutral, "pending": pending, "failed": failed, "review_flagged": review}]


def test_overview_makes_one_call_without_a_comparison():
    sb = FakeSB(analytics_overview=counts_row(12, 10, 3, 5, 0, 2, 0, 1))
    result = run(Plan("overview", TimeSpec("week", 0), focus="negative"), sb, TimeSpec("week", 0))
    assert len(sb.calls) == 1
    token, function, body = sb.calls[0]
    assert (token, function) == (TOKEN, "analytics_overview")
    assert body == {"p_start": "2026-11-02T00:00:00+01:00", "p_end": "2026-11-09T00:00:00+01:00"}
    assert result.data["counts"]["negative"] == 5 and result.data["counts"]["classified_feedback"] == 8
    assert "previous_counts" not in result.data


def test_overview_with_a_comparison_asks_for_both_windows_and_calculates_the_change():
    def answer(body):
        return counts_row(12, 10, 3, 5) if body["p_start"].startswith("2026-11-02") else counts_row(8, 6, 3, 2)

    sb = FakeSB(analytics_overview=answer)
    spec = TimeSpec("week", 0)
    result = run(Plan("overview", spec, focus="negative", compare=True), sb, spec)
    windows = [(c[2]["p_start"], c[2]["p_end"]) for c in sb.calls]
    assert windows == [
        ("2026-11-02T00:00:00+01:00", "2026-11-09T00:00:00+01:00"),
        ("2026-10-26T00:00:00+01:00", "2026-10-29T14:00:00+01:00"),
    ]
    assert result.data["change"]["negative"] == {"absolute": 3, "percent": 150.0}
    assert result.data["change"]["positive"] == {"absolute": 0, "percent": 0.0}
    assert result.data["previous_counts"]["total_reports"] == 8


def test_overview_drilldown_points_at_the_reports_behind_the_figure():
    spec = TimeSpec("week", 0)
    sb = FakeSB(analytics_overview=counts_row(1, 1, 0, 1))
    negative = run(Plan("overview", spec, focus="negative"), sb, spec).drilldown
    assert negative == {"endpoint": "/api/v1/reports", "method": "GET",
                        "params": {"sentiment": "Negative", "start_date": "2026-11-02", "end_date": "2026-11-08"}}
    pending = run(Plan("overview", spec, focus="pending"), sb, spec).drilldown
    assert pending["endpoint"] == "/api/v1/analytics/queue" and pending["params"]["status"] == "pending"
    total = run(Plan("overview", spec, focus="total"), sb, spec).drilldown
    assert total["params"] == {"start_date": "2026-11-02", "end_date": "2026-11-08"}


def test_breakdown_by_category_selects_the_asked_category():
    rows = [
        {"category_id": "cat-feedback", "category_name": "Customer Feedback", "report_count": 5},
        {"category_id": "cat-member", "category_name": "Not a Member of APC", "report_count": 0},
        {"category_id": "cat-wrong", "category_name": "Wrong Number / Incorrect Contact Details", "report_count": 3},
    ]
    spec = TimeSpec("day", 0)
    sb = FakeSB(analytics_by_category=rows)
    result = run(Plan("breakdown_by_category", spec, category="Wrong Number / Incorrect Contact Details"), sb, spec)
    assert result.data["selected"] == {"category_id": "cat-wrong", "name": "Wrong Number / Incorrect Contact Details", "report_count": 3}
    assert result.data["total_reports"] == 8
    assert result.drilldown["params"]["category_id"] == "cat-wrong"
    assert run(Plan("breakdown_by_category", spec), sb, spec).data["selected"] is None


AGENTS = [
    {"agent_id": "a1", "agent_name": "Ada Obi", "total_reports": 4, "feedback_reports": 3, "positive": 1, "negative": 1, "neutral": 0, "pending": 1, "failed": 0},
    {"agent_id": "a2", "agent_name": "Ada Eze", "total_reports": 9, "feedback_reports": 5, "positive": 2, "negative": 2, "neutral": 1, "pending": 0, "failed": 0},
    {"agent_id": "a3", "agent_name": "Chidi Nwosu", "total_reports": 0, "feedback_reports": 0, "positive": 0, "negative": 0, "neutral": 0, "pending": 0, "failed": 0},
]


def agents(plan_agent=None):
    spec = TimeSpec("month", 0)
    return run(Plan("breakdown_by_agent", spec, agent_name=plan_agent), FakeSB(analytics_by_agent=AGENTS), spec)


def test_agents_are_ranked_by_reports_then_name():
    result = agents()
    assert [a["agent_name"] for a in result.data["agents"]] == ["Ada Eze", "Ada Obi", "Chidi Nwosu"]
    assert result.data["total_reports"] == 13 and result.data["agent_count"] == 3


def test_a_named_agent_is_found_by_full_name_or_part_of_it():
    assert agents("Chidi").data["selected"]["agent_id"] == "a3"
    assert agents("nwosu chidi").data["selected"]["agent_id"] == "a3"      # any order
    assert agents("ada obi").data["selected"]["agent_id"] == "a1"          # exact beats partial


def test_a_name_that_fits_several_agents_needs_clarification():
    result = agents("Ada")
    assert result.outcome == "agent_ambiguous" and set(result.data["matches"]) == {"Ada Obi", "Ada Eze"}


def test_an_unknown_agent_is_reported_with_the_known_names():
    result = agents("Zed")
    assert result.outcome == "agent_not_found" and "Ada Eze" in result.data["known_agents"]


def test_timeseries_passes_bucket_and_timezone():
    spec = TimeSpec("last_days", days=14)
    rows = [{"bucket_start": "2026-10-23", "total_reports": 2, "feedback_reports": 1, "positive": 1, "negative": 0, "neutral": 0, "pending": 0, "failed": 0}]
    sb = FakeSB(analytics_timeseries=rows)
    result = run(Plan("timeseries", spec, bucket="week"), sb, spec)
    body = sb.calls[0][2]
    assert body["p_bucket"] == "week" and body["p_tz"] == "Africa/Lagos"
    assert result.data["points"][0]["total_reports"] == 2


def queue_row(**over):
    row = {"q_analysis_id": "an1", "q_report_id": "r1", "q_agent_id": "a1", "q_agent_name": "Ada Obi",
           "q_category_name": "Customer Feedback", "q_phone_masked": "0803***4567", "q_description": "slow service",
           "q_status": "completed", "q_sentiment": "Negative", "q_confidence": "0.6", "q_review_required": True,
           "q_attempts": 1, "q_last_error": None, "q_created_at": "2026-11-04T09:00:00+00:00", "q_total": 7}
    row.update(over)
    return row


def test_queue_without_a_period_covers_all_time():
    sb = FakeSB(analytics_queue=[queue_row()])
    result = run(Plan("queue", None, queue_status="review"), sb)
    assert sb.calls[0][2] == {"p_status": "review", "p_limit": 20, "p_offset": 0}
    assert result.data["total"] == 7 and result.data["items"][0]["confidence"] == 0.6
    assert result.data["items"][0]["customer_phone_masked"] == "0803***4567"
    assert "customer_phone" not in result.data["items"][0]


def test_queue_with_a_period_adds_the_window():
    spec = TimeSpec("week", -1)
    sb = FakeSB(analytics_queue=[])
    result = run(Plan("queue", spec, queue_status="failed"), sb, spec)
    assert sb.calls[0][2]["p_start"] == "2026-10-26T00:00:00+01:00"
    assert result.data == {"status": "failed", "items": [], "total": 0}
    assert result.drilldown["params"] == {"status": "failed", "start_date": "2026-10-26", "end_date": "2026-11-01"}


def test_list_messages_filters_and_names_the_category():
    spec = TimeSpec("week", 0)
    rows = [{"id": "r1", "agent_id": "a1", "category_id": "cat-feedback", "customer_phone_masked": "0803***4567",
             "original_description": "great service", "status": "Logged", "created_at": "2026-11-03T09:00:00+00:00",
             "sentiment": "Positive", "total_count": 31}]
    sb = FakeSB(get_visible_reports=rows)
    result = run(Plan("list_messages", spec, sentiment="Positive", category="Customer Feedback"), sb, spec)
    body = sb.calls[0][2]
    assert body["p_sentiment"] == "Positive" and body["p_category_id"] == "cat-feedback" and body["p_limit"] == 20
    item = result.data["items"][0]
    assert item["category"] == "Customer Feedback" and item["original_description"] == "great service"
    assert result.data["total"] == 31
    assert result.drilldown["params"] == {"sentiment": "Positive", "category_id": "cat-feedback",
                                          "start_date": "2026-11-02", "end_date": "2026-11-08"}


def test_every_database_call_uses_the_supervisors_token():
    spec = TimeSpec("week", 0)
    sb = FakeSB(analytics_overview=counts_row(), analytics_by_category=[], analytics_by_agent=[],
                analytics_timeseries=[], analytics_queue=[], get_visible_reports=[])
    for plan in (Plan("overview", spec), Plan("breakdown_by_category", spec), Plan("breakdown_by_agent", spec),
                 Plan("timeseries", spec, bucket="day"), Plan("queue", spec, queue_status="review"),
                 Plan("list_messages", spec)):
        run(plan, sb, spec)
    assert {c[0] for c in sb.calls} == {TOKEN} and len(sb.calls) == 6


def test_an_unsupported_intent_cannot_be_executed():
    with pytest.raises(AssistantUserError):
        run(Plan("clarify", None), FakeSB())
