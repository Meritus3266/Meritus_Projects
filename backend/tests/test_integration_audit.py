"""Reading the audit log against the real DEV Supabase project.

Needs the same .env as test_integration.py and migrations 001 to 016.
Reports created here start with "api test" and are deleted afterwards. Their audit entries stay,
because the audit log is append only by design.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

# Fixtures and helpers are shared with test_integration.py.
from tests.test_integration import (  # noqa: F401
    PHONE_DIGITS,
    api,
    bearer,
    categories,
    create_feedback,
    pytestmark,
    tokens,
)
from app.services.audit import ACTIONS

URL = "/api/v1/audit-logs"
DESCRIPTION = "api test audit trail confidential wording"


def test_only_supervisors_can_read_the_audit_log(api, tokens):
    for path in (URL, URL + "/actions"):
        assert api.get(path).status_code == 401
        for who in ("agent_a", "agent_b", "disabled"):
            assert api.get(path, headers=bearer(tokens[who])).status_code == 403, (path, who)
        assert api.get(path, headers=bearer(tokens["supervisor"])).status_code == 200, path


def test_a_new_report_appears_in_the_log_without_private_details(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, DESCRIPTION)
    agent_id = api.get("/api/v1/me", headers=bearer(tokens["agent_a"])).json()["id"]

    r = api.get(URL, params={"entity_id": report_id}, headers=bearer(tokens["supervisor"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and len(body["items"]) == 1
    entry = body["items"][0]
    assert entry["action"] == "report.created" and entry["action_label"] == "Report created"
    assert entry["actor_id"] == agent_id and entry["actor_name"]
    assert entry["entity_type"] == "report" and entry["entity_id"] == report_id
    assert entry["entity_name"] is None
    assert entry["metadata"] == {"category_id": categories["Customer Feedback"]}

    # The log says that a report was made, never what it said or who the customer was.
    assert PHONE_DIGITS not in r.text and "confidential wording" not in r.text


def test_filters_dates_and_paging(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, DESCRIPTION)
    agent_id = api.get("/api/v1/me", headers=bearer(tokens["agent_a"])).json()["id"]
    sup = bearer(tokens["supervisor"])
    today = datetime.now(ZoneInfo("Africa/Lagos")).date().isoformat()

    # Today, for this report: found. Long ago: nothing.
    found = api.get(URL, params={"entity_id": report_id, "start_date": today, "end_date": today}, headers=sup)
    assert found.json()["total"] == 1
    old = api.get(URL, params={"start_date": "2001-01-01", "end_date": "2001-01-02"}, headers=sup)
    assert old.status_code == 200 and old.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}

    # Filter by action and person, newest first, one entry per page.
    page = api.get(URL, params={"action": "report.created", "actor_id": agent_id, "limit": 1}, headers=sup).json()
    assert len(page["items"]) == 1 and page["total"] >= 2
    assert page["items"][0]["entity_id"] == report_id          # the newest report is first
    second = api.get(
        URL, params={"action": "report.created", "actor_id": agent_id, "limit": 1, "offset": 1}, headers=sup
    ).json()
    assert second["items"][0]["id"] != page["items"][0]["id"]
    beyond = api.get(
        URL, params={"action": "report.created", "actor_id": agent_id, "offset": page["total"]}, headers=sup
    ).json()
    assert beyond["items"] == []

    # Newest first overall.
    stamps = [item["created_at"] for item in api.get(URL, params={"limit": 20}, headers=sup).json()["items"]]
    assert stamps == sorted(stamps, reverse=True)


def test_every_recorded_action_has_a_label(api, tokens):
    """Catches a new kind of audit entry that was added to the database but not to the label list."""
    sup = bearer(tokens["supervisor"])
    recorded = {item["action"] for item in api.get(URL, params={"limit": 200}, headers=sup).json()["items"]}
    assert recorded <= set(ACTIONS), f"actions without a label: {recorded - set(ACTIONS)}"
    listed = api.get(URL + "/actions", headers=sup).json()
    assert {item["action"] for item in listed} == set(ACTIONS)
