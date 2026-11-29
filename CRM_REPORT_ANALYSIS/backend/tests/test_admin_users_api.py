import logging

import pytest
from fastapi.testclient import TestClient

from app.core.deps import get_supabase
from app.core.supabase import AuthAdminError, UpstreamUnavailable
from app.factory import create_app
from tests.conftest import auth
from tests.fakes import (
    AGENT_ID,
    OTHER_ID,
    SUPERVISOR_ID,
    FakeSupabase,
    db_error,
    profile,
)

PENDING_ID = "55555555-5555-5555-5555-555555555555"
NEW_ID = "66666666-6666-6666-6666-666666666666"
SUP = auth("supervisor-token")


class AdminFake(FakeSupabase):
    def __init__(self):
        super().__init__()
        self.tokens["pending-token"] = {"id": PENDING_ID, "email": "new@example.com"}
        self.profiles[PENDING_ID] = {
            **profile(PENDING_ID, name="New Person"),
            "must_change_password": True,
        }
        self.directory = [
            {**profile(SUPERVISOR_ID, role="supervisor", name="Sup"), "must_change_password": False,
             "created_at": "2026-01-01T00:00:00+00:00"},
            {**profile(AGENT_ID, name="Agent A"), "must_change_password": False,
             "created_at": "2026-01-02T00:00:00+00:00"},
            {**profile(OTHER_ID, status="disabled", name="Agent B"), "must_change_password": False,
             "created_at": "2026-01-03T00:00:00+00:00"},
        ]
        self.auth_calls = []
        self.auth_errors = {}   # method name -> exception to raise

    def _auth(self, name, *args):
        self.auth_calls.append((name, *args))
        self.calls.append((name, *args))
        error = self.auth_errors.get(name)
        if error:
            raise error

    async def user_select(self, token, table, params):
        self.calls.append(("user_select", token, table, params))
        if table == "profiles":
            if params.get("select") == "id,status":
                wanted = params["id"].removeprefix("eq.")
                return [{"id": r["id"], "status": r["status"]} for r in self.directory if r["id"] == wanted]
            if "id" in params:  # a user reading their own profile (database rules hide disabled ones)
                row = self.profiles.get(params["id"].removeprefix("eq."))
                return [row] if row and row["status"] == "active" else []
            rows = self.directory
            for key in ("role", "status"):
                if key in params:
                    rows = [r for r in rows if r[key] == params[key].removeprefix("eq.")]
            return rows
        return await super().user_select(token, table, params)

    async def admin_create_user(self, email, password):
        self._auth("admin_create_user", email, password)
        return {"id": NEW_ID, "email": email}

    async def admin_update_user(self, user_id, fields):
        self._auth("admin_update_user", user_id, fields)
        return {"id": user_id}

    async def admin_delete_user(self, user_id):
        self._auth("admin_delete_user", user_id)

    async def change_own_password(self, token, new_password):
        self._auth("change_own_password", token, new_password)


def user_row(user_id=NEW_ID, **overrides):
    row = {
        "id": user_id,
        "full_name": "Ada Obi",
        "email": "ada@example.com",
        "role": "agent",
        "status": "invited",
        "must_change_password": False,
        "created_at": "2026-11-06T10:00:00+00:00",
    }
    row.update(overrides)
    return row


@pytest.fixture
def fake():
    return AdminFake()


@pytest.fixture
def client(settings, fake):
    app = create_app(settings)
    app.dependency_overrides[get_supabase] = lambda: fake
    with TestClient(app) as c:
        yield c


def names(fake):
    return [c[0] for c in fake.calls]


# ---------------------------------------------------------------- who may use the admin endpoints

ADMIN_CALLS = [
    ("get", "/api/v1/admin/users", None),
    ("post", "/api/v1/admin/users", {"full_name": "Ada", "email": "ada@example.com"}),
    ("patch", f"/api/v1/admin/users/{AGENT_ID}", {"status": "disabled"}),
    ("post", f"/api/v1/admin/users/{AGENT_ID}/reset-password", None),
]


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_no_token_is_401(client, method, path, body):
    assert getattr(client, method)(path, **({"json": body} if body else {})).status_code == 401


@pytest.mark.parametrize("who", ["agent-token", "disabled-token"])
@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_agents_and_disabled_users_are_refused(client, fake, who, method, path, body):
    kwargs = {"headers": auth(who)}
    if body:
        kwargs["json"] = body
    assert getattr(client, method)(path, **kwargs).status_code == 403
    assert not [c for c in fake.calls if c[0] in ("admin_create_user", "admin_update_user", "service_rpc")]


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_a_supervisor_with_a_temporary_password_is_refused(client, fake, method, path, body):
    fake.tokens["pending-sup"] = {"id": PENDING_ID, "email": "p@example.com"}
    fake.profiles[PENDING_ID]["role"] = "supervisor"
    kwargs = {"headers": auth("pending-sup")}
    if body:
        kwargs["json"] = body
    r = getattr(client, method)(path, **kwargs)
    assert r.status_code == 403 and "Password change required" in r.json()["detail"]
    assert not fake.auth_calls


# ---------------------------------------------------------------- list

def test_list_returns_users_without_secrets(client, fake):
    r = client.get("/api/v1/admin/users", headers=SUP)
    assert r.status_code == 200
    body = r.json()
    assert [u["full_name"] for u in body] == ["Sup", "Agent A", "Agent B"]
    assert set(body[0]) == {"id", "full_name", "email", "role", "status", "must_change_password", "created_at"}
    call = [c for c in fake.calls if c[0] == "user_select" and c[2] == "profiles"][-1]
    assert call[1] == "supervisor-token"   # read with the supervisor's own token


def test_list_filters(client):
    assert [u["full_name"] for u in client.get("/api/v1/admin/users?status=disabled", headers=SUP).json()] == ["Agent B"]
    assert [u["full_name"] for u in client.get("/api/v1/admin/users?role=supervisor", headers=SUP).json()] == ["Sup"]


@pytest.mark.parametrize("query", ["role=owner", "status=banned", "q=ada", "limit=5"])
def test_bad_list_filters_are_rejected(client, query):
    assert client.get(f"/api/v1/admin/users?{query}", headers=SUP).status_code == 422


# ---------------------------------------------------------------- create

CREATE = {"full_name": "  Ada Obi ", "email": " Ada@Example.com ", "role": "agent"}


def test_create_user_flow(client, fake):
    fake.rpc_result["admin_create_profile"] = [user_row()]
    r = client.post("/api/v1/admin/users", json=CREATE, headers=SUP)
    assert r.status_code == 201
    body = r.json()

    (_, email, password) = [c for c in fake.auth_calls if c[0] == "admin_create_user"][0]
    assert email == "ada@example.com"
    assert body["temporary_password"] == password
    assert len(password) == 14
    assert body["user"]["status"] == "invited" and body["user"]["must_change_password"] is False
    assert r.headers["cache-control"] == "no-store"

    _, function, sent = fake.last("service_rpc")
    assert function == "admin_create_profile"
    assert sent == {
        "p_actor_id": SUPERVISOR_ID,
        "p_user_id": NEW_ID,
        "p_full_name": "Ada Obi",
        "p_email": "ada@example.com",
        "p_role": "agent",
    }
    assert names(fake).index("admin_create_user") < names(fake).index("service_rpc")


def test_the_password_is_never_written_to_logs(client, fake, caplog):
    fake.rpc_result["admin_create_profile"] = [user_row()]
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/v1/admin/users", json=CREATE, headers=SUP)
    assert r.json()["temporary_password"] not in caplog.text


def test_each_new_user_gets_a_different_password(client, fake):
    fake.rpc_result["admin_create_profile"] = [user_row()]
    passwords = {
        client.post("/api/v1/admin/users", json=CREATE, headers=SUP).json()["temporary_password"]
        for _ in range(5)
    }
    assert len(passwords) == 5


def test_supervisor_role_can_be_chosen(client, fake):
    fake.rpc_result["admin_create_profile"] = [user_row(role="supervisor")]
    client.post("/api/v1/admin/users", json={**CREATE, "role": "supervisor"}, headers=SUP)
    assert fake.last("service_rpc")[2]["p_role"] == "supervisor"


def test_email_already_in_the_sign_in_service_is_a_conflict(client, fake):
    fake.auth_errors["admin_create_user"] = AuthAdminError(422, "email_exists", "exists")
    r = client.post("/api/v1/admin/users", json=CREATE, headers=SUP)
    assert r.status_code == 409
    assert not [c for c in fake.calls if c[0] == "service_rpc"]


def test_a_failed_profile_step_removes_the_sign_in_user_again(client, fake):
    fake.rpc_result["admin_create_profile"] = db_error("EMAIL_ALREADY_USED")
    r = client.post("/api/v1/admin/users", json=CREATE, headers=SUP)
    assert r.status_code == 409
    assert ("admin_delete_user", NEW_ID) in fake.auth_calls


def test_cleanup_failure_does_not_hide_the_real_error(client, fake):
    fake.rpc_result["admin_create_profile"] = db_error("INVALID_NAME")
    fake.auth_errors["admin_delete_user"] = UpstreamUnavailable()
    r = client.post("/api/v1/admin/users", json=CREATE, headers=SUP)
    assert r.status_code == 422


def test_service_outage_while_creating_is_503(client, fake):
    fake.auth_errors["admin_create_user"] = UpstreamUnavailable()
    assert client.post("/api/v1/admin/users", json=CREATE, headers=SUP).status_code == 503


@pytest.mark.parametrize(
    "body",
    [
        {"full_name": "Ada", "email": "not-an-email"},
        {"full_name": "Ada", "email": "a b@example.com"},
        {"full_name": "Ada", "email": "a@b"},
        {"full_name": "   ", "email": "ada@example.com"},
        {"full_name": "x" * 101, "email": "ada@example.com"},
        {"full_name": "Ada", "email": "ada@example.com", "role": "owner"},
        {"full_name": "Ada", "email": "ada@example.com", "password": "ChosenByCaller1"},  # callers cannot pick passwords
        {"full_name": "Ada", "email": "ada@example.com", "status": "active"},
        {"email": "ada@example.com"},
        {"full_name": "Ada"},
    ],
)
def test_bad_create_requests_are_rejected_before_anything_is_created(client, fake, body):
    assert client.post("/api/v1/admin/users", json=body, headers=SUP).status_code == 422
    assert not fake.auth_calls


# ---------------------------------------------------------------- update

def test_role_change_does_not_touch_the_sign_in_service(client, fake):
    fake.rpc_result["admin_update_user"] = [user_row(AGENT_ID, role="supervisor", status="active")]
    r = client.patch(f"/api/v1/admin/users/{AGENT_ID}", json={"role": "supervisor"}, headers=SUP)
    assert r.status_code == 200 and r.json()["user"]["role"] == "supervisor"
    assert r.json()["warnings"] == []
    assert fake.last("service_rpc")[2] == {
        "p_actor_id": SUPERVISOR_ID, "p_user_id": AGENT_ID, "p_role": "supervisor", "p_status": None,
    }
    assert not fake.auth_calls


def test_disabling_blocks_sign_in_after_the_database_change(client, fake):
    fake.rpc_result["admin_update_user"] = [user_row(AGENT_ID, status="disabled")]
    r = client.patch(f"/api/v1/admin/users/{AGENT_ID}", json={"status": "disabled"}, headers=SUP)
    assert r.status_code == 200 and r.json()["warnings"] == []
    assert ("admin_update_user", AGENT_ID, {"ban_duration": "876000h"}) in fake.auth_calls
    assert names(fake).index("service_rpc") < names(fake).index("admin_update_user")


def test_if_blocking_sign_in_fails_the_account_is_still_disabled_and_you_are_told(client, fake):
    fake.rpc_result["admin_update_user"] = [user_row(AGENT_ID, status="disabled")]
    fake.auth_errors["admin_update_user"] = UpstreamUnavailable()
    r = client.patch(f"/api/v1/admin/users/{AGENT_ID}", json={"status": "disabled"}, headers=SUP)
    assert r.status_code == 200
    assert r.json()["user"]["status"] == "disabled"
    assert len(r.json()["warnings"]) == 1


def test_enabling_lifts_the_sign_in_block_before_the_database_change(client, fake):
    fake.rpc_result["admin_update_user"] = [user_row(OTHER_ID, status="active")]
    r = client.patch(f"/api/v1/admin/users/{OTHER_ID}", json={"status": "active"}, headers=SUP)   # OTHER_ID is disabled
    assert r.status_code == 200
    assert ("admin_update_user", OTHER_ID, {"ban_duration": "none"}) in fake.auth_calls
    assert names(fake).index("admin_update_user") < names(fake).index("service_rpc")


def test_if_lifting_the_block_fails_nothing_is_enabled(client, fake):
    fake.auth_errors["admin_update_user"] = UpstreamUnavailable()
    r = client.patch(f"/api/v1/admin/users/{OTHER_ID}", json={"status": "active"}, headers=SUP)
    assert r.status_code == 503
    assert not [c for c in fake.calls if c[0] == "service_rpc"]


def test_enabling_an_already_active_user_touches_nothing_else(client, fake):
    fake.rpc_result["admin_update_user"] = [user_row(AGENT_ID, status="active")]
    client.patch(f"/api/v1/admin/users/{AGENT_ID}", json={"status": "active"}, headers=SUP)
    assert not fake.auth_calls


def test_unknown_user_is_404_and_nothing_changes(client, fake):
    r = client.patch("/api/v1/admin/users/99999999-9999-9999-9999-999999999999", json={"role": "agent"}, headers=SUP)
    assert r.status_code == 404
    assert not [c for c in fake.calls if c[0] == "service_rpc"] and not fake.auth_calls


@pytest.mark.parametrize(
    "message,status",
    [("SELF_CHANGE_NOT_ALLOWED", 409), ("LAST_SUPERVISOR", 409), ("ACTOR_NOT_SUPERVISOR", 403),
     ("USER_NOT_FOUND", 404), ("INVALID_ROLE", 422)],
)
def test_database_rules_become_clear_answers(client, fake, message, status):
    fake.rpc_result["admin_update_user"] = db_error(message)
    r = client.patch(f"/api/v1/admin/users/{AGENT_ID}", json={"role": "agent"}, headers=SUP)
    assert r.status_code == status


@pytest.mark.parametrize(
    "body",
    [{}, {"role": "owner"}, {"status": "invited"}, {"status": "banned"}, {"role": None, "status": None},
     {"role": "agent", "full_name": "New Name"}, {"password": "x"}],
)
def test_bad_updates_are_rejected(client, fake, body):
    assert client.patch(f"/api/v1/admin/users/{AGENT_ID}", json=body, headers=SUP).status_code == 422
    assert not [c for c in fake.calls if c[0] == "service_rpc"]


def test_user_id_must_be_a_uuid(client):
    assert client.patch("/api/v1/admin/users/not-a-uuid", json={"role": "agent"}, headers=SUP).status_code == 422
    assert client.post("/api/v1/admin/users/not-a-uuid/reset-password", headers=SUP).status_code == 422


# ---------------------------------------------------------------- reset password

def test_reset_flags_first_then_sets_the_new_password(client, fake):
    fake.rpc_result["admin_mark_password_reset"] = [user_row(AGENT_ID, status="active", must_change_password=True)]
    r = client.post(f"/api/v1/admin/users/{AGENT_ID}/reset-password", headers=SUP)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    password = r.json()["temporary_password"]
    assert ("admin_update_user", AGENT_ID, {"password": password}) in fake.auth_calls
    assert names(fake).index("service_rpc") < names(fake).index("admin_update_user")
    assert fake.last("service_rpc")[2] == {"p_actor_id": SUPERVISOR_ID, "p_user_id": AGENT_ID}


def test_reset_for_yourself_is_refused_and_changes_nothing(client, fake):
    fake.rpc_result["admin_mark_password_reset"] = db_error("SELF_CHANGE_NOT_ALLOWED")
    r = client.post(f"/api/v1/admin/users/{SUPERVISOR_ID}/reset-password", headers=SUP)
    assert r.status_code == 409 and not fake.auth_calls


def test_reset_failure_after_flagging_is_reported(client, fake):
    fake.rpc_result["admin_mark_password_reset"] = [user_row(AGENT_ID)]
    fake.auth_errors["admin_update_user"] = UpstreamUnavailable()
    assert client.post(f"/api/v1/admin/users/{AGENT_ID}/reset-password", headers=SUP).status_code == 503


# ---------------------------------------------------------------- the person with a temporary password

PENDING = auth("pending-token")


def test_a_pending_user_can_see_who_they_are_and_that_a_change_is_due(client):
    r = client.get("/api/v1/me", headers=PENDING)
    assert r.status_code == 200 and r.json()["must_change_password"] is True


@pytest.mark.parametrize("path", ["/api/v1/reports", "/api/v1/categories", "/api/v1/reports/search"])
def test_a_pending_user_can_do_nothing_else(client, fake, path):
    r = client.post(path, json={}, headers=PENDING) if path.endswith("search") else client.get(path, headers=PENDING)
    assert r.status_code == 403 and "Password change required" in r.json()["detail"]
    assert not [c for c in fake.calls if c[0] in ("user_rpc", "service_rpc")]


def test_a_pending_user_cannot_create_reports(client, fake):
    body = {"category_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "customer_phone": "08031234567", "original_description": "x"}
    r = client.post("/api/v1/reports", json=body, headers={**PENDING, "Idempotency-Key": "key-for-tests-0001"})
    assert r.status_code == 403
    assert not [c for c in fake.calls if c[0] == "service_rpc"]


def test_choosing_a_password_uses_the_users_own_token_then_clears_the_flag(client, fake):
    fake.rpc_result["clear_must_change_password"] = True
    r = client.post("/api/v1/me/password", json={"new_password": "A much longer secret 2026"}, headers=PENDING)
    assert r.status_code == 204 and r.content == b""
    assert ("change_own_password", "pending-token", "A much longer secret 2026") in fake.auth_calls
    assert fake.last("service_rpc")[1:] == ("clear_must_change_password", {"p_user_id": PENDING_ID})
    assert names(fake).index("change_own_password") < names(fake).index("service_rpc")


def test_an_ordinary_user_may_also_change_their_password(client, fake):
    fake.rpc_result["clear_must_change_password"] = False
    r = client.post("/api/v1/me/password", json={"new_password": "Another long secret 99"}, headers=auth("agent-token"))
    assert r.status_code == 204


@pytest.mark.parametrize("password", ["short", "123456789", "          ", "x" * 73, ""])
def test_weak_new_passwords_are_refused_before_the_sign_in_service_is_called(client, fake, password):
    r = client.post("/api/v1/me/password", json={"new_password": password}, headers=PENDING)
    assert r.status_code == 422 and not fake.auth_calls


@pytest.mark.parametrize(
    "code,status", [("same_password", 422), ("weak_password", 422)],
)
def test_sign_in_service_refusals_are_explained(client, fake, code, status):
    fake.auth_errors["change_own_password"] = AuthAdminError(422, code, "x")
    r = client.post("/api/v1/me/password", json={"new_password": "A much longer secret 2026"}, headers=PENDING)
    assert r.status_code == status and r.json()["detail"]
    assert not [c for c in fake.calls if c[0] == "service_rpc"]   # the flag stays set


def test_an_expired_session_while_changing_the_password_is_401(client, fake):
    fake.auth_errors["change_own_password"] = AuthAdminError(401, "bad_jwt", "expired")
    r = client.post("/api/v1/me/password", json={"new_password": "A much longer secret 2026"}, headers=PENDING)
    assert r.status_code == 401


def test_disabled_users_cannot_change_a_password(client, fake):
    r = client.post("/api/v1/me/password", json={"new_password": "A much longer secret 2026"}, headers=auth("disabled-token"))
    assert r.status_code == 403 and not fake.auth_calls


def test_the_password_change_needs_a_token(client):
    assert client.post("/api/v1/me/password", json={"new_password": "A much longer secret 2026"}).status_code == 401
