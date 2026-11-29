from tests.conftest import auth
from tests.fakes import (
    AGENT_ID,
    CATEGORY_ID,
    OTHER_ID,
    REPORT_ID,
    SUPERVISOR_ID,
    created_row,
    db_error,
    visible_row,
)
from app.core.supabase import PostgrestError

KEY = {"Idempotency-Key": "key-for-tests-0001"}
BODY = {
    "category_id": CATEGORY_ID,
    "customer_phone": "0803 123 4567",
    "original_description": "  The customer was happy.  ",
}


# ---------------------------------------------------------------- authentication

def test_health_is_public(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_missing_token_is_401(client):
    r = client.get("/api/v1/me")
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


def test_unknown_token_is_401(client):
    assert client.get("/api/v1/me", headers=auth("nonsense")).status_code == 401


def test_disabled_account_is_403_everywhere(client, fake):
    for method, path in [("get", "/api/v1/me"), ("get", "/api/v1/reports"), ("get", "/api/v1/categories")]:
        r = getattr(client, method)(path, headers=auth("disabled-token"))
        assert r.status_code == 403, path
    r = client.post("/api/v1/reports", json=BODY, headers={**auth("disabled-token"), **KEY})
    assert r.status_code == 403
    assert not [c for c in fake.calls if c[0] in ("service_rpc", "user_rpc")]


def test_me_returns_profile_without_token(client):
    r = client.get("/api/v1/me", headers=auth("agent-token"))
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == AGENT_ID and body["role"] == "agent"
    assert "token" not in body


def test_auth_service_down_is_503(client, fake):
    fake.unavailable = True
    assert client.get("/api/v1/me", headers=auth("agent-token")).status_code == 503


def test_categories_are_listed_with_user_token(client, fake):
    r = client.get("/api/v1/categories", headers=auth("agent-token"))
    assert r.json() == [{"id": CATEGORY_ID, "name": "Customer Feedback"}]
    assert fake.last("user_select")[1] == "agent-token"


# ---------------------------------------------------------------- create report

def test_create_report_success(client, fake):
    fake.rpc_result["create_report_atomic"] = created_row()
    r = client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
    assert r.status_code == 201
    assert r.json() == {
        "id": REPORT_ID,
        "status": "Logged",
        "created_at": "2026-11-02T08:30:00Z",
        "analysis_status": "pending",
        "duplicate": False,
    }


def test_create_report_uses_token_identity_and_normalized_phone(client, fake):
    fake.rpc_result["create_report_atomic"] = created_row()
    client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
    _, function, sent = fake.last("service_rpc")
    assert function == "create_report_atomic"
    assert sent["p_agent_id"] == AGENT_ID
    assert sent["p_phone"] == "08031234567"
    assert sent["p_idempotency_key"] == "key-for-tests-0001"
    # The description is stored exactly as typed, spaces included.
    assert sent["p_description"] == "  The customer was happy.  "


def test_client_cannot_choose_the_agent(client, fake):
    payload = {**BODY, "agent_id": OTHER_ID}
    r = client.post("/api/v1/reports", json=payload, headers={**auth("agent-token"), **KEY})
    assert r.status_code == 422
    assert not [c for c in fake.calls if c[0] == "service_rpc"]


def test_retry_returns_200_and_the_same_report(client, fake):
    fake.rpc_result["create_report_atomic"] = created_row(duplicate=True)
    r = client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
    assert r.status_code == 200
    assert r.json()["duplicate"] is True and r.json()["id"] == REPORT_ID


def test_non_feedback_report_has_no_analysis_status(client, fake):
    fake.rpc_result["create_report_atomic"] = created_row(analysis_status=None)
    r = client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
    assert r.status_code == 201 and r.json()["analysis_status"] is None


def test_idempotency_key_is_required(client):
    r = client.post("/api/v1/reports", json=BODY, headers=auth("agent-token"))
    assert r.status_code == 422


def test_idempotency_key_format_is_checked(client):
    for bad in ("short", "x" * 129, "has spaces in it", "bad/chars/here!"):
        r = client.post(
            "/api/v1/reports", json=BODY, headers={**auth("agent-token"), "Idempotency-Key": bad}
        )
        assert r.status_code == 422, bad


def test_invalid_payloads_are_rejected_before_any_database_call(client, fake):
    bad_bodies = [
        {**BODY, "customer_phone": "0803123456"},
        {**BODY, "customer_phone": "+2348031234567"},
        {**BODY, "customer_phone": "phone"},
        {**BODY, "original_description": "   "},
        {**BODY, "original_description": ""},
        {**BODY, "original_description": "x" * 5001},
        {**BODY, "category_id": "not-a-uuid"},
        {k: v for k, v in BODY.items() if k != "category_id"},
    ]
    for payload in bad_bodies:
        r = client.post("/api/v1/reports", json=payload, headers={**auth("agent-token"), **KEY})
        assert r.status_code == 422, payload
    assert not [c for c in fake.calls if c[0] == "service_rpc"]


def test_database_business_errors_map_to_clear_statuses(client, fake):
    cases = {
        "ACCOUNT_NOT_ACTIVE": 403,
        "CATEGORY_NOT_AVAILABLE": 422,
        "IDEMPOTENCY_KEY_REUSED": 409,
        "INVALID_PHONE": 422,
    }
    for message, status in cases.items():
        fake.rpc_result["create_report_atomic"] = db_error(message)
        r = client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
        assert r.status_code == status, message


def test_unknown_database_error_does_not_leak_details(client, fake):
    fake.rpc_result["create_report_atomic"] = db_error("secret internal table name", 400, "XX000")
    r = client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
    assert r.status_code == 500
    assert "secret" not in r.text


def test_database_down_during_create_is_503(client, fake):
    from app.core.supabase import UpstreamUnavailable

    fake.rpc_result["create_report_atomic"] = UpstreamUnavailable()
    r = client.post("/api/v1/reports", json=BODY, headers={**auth("agent-token"), **KEY})
    assert r.status_code == 503


# ---------------------------------------------------------------- list and search

def test_list_calls_the_database_with_the_users_own_token(client, fake):
    fake.rpc_result["get_visible_reports"] = [visible_row()]
    r = client.get("/api/v1/reports", headers=auth("agent-token"))
    assert r.status_code == 200
    _, token, function, body = fake.last_rpc("get_visible_reports")
    assert token == "agent-token" and function == "get_visible_reports"
    assert body == {"p_limit": 50, "p_offset": 0}


def test_list_shapes_the_page(client, fake):
    fake.rpc_result["get_visible_reports"] = [visible_row(total_count=7)]
    body = client.get("/api/v1/reports?limit=10&offset=20", headers=auth("agent-token")).json()
    assert body["total"] == 7 and body["limit"] == 10 and body["offset"] == 20
    item = body["items"][0]
    assert item["customer_phone_masked"] == "0803***4567"
    assert "total_count" not in item
    assert "customer_phone" not in item


def test_empty_page_has_zero_total(client, fake):
    fake.rpc_result["get_visible_reports"] = []
    body = client.get("/api/v1/reports", headers=auth("agent-token")).json()
    assert body == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_dates_become_lagos_day_boundaries_with_inclusive_end(client, fake):
    fake.rpc_result["get_visible_reports"] = []
    client.get(
        f"/api/v1/reports?start_date=2026-10-01&end_date=2026-10-19&sentiment=Negative&category_id={CATEGORY_ID}",
        headers=auth("supervisor-token"),
    )
    body = fake.last_rpc("get_visible_reports")[3]
    assert body["p_start"] == "2026-10-01T00:00:00+01:00"
    assert body["p_end"] == "2026-10-20T00:00:00+01:00"
    assert body["p_sentiment"] == "Negative"
    assert body["p_category_id"] == CATEGORY_ID


def test_bad_list_filters_are_rejected(client):
    for query in [
        "limit=0",
        "limit=201",
        "offset=-1",
        "sentiment=Happy",
        "category_id=nope",
        "start_date=2026-10-20&end_date=2026-10-01",
        "unknown_filter=1",
        "phone=08031234567",   # phone search is body only
        "search=secret",       # text search is body only
    ]:
        r = client.get(f"/api/v1/reports?{query}", headers=auth("agent-token"))
        assert r.status_code == 422, query


def test_agent_filter_refused_by_database_is_403(client, fake):
    fake.rpc_result["get_visible_reports"] = db_error("Only supervisors may filter", 403, "42501")
    r = client.get(f"/api/v1/reports?agent_id={OTHER_ID}", headers=auth("agent-token"))
    assert r.status_code == 403


def test_expired_token_during_query_is_401(client, fake):
    fake.rpc_result["get_visible_reports"] = db_error("JWT expired", 401, "PGRST301")
    assert client.get("/api/v1/reports", headers=auth("agent-token")).status_code == 401


def test_search_normalizes_phone_and_keeps_text_exact(client, fake):
    fake.rpc_result["get_visible_reports"] = []
    r = client.post(
        "/api/v1/reports/search",
        json={"phone": "0803 123 4567", "search": "  50% off_deal  "},
        headers=auth("supervisor-token"),
    )
    assert r.status_code == 200
    body = fake.last_rpc("get_visible_reports")[3]
    assert body["p_phone_query"] == "08031234567"
    assert body["p_search"] == "  50% off_deal  "  # trimming and escaping happen in the database


def test_search_rejects_a_bad_phone_and_long_text(client):
    assert client.post("/api/v1/reports/search", json={"phone": "0803"}, headers=auth("agent-token")).status_code == 422
    assert client.post("/api/v1/reports/search", json={"search": "x" * 201}, headers=auth("agent-token")).status_code == 422


def test_blank_phone_in_search_means_no_phone_filter(client, fake):
    fake.rpc_result["get_visible_reports"] = []
    client.post("/api/v1/reports/search", json={"phone": "  "}, headers=auth("agent-token"))
    assert "p_phone_query" not in fake.last_rpc("get_visible_reports")[3]


# ---------------------------------------------------------------- single report

def test_get_report_found(client, fake):
    fake.rpc_result["get_visible_reports"] = [visible_row()]
    r = client.get(f"/api/v1/reports/{REPORT_ID}", headers=auth("agent-token"))
    assert r.status_code == 200 and r.json()["id"] == REPORT_ID
    assert fake.last_rpc("get_visible_reports")[3]["p_report_id"] == REPORT_ID


def test_list_adds_the_latest_analysis_status(client, fake):
    other = "cccccccc-cccc-cccc-cccc-cccccccccccc"
    fake.rpc_result["get_visible_reports"] = [visible_row(total_count=2), visible_row(id=other, sentiment=None)]
    fake.rpc_result["report_analysis_statuses"] = [{"report_id": REPORT_ID, "analysis_status": "completed"}]
    body = client.get("/api/v1/reports", headers=auth("agent-token")).json()
    assert [i["analysis_status"] for i in body["items"]] == ["completed", None]
    _, token, _, sent = fake.last_rpc("report_analysis_statuses")
    assert token == "agent-token" and sent == {"p_report_ids": [REPORT_ID, other]}


def test_single_report_has_its_analysis_status(client, fake):
    fake.rpc_result["get_visible_reports"] = [visible_row(sentiment=None)]
    fake.rpc_result["report_analysis_statuses"] = [{"report_id": REPORT_ID, "analysis_status": "pending"}]
    body = client.get(f"/api/v1/reports/{REPORT_ID}", headers=auth("agent-token")).json()
    assert body["analysis_status"] == "pending"


def test_empty_page_skips_the_status_lookup(client, fake):
    fake.rpc_result["get_visible_reports"] = []
    client.get("/api/v1/reports", headers=auth("agent-token"))
    assert not [c for c in fake.calls if c[0] == "user_rpc" and c[2] == "report_analysis_statuses"]


def test_list_still_works_if_the_status_function_is_missing(client, fake):
    fake.rpc_result["get_visible_reports"] = [visible_row()]
    fake.rpc_result["report_analysis_statuses"] = db_error("function not found", 404, "PGRST202")
    r = client.get("/api/v1/reports", headers=auth("agent-token"))
    assert r.status_code == 200 and r.json()["items"][0]["analysis_status"] is None


def test_expired_token_during_status_lookup_is_401(client, fake):
    fake.rpc_result["get_visible_reports"] = [visible_row()]
    fake.rpc_result["report_analysis_statuses"] = db_error("JWT expired", 401, "PGRST301")
    assert client.get("/api/v1/reports", headers=auth("agent-token")).status_code == 401


def test_hidden_and_missing_reports_look_identical(client, fake):
    fake.rpc_result["get_visible_reports"] = []
    r = client.get(f"/api/v1/reports/{REPORT_ID}", headers=auth("other-token"))
    assert r.status_code == 404 and r.json() == {"detail": "Report not found"}


def test_report_id_must_be_a_uuid(client):
    assert client.get("/api/v1/reports/not-a-uuid", headers=auth("agent-token")).status_code == 422


# ---------------------------------------------------------------- roles and CORS

def test_require_supervisor_guard(settings, fake):
    from fastapi import Depends
    from fastapi.testclient import TestClient

    from app.core.deps import get_supabase, require_supervisor
    from app.factory import create_app

    app = create_app(settings)
    app.dependency_overrides[get_supabase] = lambda: fake

    @app.get("/only-supervisors")
    async def only(user=Depends(require_supervisor)):
        return {"id": str(user.id)}

    with TestClient(app) as c:
        assert c.get("/only-supervisors", headers=auth("agent-token")).status_code == 403
        assert c.get("/only-supervisors", headers=auth("supervisor-token")).json() == {"id": SUPERVISOR_ID}
        assert c.get("/only-supervisors").status_code == 401


def test_cors_allows_only_the_configured_origin(client):
    ok = client.options(
        "/api/v1/reports",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,idempotency-key",
        },
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options(
        "/api/v1/reports",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in bad.headers


def test_cors_preflight_passes_for_every_method_the_api_uses(client):
    """A browser asks permission before PATCH or POST. Every route must be allowed through,
    so a new route with a method missing from the CORS list is caught here."""
    origin = "http://localhost:5173"
    for path, operations in client.app.openapi()["paths"].items():
        for method in operations:
            r = client.options(
                path.replace("{report_id}", "x").replace("{user_id}", "x"),
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": method.upper(),
                    "Access-Control-Request-Headers": "authorization,content-type",
                },
            )
            assert r.status_code == 200, f"{method.upper()} {path} is blocked by CORS"
            assert r.headers.get("access-control-allow-origin") == origin


def test_cors_still_refuses_methods_the_api_does_not_use(client):
    r = client.options(
        "/api/v1/admin/users/x",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "DELETE"},
    )
    assert r.status_code == 400
