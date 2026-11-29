"""GET /api/v1/audit-logs, tested offline with a stand in database."""

import pytest

from app.services.audit import ACTIONS, label_for
from tests.conftest import auth
from tests.fakes import AGENT_ID, SUPERVISOR_ID, db_error

SUP = auth("supervisor-token")
URL = "/api/v1/audit-logs"
ENTRY_ID = "dddddddd-dddd-dddd-dddd-dddddddddddd"
REPORT_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


def row(**overrides):
    base = {
        "a_id": ENTRY_ID,
        "a_created_at": "2026-11-05T10:00:00+00:00",
        "a_actor_id": SUPERVISOR_ID,
        "a_actor_name": "Sup",
        "a_action": "user.created",
        "a_entity_type": "user",
        "a_entity_id": AGENT_ID,
        "a_entity_name": "Agent A",
        "a_metadata": {"role": "agent"},
        "a_total": 1,
    }
    base.update(overrides)
    return base


def rpc_calls(fake):
    return [c for c in fake.calls if c[0] == "user_rpc"]


def test_a_supervisor_reads_the_log(client, fake):
    fake.rpc_result["audit_log_search"] = [row(a_total=7)]
    r = client.get(URL, headers=SUP)
    assert r.status_code == 200
    body = r.json()
    assert (body["total"], body["limit"], body["offset"]) == (7, 50, 0)
    assert body["items"] == [
        {
            "id": ENTRY_ID,
            "created_at": "2026-11-05T10:00:00Z",
            "actor_id": SUPERVISOR_ID,
            "actor_name": "Sup",
            "action": "user.created",
            "action_label": "User created",
            "entity_type": "user",
            "entity_id": AGENT_ID,
            "entity_name": "Agent A",
            "metadata": {"role": "agent"},
        }
    ]


def test_it_uses_the_supervisors_own_token_and_sends_only_what_was_asked(client, fake):
    fake.rpc_result["audit_log_search"] = []
    client.get(URL, headers=SUP)
    assert rpc_calls(fake) == [("user_rpc", "supervisor-token", "audit_log_search", {"p_limit": 50, "p_offset": 0})]


def test_filters_and_lagos_days_are_passed_to_the_database(client, fake):
    fake.rpc_result["audit_log_search"] = []
    r = client.get(
        URL,
        params={
            "action": "user.role_changed",
            "entity_type": "user",
            "entity_id": AGENT_ID,
            "actor_id": SUPERVISOR_ID,
            "start_date": "2026-11-02",
            "end_date": "2026-11-04",
            "limit": 20,
            "offset": 40,
        },
        headers=SUP,
    )
    assert r.status_code == 200 and (r.json()["limit"], r.json()["offset"]) == (20, 40)
    assert rpc_calls(fake)[0][3] == {
        "p_action": "user.role_changed",
        "p_entity_type": "user",
        "p_entity_id": AGENT_ID,
        "p_actor_id": SUPERVISOR_ID,
        "p_start": "2026-11-02T00:00:00+01:00",
        "p_end": "2026-11-05T00:00:00+01:00",        # the end day is included
        "p_limit": 20,
        "p_offset": 40,
    }


def test_a_change_the_user_made_themselves_has_no_actor(client, fake):
    fake.rpc_result["audit_log_search"] = [
        row(a_actor_id=None, a_actor_name=None, a_action="user.password_changed", a_metadata={})
    ]
    item = client.get(URL, headers=SUP).json()["items"][0]
    assert item["actor_id"] is None and item["actor_name"] is None
    assert item["action_label"] == "Password changed by the user"


def test_an_unknown_action_is_shown_with_its_raw_name(client, fake):
    fake.rpc_result["audit_log_search"] = [row(a_action="something.new")]
    item = client.get(URL, headers=SUP).json()["items"][0]
    assert item["action"] == "something.new" and item["action_label"] == "something.new"


def test_empty_metadata_is_an_empty_object(client, fake):
    fake.rpc_result["audit_log_search"] = [row(a_metadata=None)]
    assert client.get(URL, headers=SUP).json()["items"][0]["metadata"] == {}


def test_no_entries_gives_a_zero_total(client, fake):
    fake.rpc_result["audit_log_search"] = []
    assert client.get(URL, headers=SUP).json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


@pytest.mark.parametrize("path", [URL, URL + "/actions"])
@pytest.mark.parametrize("token", ["agent-token", "other-token", "disabled-token"])
def test_only_supervisors_may_read_the_log(client, fake, path, token):
    assert client.get(path, headers=auth(token)).status_code == 403
    assert not rpc_calls(fake)


@pytest.mark.parametrize("path", [URL, URL + "/actions"])
def test_a_request_without_a_token_is_refused(client, fake, path):
    assert client.get(path).status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 201},
        {"offset": -1},
        {"action": "Has Spaces"},
        {"action": "x" * 65},
        {"entity_type": "user; drop table"},
        {"entity_id": "not-a-uuid"},
        {"actor_id": "not-a-uuid"},
        {"start_date": "2026-11-05", "end_date": "2026-11-01"},
        {"start_date": "yesterday"},
        {"unknown": "x"},
    ],
)
def test_bad_queries_are_rejected_before_the_database(client, fake, params):
    assert client.get(URL, params=params, headers=SUP).status_code == 422
    assert not rpc_calls(fake)


def test_a_database_refusal_becomes_403(client, fake):
    fake.rpc_result["audit_log_search"] = db_error("Supervisor access required", status=403, code="42501")
    assert client.get(URL, headers=SUP).status_code == 403


def test_a_database_validation_message_is_shown_as_422(client, fake):
    fake.rpc_result["audit_log_search"] = db_error("The limit must be between 1 and 200", code="22023")
    r = client.get(URL, headers=SUP)
    assert r.status_code == 422 and "limit" in r.json()["detail"]


def test_an_unexpected_database_error_is_not_leaked(client, fake):
    fake.rpc_result["audit_log_search"] = db_error("relation secret_table is broken", code="XX000")
    r = client.get(URL, headers=SUP)
    assert r.status_code == 500 and "secret_table" not in r.text


def test_the_action_list_has_plain_labels(client):
    r = client.get(URL + "/actions", headers=SUP)
    assert r.status_code == 200
    assert {item["action"]: item["label"] for item in r.json()} == ACTIONS
    assert all(label and label != action for action, label in ACTIONS.items())
    assert label_for("report.created") == "Report created"


def test_the_log_cannot_be_changed_through_the_api(client, fake):
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(URL, headers=SUP).status_code == 405
