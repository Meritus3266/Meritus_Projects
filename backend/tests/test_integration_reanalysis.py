"""Reanalysis against the real DEV Supabase project, using the real database function and the
real sentiment worker with a scripted stand in for Gemini.

Needs the same .env as test_integration.py and migrations 001 to 014.
Reports created here start with "api test" and are deleted afterwards.
"""

import uuid

import httpx

# Fixtures and helpers are shared with test_integration.py.
from tests.test_integration import (  # noqa: F401
    PHONE_DIGITS,
    _service_headers,
    _url,
    analysis_rows,
    api,
    bearer,
    categories,
    create_feedback,
    new_key,
    pytestmark,
    run_worker_for,
    tokens,
)


def reanalyze(api, tokens, report_id, who="supervisor"):
    return api.post(f"/api/v1/analytics/reports/{report_id}/reanalyze", headers=bearer(tokens[who]))


def audit_entries(report_id):
    r = httpx.get(
        _url("/rest/v1/audit_logs"),
        params={
            "entity_id": f"eq.{report_id}",
            "action": "eq.analysis.reanalysis_requested",
            "select": "actor_id,metadata",
        },
        headers=_service_headers(),
        timeout=30,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_only_supervisors_can_ask_for_a_reanalysis(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, "api test reanalysis who may ask")
    run_worker_for(report_id)
    url = f"/api/v1/analytics/reports/{report_id}/reanalyze"
    assert api.post(url).status_code == 401
    for who in ("agent_a", "agent_b", "disabled"):
        assert reanalyze(api, tokens, report_id, who).status_code == 403, who
    assert len(analysis_rows(report_id)) == 1 and not audit_entries(report_id)


def test_reanalysis_replaces_the_latest_result_and_keeps_history(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, "api test reanalysis terrible service")
    run_worker_for(report_id)
    sup = bearer(tokens["supervisor"])
    assert api.get(f"/api/v1/reports/{report_id}", headers=sup).json()["sentiment"] == "Negative"

    r = reanalyze(api, tokens, report_id)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["already_queued"] is False and body["analysis_status"] == "pending"
    assert body["report_id"] == report_id

    # Two rows: the new pending one is the single latest, the old result is kept as history.
    rows = analysis_rows(report_id)
    assert len(rows) == 2 and sum(row["is_latest"] for row in rows) == 1
    latest = next(row for row in rows if row["is_latest"])
    history = next(row for row in rows if not row["is_latest"])
    assert latest["analysis_status"] == "pending" and latest["attempts"] == 0
    assert history["analysis_status"] == "completed" and history["sentiment"] == "Negative"

    # While it waits the report is pending, not Negative, and shows in the pending queue.
    assert api.get(f"/api/v1/reports/{report_id}", headers=sup).json()["sentiment"] is None
    queue = api.get("/api/v1/analytics/queue?status=pending&limit=200", headers=sup).json()
    assert report_id in [item["report_id"] for item in queue["items"]]

    # Asking again changes nothing and returns the same job.
    again = reanalyze(api, tokens, report_id)
    assert again.status_code == 202 and again.json()["already_queued"] is True
    assert again.json()["analysis_id"] == body["analysis_id"]
    assert len(analysis_rows(report_id)) == 2
    assert len(audit_entries(report_id)) == 1

    # The worker then handles the new job like any other.
    handled, rest = run_worker_for(report_id)
    assert (handled, rest) == (1, 0)
    rows = analysis_rows(report_id)
    latest = next(row for row in rows if row["is_latest"])
    assert latest["analysis_status"] == "completed" and latest["sentiment"] == "Negative"
    assert api.get(f"/api/v1/reports/{report_id}", headers=sup).json()["sentiment"] == "Negative"

    # Audited once, by the supervisor, with the previous result and nothing else.
    entry = audit_entries(report_id)[0]
    assert entry["metadata"] == {"previous_status": "completed", "previous_sentiment": "Negative"}
    assert entry["actor_id"] is not None


def test_a_failed_analysis_can_be_asked_for_again(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, "api test reanalysis blocked text")
    run_worker_for(report_id)
    assert analysis_rows(report_id)[0]["analysis_status"] == "failed"

    r = reanalyze(api, tokens, report_id)
    assert r.status_code == 202 and r.json()["already_queued"] is False
    rows = analysis_rows(report_id)
    assert len(rows) == 2 and next(row for row in rows if row["is_latest"])["analysis_status"] == "pending"
    assert audit_entries(report_id)[0]["metadata"]["previous_status"] == "failed"


def test_other_categories_and_unknown_reports_are_refused(api, tokens, categories):
    body = {
        "category_id": categories["Not a Member of APC"],
        "customer_phone": PHONE_DIGITS,
        "original_description": "api test reanalysis other category",
    }
    created = api.post(
        "/api/v1/reports", json=body, headers={**bearer(tokens["agent_a"]), "Idempotency-Key": new_key()}
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["id"]

    assert reanalyze(api, tokens, report_id).status_code == 409
    assert analysis_rows(report_id) == []
    assert reanalyze(api, tokens, str(uuid.uuid4())).status_code == 404
