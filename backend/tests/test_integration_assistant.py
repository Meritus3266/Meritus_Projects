"""The assistant against the real DEV Supabase project, with a scripted stand in for Gemini.

The point is to prove that every figure the assistant reports equals the figure the
analytics endpoints report from the same database. Needs the same .env as
test_integration.py and migrations 001 to 011. Reports created here start with "api test".
"""

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

# Fixtures and helpers are shared with test_integration.py.
from tests.test_integration import (  # noqa: F401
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
URL = "/api/v1/analytics/assistant"


def plan(**over):
    base = {
        "intent": "overview",
        "time": {"kind": "day", "offset": 0, "days": 0, "start_date": "", "end_date": ""},
        "focus": "none", "compare": False, "sentiment": "none", "queue_status": "none",
        "category": "none", "agent_name": "", "bucket": "none", "reason": "none",
    }
    if "time" in over:
        base["time"] = {**base["time"], **over.pop("time")}
    base.update(over)
    return json.dumps(base)


PLANS = {
    "negative today": plan(focus="negative"),
    "everything today": plan(focus="none"),
    "compare today": plan(focus="feedback", compare=True),
    "negative messages today": plan(intent="list_messages", sentiment="Negative"),
    "agents today": plan(intent="breakdown_by_agent"),
    "categories today": plan(intent="breakdown_by_category"),
    "daily last week": plan(intent="timeseries", time={"kind": "last_days", "days": 7}, bucket="day"),
    "review queue": plan(intent="queue", queue_status="review", time={"kind": "none"}),
    "failed queue": plan(intent="queue", queue_status="failed", time={"kind": "none"}),
    "pending queue": plan(intent="queue", queue_status="pending", time={"kind": "none"}),
    "no period": plan(intent="clarify", reason="missing_period", time={"kind": "none"}),
}


class Keyword:
    async def interpret(self, question, history, category_names, today):
        return PLANS[question]


@pytest.fixture(scope="module")
def assistant(api):
    api.app.state.assistant = Keyword()
    return api


def ask(assistant, tokens, question, who="supervisor"):
    return assistant.post(URL, json={"question": question}, headers=bearer(tokens[who]))


def lagos_today():
    return datetime.now(LAGOS).date()


def test_only_supervisors_can_use_the_assistant(assistant, tokens):
    for who in ("agent_a", "agent_b", "disabled"):
        assert ask(assistant, tokens, "negative today", who).status_code == 403
    assert assistant.post(URL, json={"question": "negative today"}).status_code == 401


def test_a_question_without_a_period_is_answered_with_a_question(assistant, tokens):
    body = ask(assistant, tokens, "no period").json()
    assert body["status"] == "needs_clarification" and "Which period" in body["answer"] and body["data"] is None


def test_the_assistant_reports_exactly_the_figures_the_analytics_endpoints_report(assistant, tokens, categories):
    sup = bearer(tokens["supervisor"])
    day = lagos_today()
    first = create_feedback(assistant, tokens, categories, "api test assistant terrible service")
    uncertain = create_feedback(assistant, tokens, categories, "api test assistant unsure what to say")
    blocked = create_feedback(assistant, tokens, categories, "api test assistant blocked text")
    waiting = create_feedback(assistant, tokens, categories, "api test assistant still waiting")
    for report_id in (first, uncertain, blocked):
        run_worker_for(report_id)
    if lagos_today() != day:
        pytest.skip("the Lagos day changed while the test was running")

    # Overview: same counts, and the sentence quotes the same negative figure.
    overview = assistant.get("/api/v1/analytics/overview?period=day", headers=sup).json()["current"]
    answered = ask(assistant, tokens, "negative today").json()
    assert answered["status"] == "answered"
    assert answered["data"]["counts"] == overview
    assert answered["answer"].split(": ", 1)[1].startswith(f"{overview['negative']} negative feedback report")
    assert answered["interpretation"]["start_date"] == day.isoformat() == answered["interpretation"]["end_date"]

    # The honest buckets: what is waiting or failed is not counted as any sentiment.
    counts = answered["data"]["counts"]
    assert counts["feedback_reports"] == counts["positive"] + counts["negative"] + counts["neutral"] + counts["pending"] + counts["failed"]
    assert counts["pending"] >= 1 and counts["failed"] >= 1

    # Comparison matches the overview endpoint's own comparison.
    compared = ask(assistant, tokens, "compare today").json()
    official = assistant.get("/api/v1/analytics/overview?period=day", headers=sup).json()
    assert compared["data"]["change"] == official["change"]
    assert compared["data"]["previous_counts"] == official["previous"]["counts"]
    assert "Compared with the same point in the previous day" in compared["answer"]

    # Messages: same total as the reports list, and the drilldown finds the same reports.
    listed = ask(assistant, tokens, "negative messages today").json()
    assert first in [i["id"] for i in listed["data"]["items"]]
    assert "api test assistant terrible service" in [i["original_description"] for i in listed["data"]["items"]]
    drill = assistant.get("/api/v1/reports", params={**listed["drilldown"]["params"], "limit": 1}, headers=sup).json()
    assert drill["total"] == listed["data"]["total"] == overview["negative"]

    # Agents and categories: same figures as the breakdown endpoint.
    breakdown = assistant.get("/api/v1/analytics/breakdown?period=day", headers=sup).json()
    agents = ask(assistant, tokens, "agents today").json()
    assert sorted((a["agent_id"], a["total_reports"]) for a in agents["data"]["agents"]) == sorted(
        (a["agent_id"], a["total_reports"]) for a in breakdown["by_agent"])
    assert agents["data"]["total_reports"] == overview["total_reports"]
    cats = ask(assistant, tokens, "categories today").json()
    assert {c["name"]: c["report_count"] for c in cats["data"]["categories"]} == {
        c["category_name"]: c["report_count"] for c in breakdown["by_category"]}

    # Time series: same points as the timeseries endpoint for the same days.
    start = day - timedelta(days=6)
    series = ask(assistant, tokens, "daily last week").json()
    official_series = assistant.get(
        f"/api/v1/analytics/timeseries?start_date={start}&end_date={day}&bucket=day", headers=sup).json()
    assert series["data"]["points"] == official_series["points"]

    # Queues: the reports that need attention are there, with masked phone numbers.
    for name, report_id, status in (("review queue", uncertain, "completed"), ("failed queue", blocked, "failed"),
                                    ("pending queue", waiting, "pending")):
        body = ask(assistant, tokens, name).json()
        entry = next(i for i in body["data"]["items"] if i["report_id"] == report_id) if body["data"]["total"] <= 20 else None
        if entry:
            assert entry["analysis_status"] == status
    review = ask(assistant, tokens, "review queue").json()
    failed = ask(assistant, tokens, "failed queue").json()
    pending = ask(assistant, tokens, "pending queue").json()
    assert review["data"]["total"] >= 1 and failed["data"]["total"] >= 1 and pending["data"]["total"] >= 1

    # No answer or data ever contains a raw phone number.
    for body in (answered, compared, listed, agents, cats, series, review, failed, pending):
        assert PHONE_DIGITS not in json.dumps(body)
