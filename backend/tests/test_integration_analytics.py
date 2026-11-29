"""Analytics tests against the real DEV Supabase project, using the real database functions.

Needs the same .env as test_integration.py and migrations 001 to 009.
Reports created here start with "api test" and are deleted afterwards.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

# Fixtures and helpers are shared with test_integration.py.
from tests.test_integration import (  # noqa: F401
    MASKED,
    PHONE_DIGITS,
    api,
    bearer,
    categories,
    create_feedback,
    pytestmark,
    run_worker_for,
    tokens,
)

LAGOS = ZoneInfo("Africa/Lagos")
SUPERVISOR_PATHS = [
    "/api/v1/analytics/overview",
    "/api/v1/analytics/breakdown",
    "/api/v1/analytics/timeseries?start_date=2026-01-01&end_date=2026-01-31",
    "/api/v1/analytics/queue",
]


def overview(api, tokens, period="day"):
    r = api.get(f"/api/v1/analytics/overview?period={period}", headers=bearer(tokens["supervisor"]))
    assert r.status_code == 200, r.text
    return r.json()


def lagos_today():
    return datetime.now(LAGOS).date()


def test_only_supervisors_can_read_analytics(api, tokens):
    for path in SUPERVISOR_PATHS:
        assert api.get(path).status_code == 401, path
        for who in ("agent_a", "agent_b", "disabled"):
            assert api.get(path, headers=bearer(tokens[who])).status_code == 403, (who, path)
        assert api.get(path, headers=bearer(tokens["supervisor"])).status_code == 200, path


@pytest.mark.parametrize("period", ["day", "week", "month"])
def test_feedback_always_equals_the_sum_of_its_parts(api, tokens, period):
    body = overview(api, tokens, period)
    for counts in (body["current"], body["previous"]["counts"]):
        parts = (counts["positive"] + counts["negative"] + counts["neutral"]
                 + counts["pending"] + counts["failed"])
        assert counts["feedback_reports"] == parts
        assert counts["classified_feedback"] == counts["positive"] + counts["negative"] + counts["neutral"]
        assert counts["feedback_reports"] <= counts["total_reports"]
        assert counts["review_flagged"] <= counts["classified_feedback"]


def test_week_starts_on_monday_in_lagos(api, tokens):
    period = overview(api, tokens, "week")["period"]
    assert datetime.fromisoformat(period["start_date"]).weekday() == 0
    assert datetime.fromisoformat(period["end_date"]).weekday() == 6
    assert period["timezone"] == "Africa/Lagos"


def test_timeseries_agrees_with_the_report_list(api, tokens):
    end = lagos_today()
    start = end - timedelta(days=364)
    sup = bearer(tokens["supervisor"])

    series = api.get(
        f"/api/v1/analytics/timeseries?start_date={start}&end_date={end}&bucket=month", headers=sup
    ).json()["points"]
    listed = api.get(f"/api/v1/reports?start_date={start}&end_date={end}&limit=1", headers=sup).json()
    assert sum(p["total_reports"] for p in series) == listed["total"]

    for label in ("Positive", "Negative", "Neutral"):
        by_label = api.get(
            f"/api/v1/reports?start_date={start}&end_date={end}&sentiment={label}&limit=1", headers=sup
        ).json()["total"]
        assert sum(p[label.lower()] for p in series) == by_label, label


def test_breakdown_adds_up_to_the_overview(api, tokens):
    sup = bearer(tokens["supervisor"])
    total = overview(api, tokens, "month")["current"]["total_reports"]
    body = api.get("/api/v1/analytics/breakdown?period=month", headers=sup).json()
    assert sum(c["report_count"] for c in body["by_category"]) == total
    assert sum(a["total_reports"] for a in body["by_agent"]) == total
    assert len(body["by_category"]) >= 3   # empty categories still appear


def test_the_numbers_move_correctly_as_reports_are_created_and_analysed(api, tokens, categories):
    sup = bearer(tokens["supervisor"])
    day_before = lagos_today()
    start = overview(api, tokens)

    # 1. A new feedback report is counted as pending, never as a sentiment.
    first = create_feedback(api, tokens, categories, "api test analytics terrible service")
    pending_report = create_feedback(api, tokens, categories, "api test analytics still waiting")
    after_create = overview(api, tokens)
    if lagos_today() != day_before:
        pytest.skip("the Lagos day changed while the test was running")
    a, b = start["current"], after_create["current"]
    assert b["total_reports"] == a["total_reports"] + 2
    assert b["feedback_reports"] == a["feedback_reports"] + 2
    assert b["pending"] == a["pending"] + 2
    assert b["classified_feedback"] == a["classified_feedback"]
    assert after_create["change"]["total_reports"]["absolute"] == (
        b["total_reports"] - after_create["previous"]["counts"]["total_reports"]
    )

    # 2. Once the worker has run, one report moves from pending to Negative.
    run_worker_for(first)
    c = overview(api, tokens)["current"]
    assert c["pending"] == a["pending"] + 1
    assert c["negative"] == a["negative"] + 1
    assert c["classified_feedback"] == a["classified_feedback"] + 1

    # 3. An uncertain result is counted and appears in the review queue.
    uncertain = create_feedback(api, tokens, categories, "api test analytics unsure what to say")
    run_worker_for(uncertain)
    d = overview(api, tokens)["current"]
    assert d["neutral"] == a["neutral"] + 1
    assert d["review_flagged"] == a["review_flagged"] + 1
    review = api.get("/api/v1/analytics/queue?status=review&limit=200", headers=sup)
    assert review.status_code == 200
    item = next(i for i in review.json()["items"] if i["report_id"] == uncertain)
    assert item["analysis_status"] == "completed" and item["review_required"] is True
    assert item["customer_phone_masked"] == MASKED
    assert PHONE_DIGITS not in review.text

    # 4. A blocked analysis is failed, not neutral, and shows in the failed queue.
    blocked = create_feedback(api, tokens, categories, "api test analytics blocked text")
    run_worker_for(blocked)
    e = overview(api, tokens)["current"]
    assert e["failed"] == a["failed"] + 1
    assert e["neutral"] == d["neutral"]
    failed = api.get("/api/v1/analytics/queue?status=failed&limit=200", headers=sup).json()
    bad = next(i for i in failed["items"] if i["report_id"] == blocked)
    assert bad["analysis_status"] == "failed" and bad["sentiment"] is None
    assert bad["last_error"].startswith("Blocked by the AI provider")

    # 5. A report nobody has analysed yet waits in the pending queue.
    waiting = api.get("/api/v1/analytics/queue?status=pending&limit=200", headers=sup).json()
    assert pending_report in [i["report_id"] for i in waiting["items"]]
    assert waiting["total"] >= 1

    # 6. Paging reports the full total while returning one row.
    page = api.get("/api/v1/analytics/queue?status=pending&limit=1", headers=sup).json()
    assert len(page["items"]) == 1 and page["total"] == waiting["total"]

    # 7. Drilling into a sentiment count finds the same original messages.
    negatives = api.get(
        f"/api/v1/reports?sentiment=Negative&start_date={day_before}&end_date={day_before}&limit=200",
        headers=sup,
    ).json()
    assert first in [i["id"] for i in negatives["items"]]
    assert negatives["total"] == e["negative"]
