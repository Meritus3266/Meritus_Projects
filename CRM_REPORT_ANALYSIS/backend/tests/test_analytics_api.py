from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.routes import analytics
from app.core.deps import get_supabase
from app.factory import create_app
from tests.conftest import auth
from tests.fakes import AGENT_ID, FakeSupabase, db_error

# Thursday 5 November 2026, 14:00 in Lagos
NOW = datetime(2026, 11, 5, 13, 0, tzinfo=timezone.utc)

WEEK_NOW = ("2026-11-02T00:00:00+01:00", "2026-11-09T00:00:00+01:00")
WEEK_BEFORE_SO_FAR = ("2026-10-26T00:00:00+01:00", "2026-10-29T14:00:00+01:00")


class AnalyticsFake(FakeSupabase):
    """Lets a test answer differently depending on the request."""

    async def user_rpc(self, token, function, body):
        self.calls.append(("user_rpc", token, function, body))
        result = self.rpc_result.get(function, [])
        if callable(result):
            result = result(body)
        if isinstance(result, Exception):
            raise result
        return result


def counts(total=0, feedback=0, positive=0, negative=0, neutral=0, pending=0, failed=0, review=0):
    return [
        {
            "total_reports": total,
            "feedback_reports": feedback,
            "positive": positive,
            "negative": negative,
            "neutral": neutral,
            "pending": pending,
            "failed": failed,
            "review_flagged": review,
        }
    ]


@pytest.fixture
def fake():
    return AnalyticsFake()


@pytest.fixture
def client(settings, fake):
    app = create_app(settings)
    app.dependency_overrides[get_supabase] = lambda: fake
    app.dependency_overrides[analytics.get_now] = lambda: NOW
    with TestClient(app) as c:
        yield c


SUP = auth("supervisor-token")


def rpc_calls(fake, function):
    return [c for c in fake.calls if c[0] == "user_rpc" and c[2] == function]


# ---------------------------------------------------------------- access

ENDPOINTS = [
    "/api/v1/analytics/overview",
    "/api/v1/analytics/breakdown",
    "/api/v1/analytics/timeseries?start_date=2026-10-01&end_date=2026-10-07",
    "/api/v1/analytics/queue",
]


@pytest.mark.parametrize("path", ENDPOINTS)
def test_agents_are_refused_without_touching_the_database(client, fake, path):
    r = client.get(path, headers=auth("agent-token"))
    assert r.status_code == 403
    assert not [c for c in fake.calls if c[0] == "user_rpc"]


@pytest.mark.parametrize("path", ENDPOINTS)
def test_missing_or_bad_tokens_are_401(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers=auth("nonsense")).status_code == 401


@pytest.mark.parametrize("path", ENDPOINTS)
def test_disabled_account_is_403(client, path):
    assert client.get(path, headers=auth("disabled-token")).status_code == 403


def test_calls_use_the_supervisors_own_token(client, fake):
    fake.rpc_result["analytics_overview"] = counts()
    client.get("/api/v1/analytics/overview", headers=SUP)
    assert {c[1] for c in rpc_calls(fake, "analytics_overview")} == {"supervisor-token"}


# ---------------------------------------------------------------- overview

def test_overview_asks_for_this_week_and_last_week_at_the_same_point(client, fake):
    fake.rpc_result["analytics_overview"] = counts()
    r = client.get("/api/v1/analytics/overview", headers=SUP)
    assert r.status_code == 200
    windows = [(c[3]["p_start"], c[3]["p_end"]) for c in rpc_calls(fake, "analytics_overview")]
    assert windows == [WEEK_NOW, WEEK_BEFORE_SO_FAR]
    assert all(set(c[3]) == {"p_start", "p_end"} for c in rpc_calls(fake, "analytics_overview"))


def test_overview_describes_the_period(client, fake):
    fake.rpc_result["analytics_overview"] = counts()
    body = client.get("/api/v1/analytics/overview", headers=SUP).json()
    assert body["period"] == {
        "kind": "week",
        "start_date": "2026-11-02",
        "end_date": "2026-11-08",
        "timezone": "Africa/Lagos",
        "in_progress": True,
        "as_of": "2026-11-05T14:00:00+01:00",
    }
    assert body["previous"]["start"] == WEEK_BEFORE_SO_FAR[0]
    assert body["previous"]["end"] == WEEK_BEFORE_SO_FAR[1]


def test_finished_week_is_compared_with_the_whole_previous_week(client, fake):
    fake.rpc_result["analytics_overview"] = counts()
    body = client.get("/api/v1/analytics/overview?period=week&date=2026-10-21", headers=SUP).json()
    assert body["period"]["in_progress"] is False and body["period"]["as_of"] is None
    windows = [(c[3]["p_start"], c[3]["p_end"]) for c in rpc_calls(fake, "analytics_overview")]
    assert windows == [
        ("2026-10-19T00:00:00+01:00", "2026-10-26T00:00:00+01:00"),
        ("2026-10-12T00:00:00+01:00", "2026-10-19T00:00:00+01:00"),
    ]


def test_day_and_month_periods(client, fake):
    fake.rpc_result["analytics_overview"] = counts()
    client.get("/api/v1/analytics/overview?period=day", headers=SUP)
    first = rpc_calls(fake, "analytics_overview")[0][3]
    assert first == {"p_start": "2026-11-05T00:00:00+01:00", "p_end": "2026-11-06T00:00:00+01:00"}
    fake.calls.clear()
    client.get("/api/v1/analytics/overview?period=month", headers=SUP)
    first = rpc_calls(fake, "analytics_overview")[0][3]
    assert first == {"p_start": "2026-11-01T00:00:00+01:00", "p_end": "2026-12-01T00:00:00+01:00"}


def test_changes_are_calculated_by_the_application_not_guessed(client, fake):
    def answer(body):
        if body["p_start"] == WEEK_NOW[0]:
            return counts(total=10, feedback=6, positive=3, negative=1, neutral=0, pending=2, review=1)
        return counts(total=8, feedback=6, positive=0, negative=2, neutral=0, pending=4, review=0)

    fake.rpc_result["analytics_overview"] = answer
    body = client.get("/api/v1/analytics/overview", headers=SUP).json()
    change = body["change"]
    assert change["total_reports"] == {"absolute": 2, "percent": 25.0}
    assert change["pending"] == {"absolute": -2, "percent": -50.0}
    assert change["positive"] == {"absolute": 3, "percent": None}      # earlier figure was 0
    assert change["feedback_reports"] == {"absolute": 0, "percent": 0.0}
    assert body["current"]["classified_feedback"] == 4
    assert body["previous"]["counts"]["classified_feedback"] == 2
    assert change["classified_feedback"] == {"absolute": 2, "percent": 100.0}


def test_percent_is_rounded_to_one_decimal_place(client, fake):
    def answer(body):
        return counts(total=1) if body["p_start"] == WEEK_NOW[0] else counts(total=3)

    fake.rpc_result["analytics_overview"] = answer
    assert client.get("/api/v1/analytics/overview", headers=SUP).json()["change"]["total_reports"]["percent"] == -66.7


@pytest.mark.parametrize(
    "query",
    ["period=year", "period=", "date=2026-13-01", "date=yesterday", "unknown=1", "period=week&extra=1"],
)
def test_bad_overview_queries_are_rejected(client, query):
    assert client.get(f"/api/v1/analytics/overview?{query}", headers=SUP).status_code == 422


def test_database_refusal_becomes_403(client, fake):
    fake.rpc_result["analytics_overview"] = db_error("Supervisor access required", 403, "42501")
    assert client.get("/api/v1/analytics/overview", headers=SUP).status_code == 403


def test_database_outage_becomes_503(client, fake):
    from app.core.supabase import UpstreamUnavailable

    fake.rpc_result["analytics_overview"] = UpstreamUnavailable()
    assert client.get("/api/v1/analytics/overview", headers=SUP).status_code == 503


# ---------------------------------------------------------------- breakdown

def test_breakdown_uses_the_whole_calendar_period_for_both_tables(client, fake):
    fake.rpc_result["analytics_by_category"] = [
        {"category_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "category_name": "Customer Feedback", "report_count": 5},
        {"category_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", "category_name": "Not a Member of APC", "report_count": 0},
    ]
    fake.rpc_result["analytics_by_agent"] = [
        {
            "agent_id": AGENT_ID,
            "agent_name": "Agent A",
            "total_reports": 5,
            "feedback_reports": 4,
            "positive": 1,
            "negative": 1,
            "neutral": 0,
            "pending": 1,
            "failed": 1,
        }
    ]
    body = client.get("/api/v1/analytics/breakdown?period=week", headers=SUP).json()
    assert [c["report_count"] for c in body["by_category"]] == [5, 0]   # zero rows are kept
    assert body["by_agent"][0]["pending"] == 1 and body["by_agent"][0]["failed"] == 1
    for function in ("analytics_by_category", "analytics_by_agent"):
        assert rpc_calls(fake, function)[0][3] == {"p_start": WEEK_NOW[0], "p_end": WEEK_NOW[1]}


# ---------------------------------------------------------------- time series

def point(day, total=0):
    return {
        "bucket_start": day,
        "total_reports": total,
        "feedback_reports": 0,
        "positive": 0,
        "negative": 0,
        "neutral": 0,
        "pending": 0,
        "failed": 0,
    }


def test_timeseries_passes_whole_days_bucket_and_timezone(client, fake):
    fake.rpc_result["analytics_timeseries"] = [point("2026-10-01", 3), point("2026-10-08", 0)]
    r = client.get(
        "/api/v1/analytics/timeseries?start_date=2026-10-01&end_date=2026-10-19&bucket=week", headers=SUP
    )
    assert r.status_code == 200
    assert rpc_calls(fake, "analytics_timeseries")[0][3] == {
        "p_start": "2026-10-01T00:00:00+01:00",
        "p_end": "2026-10-20T00:00:00+01:00",
        "p_bucket": "week",
        "p_tz": "Africa/Lagos",
    }
    body = r.json()
    assert body["bucket"] == "week" and body["timezone"] == "Africa/Lagos"
    assert [p["total_reports"] for p in body["points"]] == [3, 0]   # empty buckets are kept


def test_timeseries_defaults_to_daily(client, fake):
    fake.rpc_result["analytics_timeseries"] = []
    client.get("/api/v1/analytics/timeseries?start_date=2026-10-01&end_date=2026-10-07", headers=SUP)
    assert rpc_calls(fake, "analytics_timeseries")[0][3]["p_bucket"] == "day"


@pytest.mark.parametrize(
    "query",
    [
        "end_date=2026-10-07",                                  # start missing
        "start_date=2026-10-01",                                # end missing
        "start_date=2026-10-08&end_date=2026-10-07",            # reversed
        "start_date=2025-01-01&end_date=2026-10-07",            # longer than 400 days
        "start_date=2026-10-01&end_date=2026-10-07&bucket=year",
        "start_date=2026-10-01&end_date=2026-10-07&tz=UTC",     # timezone is fixed by the organisation
    ],
)
def test_bad_timeseries_queries_are_rejected(client, fake, query):
    assert client.get(f"/api/v1/analytics/timeseries?{query}", headers=SUP).status_code == 422
    assert not rpc_calls(fake, "analytics_timeseries")


# ---------------------------------------------------------------- queue

QUEUE_ROW = {
    "q_analysis_id": "cccccccc-cccc-cccc-cccc-cccccccccccc",
    "q_report_id": "dddddddd-dddd-dddd-dddd-dddddddddddd",
    "q_agent_id": AGENT_ID,
    "q_agent_name": "Agent A",
    "q_category_name": "Customer Feedback",
    "q_phone_masked": "0803***4567",
    "q_description": "Polite but nothing was solved",
    "q_status": "completed",
    "q_sentiment": "Negative",
    "q_confidence": 0.6,
    "q_review_required": True,
    "q_attempts": 1,
    "q_last_error": None,
    "q_created_at": "2026-11-04T09:00:00+00:00",
    "q_total": 7,
}


def test_queue_defaults_to_the_review_list(client, fake):
    fake.rpc_result["analytics_queue"] = [QUEUE_ROW]
    r = client.get("/api/v1/analytics/queue", headers=SUP)
    assert r.status_code == 200
    assert rpc_calls(fake, "analytics_queue")[0][3] == {"p_status": "review", "p_limit": 50, "p_offset": 0}
    body = r.json()
    assert body["total"] == 7 and body["limit"] == 50 and body["offset"] == 0
    item = body["items"][0]
    assert item["customer_phone_masked"] == "0803***4567"
    assert item["analysis_status"] == "completed" and item["sentiment"] == "Negative"
    assert item["confidence"] == 0.6 and item["review_required"] is True
    assert item["submitted_at"].startswith("2026-11-04T09:00:00")
    assert "customer_phone" not in item


def test_queue_filters_become_database_parameters(client, fake):
    fake.rpc_result["analytics_queue"] = []
    client.get(
        "/api/v1/analytics/queue?status=failed&start_date=2026-10-01&end_date=2026-10-19&limit=10&offset=20",
        headers=SUP,
    )
    assert rpc_calls(fake, "analytics_queue")[0][3] == {
        "p_status": "failed",
        "p_limit": 10,
        "p_offset": 20,
        "p_start": "2026-10-01T00:00:00+01:00",
        "p_end": "2026-10-20T00:00:00+01:00",
    }


def test_a_report_still_waiting_has_no_analysis_yet(client, fake):
    waiting = {**QUEUE_ROW, "q_analysis_id": None, "q_status": "pending", "q_sentiment": None,
               "q_confidence": None, "q_review_required": False, "q_attempts": 0}
    fake.rpc_result["analytics_queue"] = [waiting]
    item = client.get("/api/v1/analytics/queue?status=pending", headers=SUP).json()["items"][0]
    assert item["analysis_id"] is None and item["sentiment"] is None and item["confidence"] is None


def test_an_empty_queue_has_zero_total(client, fake):
    fake.rpc_result["analytics_queue"] = []
    assert client.get("/api/v1/analytics/queue", headers=SUP).json() == {
        "items": [], "total": 0, "limit": 50, "offset": 0,
    }


@pytest.mark.parametrize(
    "query", ["status=everything", "limit=0", "limit=201", "offset=-1",
              "start_date=2026-10-08&end_date=2026-10-01", "unknown=1"],
)
def test_bad_queue_queries_are_rejected(client, query):
    assert client.get(f"/api/v1/analytics/queue?{query}", headers=SUP).status_code == 422
