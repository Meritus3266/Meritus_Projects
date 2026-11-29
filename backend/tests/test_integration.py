"""End to end tests against the real DEV Supabase project.

They run the actual FastAPI app, sign in as the four test users and call the
real database. They need backend/.env to contain SUPABASE_URL, SUPABASE_ANON_KEY,
SUPABASE_SERVICE_ROLE_KEY and TEST_PASSWORD, and they need migrations 001 to 005
and the seed file 003 applied. Without those keys the tests are skipped.

Reports created here start with the text "api test" and are deleted afterwards.
If a run is interrupted, clean up with:
    delete from public.reports where original_description like 'api test%';
"""

import asyncio
import os
import uuid

import httpx
import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.supabase import SupabaseClient
from app.factory import create_app
from app.services.gemini import ProviderBlocked
from app.workers.sentiment import SentimentWorker

ENV = {**dotenv_values(".env"), **os.environ}
REQUIRED = ["SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "TEST_PASSWORD"]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        any(not ENV.get(k) for k in REQUIRED),
        reason="needs SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SERVICE_ROLE_KEY and TEST_PASSWORD in .env",
    ),
]

PHONE_WITH_SPACES = "0805 555 0001"
PHONE_DIGITS = "08055550001"
MASKED = "0805***0001"


def _url(path):
    return ENV["SUPABASE_URL"].rstrip("/") + path


def _service_headers():
    key = ENV["SUPABASE_SERVICE_ROLE_KEY"]
    headers = {"apikey": key}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _sign_in(email):
    r = httpx.post(
        _url("/auth/v1/token"),
        params={"grant_type": "password"},
        headers={"apikey": ENV["SUPABASE_ANON_KEY"]},
        json={"email": email, "password": ENV["TEST_PASSWORD"]},
        timeout=30,
    )
    assert r.status_code == 200, f"sign in failed for {email}: {r.text}"
    return r.json()["access_token"]


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def new_key():
    return f"it-{uuid.uuid4().hex}"


@pytest.fixture(scope="module")
def api():
    settings = Settings(
        _env_file=None,
        supabase_url=ENV["SUPABASE_URL"],
        supabase_anon_key=ENV["SUPABASE_ANON_KEY"],
        supabase_service_role_key=ENV["SUPABASE_SERVICE_ROLE_KEY"],
    )
    with TestClient(create_app(settings)) as client:
        yield client
    # Clean up every report this module created (analysis rows are removed with them).
    httpx.delete(
        _url("/rest/v1/reports"),
        params={"original_description": "like.api test*"},
        headers=_service_headers(),
        timeout=30,
    )


@pytest.fixture(scope="module")
def tokens():
    return {
        "agent_a": _sign_in("agent.a@example.com"),
        "agent_b": _sign_in("agent.b@example.com"),
        "supervisor": _sign_in("supervisor@example.com"),
        "disabled": _sign_in("disabled@example.com"),
    }


@pytest.fixture(scope="module")
def categories(api, tokens):
    rows = api.get("/api/v1/categories", headers=bearer(tokens["agent_a"])).json()
    by_name = {row["name"]: row["id"] for row in rows}
    assert len(by_name) == 3
    return by_name


@pytest.fixture(scope="module")
def feedback_report(api, tokens, categories):
    """One feedback report created by agent A, shared by the tests below."""
    key = new_key()
    body = {
        "category_id": categories["Customer Feedback"],
        "customer_phone": PHONE_WITH_SPACES,
        "original_description": "api test  great service, thank you ",
    }
    r = api.post("/api/v1/reports", json=body, headers={**bearer(tokens["agent_a"]), "Idempotency-Key": key})
    assert r.status_code == 201, r.text
    return {"key": key, "body": body, "created": r.json()}


def test_requests_without_a_token_are_refused(api):
    assert api.get("/api/v1/reports").status_code == 401
    assert api.get("/api/v1/me", headers=bearer("garbage")).status_code == 401


def test_me_and_roles(api, tokens):
    assert api.get("/api/v1/me", headers=bearer(tokens["agent_a"])).json()["role"] == "agent"
    assert api.get("/api/v1/me", headers=bearer(tokens["supervisor"])).json()["role"] == "supervisor"


def test_new_feedback_report(feedback_report):
    created = feedback_report["created"]
    assert created["status"] == "Logged"
    assert created["analysis_status"] == "pending"
    assert created["duplicate"] is False


def test_report_detail_is_masked_and_unaltered(api, tokens, feedback_report):
    report_id = feedback_report["created"]["id"]
    r = api.get(f"/api/v1/reports/{report_id}", headers=bearer(tokens["agent_a"]))
    assert r.status_code == 200
    body = r.json()
    assert body["customer_phone_masked"] == MASKED
    assert PHONE_DIGITS not in r.text
    assert body["original_description"] == feedback_report["body"]["original_description"]
    assert body["sentiment"] is None  # pending analysis is not counted as neutral
    assert body["analysis_status"] == "pending"


def test_retry_with_same_key_returns_same_report(api, tokens, feedback_report):
    headers = {**bearer(tokens["agent_a"]), "Idempotency-Key": feedback_report["key"]}
    r = api.post("/api/v1/reports", json=feedback_report["body"], headers=headers)
    assert r.status_code == 200
    assert r.json()["id"] == feedback_report["created"]["id"]
    assert r.json()["duplicate"] is True


def test_same_key_with_different_content_is_refused(api, tokens, feedback_report):
    changed = {**feedback_report["body"], "original_description": "api test a different text"}
    headers = {**bearer(tokens["agent_a"]), "Idempotency-Key": feedback_report["key"]}
    assert api.post("/api/v1/reports", json=changed, headers=headers).status_code == 409


def test_other_category_gets_no_analysis(api, tokens, categories):
    body = {
        "category_id": categories["Not a Member of APC"],
        "customer_phone": PHONE_DIGITS,
        "original_description": "api test not a member",
    }
    r = api.post("/api/v1/reports", json=body, headers={**bearer(tokens["agent_a"]), "Idempotency-Key": new_key()})
    assert r.status_code == 201
    assert r.json()["analysis_status"] is None
    detail = api.get(f"/api/v1/reports/{r.json()['id']}", headers=bearer(tokens["agent_a"]))
    assert detail.status_code == 200 and detail.json()["analysis_status"] is None


def test_unknown_category_is_refused(api, tokens):
    body = {
        "category_id": str(uuid.uuid4()),
        "customer_phone": PHONE_DIGITS,
        "original_description": "api test unknown category",
    }
    r = api.post("/api/v1/reports", json=body, headers={**bearer(tokens["agent_a"]), "Idempotency-Key": new_key()})
    assert r.status_code == 422


def test_other_agent_cannot_see_the_report_but_supervisor_can(api, tokens, feedback_report):
    path = f"/api/v1/reports/{feedback_report['created']['id']}"
    assert api.get(path, headers=bearer(tokens["agent_b"])).status_code == 404
    assert api.get(path, headers=bearer(tokens["supervisor"])).status_code == 200


def test_lists_are_scoped_to_the_caller(api, tokens, feedback_report):
    report_id = feedback_report["created"]["id"]
    mine = api.get("/api/v1/reports?limit=200", headers=bearer(tokens["agent_a"])).json()
    assert report_id in [item["id"] for item in mine["items"]]
    assert len({item["agent_id"] for item in mine["items"]}) == 1

    theirs = api.get("/api/v1/reports?limit=200", headers=bearer(tokens["agent_b"])).json()
    assert report_id not in [item["id"] for item in theirs["items"]]

    everyone = api.get("/api/v1/reports?limit=200", headers=bearer(tokens["supervisor"])).json()
    assert report_id in [item["id"] for item in everyone["items"]]


def test_agent_cannot_filter_by_another_agent(api, tokens):
    other = api.get("/api/v1/reports", headers=bearer(tokens["agent_b"])).json()["items"][0]["agent_id"]
    r = api.get(f"/api/v1/reports?agent_id={other}", headers=bearer(tokens["agent_a"]))
    assert r.status_code == 403


def test_search_by_phone_and_text_respects_ownership(api, tokens, feedback_report):
    report_id = feedback_report["created"]["id"]
    payload = {"phone": PHONE_WITH_SPACES}

    found = api.post("/api/v1/reports/search", json=payload, headers=bearer(tokens["agent_a"])).json()
    assert report_id in [item["id"] for item in found["items"]]
    assert PHONE_DIGITS not in str(found)

    hidden = api.post("/api/v1/reports/search", json=payload, headers=bearer(tokens["agent_b"])).json()
    assert report_id not in [item["id"] for item in hidden["items"]]

    text = api.post("/api/v1/reports/search", json={"search": "api test  great"}, headers=bearer(tokens["supervisor"])).json()
    assert report_id in [item["id"] for item in text["items"]]


def test_date_and_sentiment_filters_are_accepted(api, tokens):
    r = api.get(
        "/api/v1/reports?start_date=2020-01-01&end_date=2099-12-31&sentiment=Positive",
        headers=bearer(tokens["supervisor"]),
    )
    assert r.status_code == 200


def test_disabled_user_is_locked_out(api, tokens, categories):
    headers = bearer(tokens["disabled"])
    assert api.get("/api/v1/me", headers=headers).status_code == 403
    assert api.get("/api/v1/reports", headers=headers).status_code == 403
    body = {
        "category_id": categories["Customer Feedback"],
        "customer_phone": PHONE_DIGITS,
        "original_description": "api test disabled user",
    }
    r = api.post("/api/v1/reports", json=body, headers={**headers, "Idempotency-Key": new_key()})
    assert r.status_code == 403


# --------------------------------------------------------------------------
# AI sentiment worker, end to end, with a scripted stand in for Gemini.
# Each run is limited to the one report it just created, so other pending
# rows in the project are never touched.
# --------------------------------------------------------------------------


class ScriptedClassifier:
    model_label = "scripted|test"

    async def classify(self, description):
        if "blocked" in description:
            raise ProviderBlocked("the provider blocked the input")
        if "unsure" in description:
            return '{"sentiment": "Neutral", "confidence": 0.4, "ambiguous": true}'
        return '{"sentiment": "Negative", "confidence": 0.93, "ambiguous": false}'


def _settings():
    return Settings(
        _env_file=None,
        supabase_url=ENV["SUPABASE_URL"],
        supabase_anon_key=ENV["SUPABASE_ANON_KEY"],
        supabase_service_role_key=ENV["SUPABASE_SERVICE_ROLE_KEY"],
    )


def run_worker_for(report_id):
    async def go():
        settings = _settings()
        async with httpx.AsyncClient(timeout=30) as http:
            worker = SentimentWorker(SupabaseClient(settings, http), ScriptedClassifier())
            first = await worker.run_batch(report_id=report_id)
            second = await worker.run_batch(report_id=report_id)
            return first, second

    return asyncio.run(go())


def analysis_rows(report_id):
    r = httpx.get(
        _url("/rest/v1/report_analysis"),
        params={"report_id": f"eq.{report_id}", "select": "analysis_status,sentiment,confidence,review_required,analysis_version,attempts,last_error,is_latest"},
        headers=_service_headers(),
        timeout=30,
    )
    assert r.status_code == 200, r.text
    return r.json()


def create_feedback(api, tokens, categories, text):
    body = {
        "category_id": categories["Customer Feedback"],
        "customer_phone": PHONE_DIGITS,
        "original_description": text,
    }
    r = api.post("/api/v1/reports", json=body, headers={**bearer(tokens["agent_a"]), "Idempotency-Key": new_key()})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_worker_labels_a_report_end_to_end(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, "api test worker terrible service")

    first, second = run_worker_for(report_id)
    assert (first, second) == (1, 0)  # handled once, nothing left afterwards

    row = analysis_rows(report_id)[0]
    assert row["analysis_status"] == "completed" and row["sentiment"] == "Negative"
    assert float(row["confidence"]) == 0.93 and row["review_required"] is False
    assert row["analysis_version"] == "scripted|test"

    for who, expected in (("agent_a", 200), ("supervisor", 200), ("agent_b", 404)):
        r = api.get(f"/api/v1/reports/{report_id}", headers=bearer(tokens[who]))
        assert r.status_code == expected, who
        if expected == 200:
            assert r.json()["sentiment"] == "Negative"

    listed = api.get("/api/v1/reports?sentiment=Negative&limit=200", headers=bearer(tokens["supervisor"])).json()
    assert report_id in [item["id"] for item in listed["items"]]


def test_worker_flags_an_uncertain_result_for_review(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, "api test worker unsure what to say")
    run_worker_for(report_id)
    row = analysis_rows(report_id)[0]
    assert row["sentiment"] == "Neutral" and row["review_required"] is True


def test_worker_failure_is_recorded_not_fabricated(api, tokens, categories):
    report_id = create_feedback(api, tokens, categories, "api test worker blocked text")
    run_worker_for(report_id)
    row = analysis_rows(report_id)[0]
    assert row["analysis_status"] == "failed" and row["sentiment"] is None
    assert row["last_error"].startswith("Blocked by the AI provider")
    detail = api.get(f"/api/v1/reports/{report_id}", headers=bearer(tokens["supervisor"])).json()
    assert detail["sentiment"] is None  # a failed analysis is not counted as any sentiment
