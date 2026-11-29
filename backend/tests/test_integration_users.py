"""User management against the real DEV Supabase project: real accounts are created,
signed in, locked down and removed. Needs the same .env as test_integration.py and
migrations 001 to 013. Accounts created here use emails starting "it.user." and are
deleted afterwards.
"""

import uuid

import httpx
import pytest

# Fixtures and helpers are shared with test_integration.py.
from tests.test_integration import (  # noqa: F401
    ENV,
    _service_headers,
    _url,
    api,
    bearer,
    pytestmark,
    tokens,
)

NEW_PASSWORD = "A fresh long password 2026!"


def try_sign_in(email, password):
    r = httpx.post(
        _url("/auth/v1/token"),
        params={"grant_type": "password"},
        headers={"apikey": ENV["SUPABASE_ANON_KEY"]},
        json={"email": email, "password": password},
        timeout=30,
    )
    return r.status_code, (r.json().get("access_token") if r.status_code == 200 else None)


def direct(token, path, **kwargs):
    """Talk to the database API directly, skipping our backend entirely."""
    headers = {"apikey": ENV["SUPABASE_ANON_KEY"], "Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    return httpx.request(kwargs.pop("method", "GET"), _url(path), headers=headers, timeout=30, **kwargs)


@pytest.fixture(scope="module")
def created_ids():
    ids = []
    yield ids
    for user_id in ids:
        httpx.delete(_url(f"/auth/v1/admin/users/{user_id}"), headers=_service_headers(), timeout=30)


def new_email():
    return f"it.user.{uuid.uuid4().hex[:10]}@example.com"


def create(api, tokens, created_ids, email=None, role="agent"):
    email = email or new_email()
    r = api.post(
        "/api/v1/admin/users",
        json={"full_name": "Integration Person", "email": email, "role": role},
        headers=bearer(tokens["supervisor"]),
    )
    assert r.status_code == 201, r.text
    created_ids.append(r.json()["user"]["id"])
    return email, r.json()


def test_agents_cannot_manage_users(api, tokens):
    for who in ("agent_a", "disabled"):
        assert api.get("/api/v1/admin/users", headers=bearer(tokens[who])).status_code == 403
        r = api.post("/api/v1/admin/users", json={"full_name": "X", "email": new_email()}, headers=bearer(tokens[who]))
        assert r.status_code == 403
    assert api.get("/api/v1/admin/users").status_code == 401


def test_the_supervisor_sees_all_users_without_secrets(api, tokens):
    r = api.get("/api/v1/admin/users", headers=bearer(tokens["supervisor"]))
    assert r.status_code == 200
    emails = {u["email"] for u in r.json()}
    assert {"supervisor@example.com", "agent.a@example.com", "agent.b@example.com", "disabled@example.com"} <= emails
    assert all(set(u) == {"id", "full_name", "email", "role", "status", "must_change_password", "created_at"} for u in r.json())


def test_duplicate_email_is_refused(api, tokens, created_ids):
    email, _ = create(api, tokens, created_ids)
    r = api.post("/api/v1/admin/users", json={"full_name": "Again", "email": email.upper()}, headers=bearer(tokens["supervisor"]))
    assert r.status_code == 409
    r = api.post("/api/v1/admin/users", json={"full_name": "Dup", "email": "agent.a@example.com"}, headers=bearer(tokens["supervisor"]))
    assert r.status_code == 409


def test_supervisors_cannot_change_or_reset_themselves(api, tokens):
    me = api.get("/api/v1/me", headers=bearer(tokens["supervisor"])).json()["id"]
    sup = bearer(tokens["supervisor"])
    assert api.patch(f"/api/v1/admin/users/{me}", json={"role": "agent"}, headers=sup).status_code == 409
    assert api.patch(f"/api/v1/admin/users/{me}", json={"status": "disabled"}, headers=sup).status_code == 409
    assert api.post(f"/api/v1/admin/users/{me}/reset-password", headers=sup).status_code == 409
    assert api.get("/api/v1/me", headers=sup).json()["role"] == "supervisor"


def test_unknown_user_is_404(api, tokens):
    sup = bearer(tokens["supervisor"])
    assert api.patch(f"/api/v1/admin/users/{uuid.uuid4()}", json={"role": "agent"}, headers=sup).status_code == 404


def test_full_account_lifecycle(api, tokens, created_ids):
    sup = bearer(tokens["supervisor"])

    # 1. A supervisor creates the account and receives the initial password once.
    email, created = create(api, tokens, created_ids)
    user_id, temp = created["user"]["id"], created["temporary_password"]
    assert created["user"]["status"] == "invited" and created["user"]["must_change_password"] is False
    assert "password" not in str(api.get("/api/v1/admin/users", headers=sup).json()).lower().replace("must_change_password", "")

    # 2. The new user signs in with it. Their account becomes active and no password change is required.
    status, token = try_sign_in(email, temp)
    assert status == 200
    me = api.get("/api/v1/me", headers=bearer(token)).json()
    assert me["status"] == "active" and me["must_change_password"] is False

    # 3. They can work straight away, with the initial password.
    for path in ("/api/v1/reports", "/api/v1/categories"):
        assert api.get(path, headers=bearer(token)).status_code == 200, path
    assert api.get("/api/v1/analytics/overview", headers=bearer(token)).status_code == 403      # an agent

    # 4. Changing the password is optional, and still works.
    assert api.post("/api/v1/me/password", json={"new_password": "short"}, headers=bearer(token)).status_code == 422
    assert api.post("/api/v1/me/password", json={"new_password": temp}, headers=bearer(token)).status_code == 422
    assert api.post("/api/v1/me/password", json={"new_password": NEW_PASSWORD}, headers=bearer(token)).status_code == 204

    # 5. Afterwards only the new password works.
    assert try_sign_in(email, temp)[0] == 400
    status, token = try_sign_in(email, NEW_PASSWORD)
    assert status == 200
    assert api.get("/api/v1/me", headers=bearer(token)).json()["must_change_password"] is False
    page = api.get("/api/v1/reports", headers=bearer(token))
    assert page.status_code == 200 and page.json()["total"] == 0

    # 6. Promoting to supervisor opens analytics; demoting closes it again.
    r = api.patch(f"/api/v1/admin/users/{user_id}", json={"role": "supervisor"}, headers=sup)
    assert r.status_code == 200 and r.json()["user"]["role"] == "supervisor"
    assert api.get("/api/v1/analytics/overview", headers=bearer(token)).status_code == 200
    api.patch(f"/api/v1/admin/users/{user_id}", json={"role": "agent"}, headers=sup)
    assert api.get("/api/v1/analytics/overview", headers=bearer(token)).status_code == 403

    # 7. Disabling locks them out everywhere, even with a token that is still valid.
    r = api.patch(f"/api/v1/admin/users/{user_id}", json={"status": "disabled"}, headers=sup)
    assert r.status_code == 200 and r.json()["user"]["status"] == "disabled" and r.json()["warnings"] == []
    # (a banned user's token may be refused outright by the sign in service, so 401 is as good as 403)
    assert api.get("/api/v1/reports", headers=bearer(token)).status_code in (401, 403)
    assert direct(token, "/rest/v1/reports?select=id").json() == []
    assert try_sign_in(email, NEW_PASSWORD)[0] != 200                                            # sign in is blocked too

    # 8. Enabling brings them back.
    r = api.patch(f"/api/v1/admin/users/{user_id}", json={"status": "active"}, headers=sup)
    assert r.status_code == 200 and r.json()["user"]["status"] == "active"
    status, token = try_sign_in(email, NEW_PASSWORD)
    assert status == 200 and api.get("/api/v1/reports", headers=bearer(token)).status_code == 200

    # 9. A reset gives a new temporary password and, unlike creation, forces a change.
    r = api.post(f"/api/v1/admin/users/{user_id}/reset-password", headers=sup)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    second_temp = r.json()["temporary_password"]
    assert second_temp != temp and r.json()["user"]["must_change_password"] is True
    assert try_sign_in(email, NEW_PASSWORD)[0] == 400
    status, token = try_sign_in(email, second_temp)
    assert status == 200
    assert api.get("/api/v1/reports", headers=bearer(token)).status_code == 403

    # ...and so does the database itself, even when the backend is bypassed completely.
    assert direct(token, "/rest/v1/reports?select=id").json() == []
    assert direct(token, "/rest/v1/rpc/get_visible_reports", method="POST", json={}).status_code == 403
    assert len(direct(token, "/rest/v1/profiles?select=id").json()) == 1   # only their own profile

    assert api.post("/api/v1/me/password", json={"new_password": NEW_PASSWORD + "2"}, headers=bearer(token)).status_code == 204
    assert api.get("/api/v1/reports", headers=bearer(try_sign_in(email, NEW_PASSWORD + "2")[1])).status_code == 200

    # 10. Everything above left an audit trail with no emails or passwords in it.
    log = httpx.get(
        _url("/rest/v1/audit_logs"),
        params={"entity_id": f"eq.{user_id}", "select": "action,actor_id,metadata", "order": "created_at.asc"},
        headers=_service_headers(),
        timeout=30,
    ).json()
    actions = [row["action"] for row in log]
    assert actions[0] == "user.created"
    for expected in ("user.password_changed", "user.role_changed", "user.disabled", "user.enabled", "user.password_reset"):
        assert expected in actions, expected
    text = str(log)
    assert email not in text and NEW_PASSWORD not in text and temp not in text and second_temp not in text
