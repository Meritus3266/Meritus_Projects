"""POST /api/v1/analytics/reports/{id}/reanalyze, tested offline with a stand in database."""

import pytest

from app.core.ratelimit import SlidingWindowLimiter
from tests.conftest import auth
from tests.fakes import REPORT_ID, SUPERVISOR_ID, db_error

SUP = auth("supervisor-token")
URL = f"/api/v1/analytics/reports/{REPORT_ID}/reanalyze"
ANALYSIS_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"


def queued(already=False):
    return [{"out_analysis_id": ANALYSIS_ID, "out_status": "pending", "out_already_queued": already}]


def rpc_calls(fake):
    return [c for c in fake.calls if c[0] == "service_rpc"]


def test_a_supervisor_queues_a_reanalysis(client, fake):
    fake.rpc_result["request_reanalysis"] = queued()
    r = client.post(URL, headers=SUP)
    assert r.status_code == 202
    assert r.json() == {
        "report_id": REPORT_ID,
        "analysis_id": ANALYSIS_ID,
        "analysis_status": "pending",
        "already_queued": False,
    }
    # The actor is the signed in supervisor, taken from the token, never from the request.
    assert rpc_calls(fake) == [
        ("service_rpc", "request_reanalysis", {"p_actor_id": SUPERVISOR_ID, "p_report_id": REPORT_ID})
    ]


def test_a_second_request_reports_the_existing_job(client, fake):
    fake.rpc_result["request_reanalysis"] = queued(already=True)
    r = client.post(URL, headers=SUP)
    assert r.status_code == 202 and r.json()["already_queued"] is True


@pytest.mark.parametrize("token", ["agent-token", "other-token", "disabled-token"])
def test_agents_and_disabled_accounts_are_refused(client, fake, token):
    assert client.post(URL, headers=auth(token)).status_code == 403
    assert not rpc_calls(fake)


def test_a_request_without_a_token_is_refused(client, fake):
    assert client.post(URL).status_code == 401
    assert not rpc_calls(fake)


def test_the_report_id_must_be_a_uuid(client, fake):
    r = client.post("/api/v1/analytics/reports/not-a-uuid/reanalyze", headers=SUP)
    assert r.status_code == 422 and not rpc_calls(fake)


def test_a_body_cannot_change_who_asks(client, fake):
    fake.rpc_result["request_reanalysis"] = queued()
    client.post(URL, json={"p_actor_id": "someone-else", "actor_id": "someone-else"}, headers=SUP)
    assert rpc_calls(fake)[0][2]["p_actor_id"] == SUPERVISOR_ID


@pytest.mark.parametrize(
    "message, status",
    [
        ("REPORT_NOT_FOUND", 404),
        ("REPORT_NOT_ELIGIBLE", 409),
        ("ACTOR_NOT_SUPERVISOR", 403),
    ],
)
def test_database_answers_become_clear_api_answers(client, fake, message, status):
    fake.rpc_result["request_reanalysis"] = db_error(message)
    r = client.post(URL, headers=SUP)
    assert r.status_code == status
    assert message not in r.text            # the raw database code is never shown


def test_an_unexpected_database_error_is_not_leaked(client, fake):
    fake.rpc_result["request_reanalysis"] = db_error("duplicate key value violates something secret", code="23505")
    r = client.post(URL, headers=SUP)
    assert r.status_code == 500 and "secret" not in r.text


def test_requests_are_rate_limited_per_supervisor(client, fake):
    fake.rpc_result["request_reanalysis"] = queued()
    client.app.state.reanalysis_limiter = SlidingWindowLimiter(limit=2)
    assert client.post(URL, headers=SUP).status_code == 202
    assert client.post(URL, headers=SUP).status_code == 202
    blocked = client.post(URL, headers=SUP)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
    assert len(rpc_calls(fake)) == 2        # the blocked request never reached the database


def test_the_limit_is_configurable(settings):
    from app.factory import create_app

    custom = settings.model_copy(update={"reanalysis_requests_per_minute": 3})
    assert create_app(custom).state.reanalysis_limiter.limit == 3
