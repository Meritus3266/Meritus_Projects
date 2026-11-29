from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services import assistant_text as t
from app.services.assistant_exec import Result, resolve_time
from app.services.assistant_plan import TimeSpec

LAGOS = ZoneInfo("Africa/Lagos")
NOW = datetime(2026, 11, 5, 13, 0, tzinfo=timezone.utc)
WEEK = resolve_time(TimeSpec("week", 0), LAGOS, NOW)
TODAY = resolve_time(TimeSpec("day", 0), LAGOS, NOW)


def counts(total=0, feedback=0, positive=0, negative=0, neutral=0, pending=0, failed=0, review=0):
    return {"total_reports": total, "feedback_reports": feedback, "positive": positive, "negative": negative,
            "neutral": neutral, "pending": pending, "failed": failed, "review_flagged": review,
            "classified_feedback": positive + negative + neutral}


def changes(current, previous):
    return {k: {"absolute": current[k] - previous[k],
                "percent": None if previous[k] == 0 else round((current[k] - previous[k]) / previous[k] * 100, 1)}
            for k in current}


def overview_result(current, previous=None):
    data = {"counts": current}
    if previous:
        data.update(previous_counts=previous, change=changes(current, previous))
    return Result(data=data)


# ---------------------------------------------------------------- overview

def test_negative_focus_gives_the_number_the_context_and_the_review_flags():
    result = overview_result(counts(12, 10, 3, 5, 0, 2, 0, 1))
    assert t.overview(WEEK, "negative", False, result) == (
        "This week (Mon 2 Nov to Sun 8 Nov 2026): 5 negative feedback reports. "
        "Of the 10 customer feedback reports, 3 are positive, 5 negative and 0 neutral; "
        "2 are still waiting for analysis and 0 failed. "
        "1 classified report is flagged for supervisor review."
    )


def test_singular_forms():
    result = overview_result(counts(3, 1, 0, 1, 0, 0, 0, 0))
    text = t.overview(WEEK, "negative", False, result)
    assert text.startswith("This week (Mon 2 Nov to Sun 8 Nov 2026): 1 negative feedback report.")
    assert "Of the 1 customer feedback report, " in text


def test_no_focus_summarises_the_period():
    result = overview_result(counts(12, 10, 3, 5, 0, 2, 0, 0))
    text = t.overview(WEEK, None, False, result)
    assert text.startswith("This week (Mon 2 Nov to Sun 8 Nov 2026): 12 reports in total, of which 10 are customer feedback.")
    assert "3 are positive, 5 negative and 0 neutral" in text


def test_a_period_with_no_feedback_has_no_breakdown_sentence():
    result = overview_result(counts(4, 0))
    assert t.overview(WEEK, "negative", False, result) == "This week (Mon 2 Nov to Sun 8 Nov 2026): 0 negative feedback reports."


def test_pending_and_failed_are_described_in_their_own_words():
    result = overview_result(counts(5, 5, 1, 0, 0, 3, 1, 0))
    assert t.overview(WEEK, "pending", False, result).startswith(
        "This week (Mon 2 Nov to Sun 8 Nov 2026): 3 feedback reports still waiting for analysis.")
    assert t.overview(WEEK, "failed", False, result).startswith(
        "This week (Mon 2 Nov to Sun 8 Nov 2026): 1 feedback report whose analysis failed.")


def test_pending_feedback_is_never_described_as_neutral():
    text = t.overview(WEEK, "neutral", False, overview_result(counts(5, 5, 1, 0, 0, 4, 0, 0)))
    assert "0 neutral" in text and "4 are still waiting for analysis" in text


def test_comparison_going_up_down_and_staying_the_same():
    prev = counts(8, 6, 3, 2, 0, 1, 0, 0)
    up = t.overview(WEEK, "negative", True, overview_result(counts(12, 10, 3, 5), prev))
    assert up.endswith("Compared with the same point in the previous week (Mon 26 Oct to Thu 29 Oct 2026), "
                       "negative feedback reports went up from 2 to 5 (a change of 150.0 percent).")
    down = t.overview(WEEK, "total", True, overview_result(counts(4, 2), prev))
    assert down.endswith("reports went down from 8 to 4 (a change of 50.0 percent).")
    same = t.overview(WEEK, "positive", True, overview_result(counts(12, 10, 3, 5), prev))
    assert same.endswith("positive feedback reports did not change (3 then and 3 now).")


def test_a_comparison_with_an_earlier_figure_of_zero_gives_no_percentage():
    text = t.overview(WEEK, "negative", True, overview_result(counts(5, 5, 0, 5), counts(0)))
    assert "went up from 0 to 5 (no percentage is available because the earlier figure was 0)." in text


def test_comparing_feedback_covers_each_sentiment():
    text = t.overview(WEEK, "feedback", True, overview_result(counts(12, 10, 4, 5, 1), counts(8, 6, 3, 2, 1)))
    assert "Compared with the same point in the previous week (Mon 26 Oct to Thu 29 Oct 2026), " \
           "customer feedback reports went up from 6 to 10 (a change of 66.7 percent)." in text
    assert "Positive feedback reports went up from 3 to 4" in text
    assert "Negative feedback reports went up from 2 to 5" in text
    assert "Neutral feedback reports did not change (1 then and 1 now)." in text


# ---------------------------------------------------------------- breakdowns

def test_category_answers():
    selected = {"category_id": "c", "name": "Wrong Number / Incorrect Contact Details", "report_count": 3}
    result = Result(data={"selected": selected, "categories": [selected], "total_reports": 3})
    assert t.by_category(TODAY, result) == "Today (Thu 5 Nov 2026): 3 Wrong Number / Incorrect Contact Details reports."
    one = {**selected, "report_count": 1}
    assert t.by_category(TODAY, Result(data={"selected": one, "categories": [one], "total_reports": 1})).endswith("1 Wrong Number / Incorrect Contact Details report.")
    cats = [{"name": "Customer Feedback", "report_count": 5}, {"name": "Not a Member of APC", "report_count": 0}]
    listing = t.by_category(TODAY, Result(data={"selected": None, "categories": cats, "total_reports": 5}))
    assert listing == "Reports by category for today (Thu 5 Nov 2026): Customer Feedback 5; Not a Member of APC 0. Total: 5."


def agent(name, total, feedback=0, positive=0, negative=0, neutral=0, pending=0, failed=0):
    return {"agent_name": name, "total_reports": total, "feedback_reports": feedback, "positive": positive,
            "negative": negative, "neutral": neutral, "pending": pending, "failed": failed}


def test_agent_ranking_names_the_top_five_and_totals():
    agents = [agent(f"Agent {i}", 10 - i) for i in range(7)] + [agent("Idle", 0)]
    result = Result(data={"agents": agents, "agent_count": 8, "total_reports": sum(a["total_reports"] for a in agents), "selected": None})
    text = t.by_agent(TODAY, result)
    assert text.startswith("Agents ranked by reports submitted today (Thu 5 Nov 2026): 1. Agent 0, 10 reports; 2. Agent 1, 9 reports;")
    assert "5. Agent 4, 6 reports." in text and "Agent 5" not in text and "Idle" not in text
    assert text.endswith("In total 49 reports from 8 agents.")


def test_nobody_submitted_anything():
    result = Result(data={"agents": [agent("A", 0)], "agent_count": 1, "total_reports": 0, "selected": None})
    assert t.by_agent(TODAY, result) == "No agent submitted any report today (Thu 5 Nov 2026)."


def test_one_agent():
    chosen = agent("Ada Obi", 4, 3, 1, 1, 0, 1, 0)
    result = Result(data={"agents": [chosen], "agent_count": 1, "total_reports": 4, "selected": chosen})
    assert t.by_agent(WEEK, result) == (
        "This week (Mon 2 Nov to Sun 8 Nov 2026): Ada Obi submitted 4 reports, of which 3 are customer feedback "
        "(1 positive, 1 negative, 0 neutral, 1 waiting for analysis, 0 failed)."
    )


def test_agent_not_found_and_ambiguous():
    missing = Result(outcome="agent_not_found", data={"known_agents": ["Ada Obi", "Chidi Nwosu"]})
    assert t.by_agent(WEEK, missing) == "I could not find an agent with that name. Agents I know: Ada Obi, Chidi Nwosu."
    both = Result(outcome="agent_ambiguous", data={"matches": ["Ada Obi", "Ada Eze"]})
    assert t.by_agent(WEEK, both) == "More than one agent matches that name: Ada Obi, Ada Eze. Which one do you mean?"


# ---------------------------------------------------------------- time series

def point(day, total, positive=0, negative=0):
    return {"bucket_start": day, "total_reports": total, "feedback_reports": positive + negative, "positive": positive,
            "negative": negative, "neutral": 0, "pending": 0, "failed": 0}


def test_timeseries_names_the_highest_and_lowest_buckets():
    last14 = resolve_time(TimeSpec("last_days", days=14), LAGOS, NOW)
    points = [point("2026-10-23", 2), point("2026-10-24", 7), point("2026-10-25", 0)]
    text = t.timeseries(last14, None, Result(data={"bucket": "day", "points": points}))
    assert text == ("The last 14 days (Fri 23 Oct to Thu 5 Nov 2026): 9 reports over 3 days. "
                    "Highest: Sat 24 Oct 2026 with 7. Lowest: Sun 25 Oct 2026 with 0.")


def test_timeseries_for_a_sentiment_and_with_weekly_and_monthly_buckets():
    points = [point("2026-10-19", 5, negative=1), point("2026-10-26", 8, negative=4)]
    text = t.timeseries(WEEK, "negative", Result(data={"bucket": "week", "points": points}))
    assert "5 negative feedback reports over 2 weeks." in text
    assert "Highest: the week starting Mon 26 Oct 2026 with 4." in text
    monthly = t.timeseries(WEEK, None, Result(data={"bucket": "month", "points": [point("2026-10-01", 3)]}))
    assert "Highest: October 2026 with 3." in monthly and "over 1 month." in monthly


def test_an_empty_timeseries():
    text = t.timeseries(WEEK, None, Result(data={"bucket": "day", "points": [point("2026-11-02", 0)]}))
    assert text == "This week (Mon 2 Nov to Sun 8 Nov 2026): no reports were recorded."


# ---------------------------------------------------------------- queue and messages

def test_queue_answers():
    def q(status, total, shown):
        return Result(data={"status": status, "total": total, "items": [{}] * shown})

    assert t.queue(WEEK, q("review", 7, 7)) == "7 classified feedback reports are flagged for supervisor review this week (Mon 2 Nov to Sun 8 Nov 2026)."
    assert t.queue(None, q("review", 1, 1)) == "1 classified feedback report is flagged for supervisor review across all time."
    assert t.queue(None, q("failed", 45, 20)) == (
        "45 feedback reports are marked as failed because their analysis could not be completed across all time. Showing the newest 20.")
    assert t.queue(WEEK, q("pending", 2, 2)).startswith("2 feedback reports are still waiting for analysis this week")
    assert t.queue(WEEK, q("review", 0, 0)) == "No classified feedback reports are flagged for supervisor review this week (Mon 2 Nov to Sun 8 Nov 2026)."
    assert t.queue(None, q("failed", 0, 0)) == "No feedback reports have a failed analysis across all time."
    assert t.queue(None, q("pending", 0, 0)) == "No feedback reports are waiting for analysis across all time."


def test_message_listing_answers():
    def r(total, shown):
        return Result(data={"total": total, "items": [{}] * shown})

    assert t.list_messages(WEEK, "Negative", None, r(5, 5)) == "This week (Mon 2 Nov to Sun 8 Nov 2026): found 5 negative reports."
    assert t.list_messages(WEEK, "Negative", None, r(1, 1)).endswith("found 1 negative report.")
    assert t.list_messages(WEEK, None, "Customer Feedback", r(31, 20)) == (
        "This week (Mon 2 Nov to Sun 8 Nov 2026): found 31 reports in the Customer Feedback category. Showing the newest 20.")
    assert t.list_messages(WEEK, "Positive", None, r(0, 0)) == "This week (Mon 2 Nov to Sun 8 Nov 2026): no positive reports were found."


# ---------------------------------------------------------------- fixed messages

def test_clarifications_and_limits_are_fixed_texts():
    assert "Which period do you mean?" in t.clarification("missing_period")
    assert "What would you like me to count?" in t.clarification("missing_metric")
    assert t.clarification("anything else").startswith("I did not understand that question.")
    assert "cannot predict" in t.unsupported("forecast")
    assert "cannot look up individual customers" in t.unsupported("customer_lookup")
    assert "cannot change, delete or create" in t.unsupported("modify_data")
    assert "only answer questions about the recorded reports" in t.unsupported("off_topic")
    assert t.unsupported("surprise").startswith("I cannot answer that.")


def test_no_answer_leaks_python_placeholders():
    samples = [
        t.overview(WEEK, None, False, overview_result(counts(1, 1, 1))),
        t.queue(None, Result(data={"status": "review", "total": 0, "items": []})),
        t.list_messages(WEEK, None, None, Result(data={"total": 0, "items": []})),
    ]
    for text in samples:
        assert "None" not in text and "{" not in text and "nan" not in text.lower()
