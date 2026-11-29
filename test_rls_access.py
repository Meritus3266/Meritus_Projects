"""
Access control and search tests for the contact reporting database.

Run against the DEV Supabase project only, after 001, 002 (v4) and 003_test_seed.sql.

Setup:
    pip install pytest requests python-dotenv
    Create a file named .env next to this file containing:
        SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
        SUPABASE_ANON_KEY=your publishable (anon) key
        TEST_PASSWORD=the password you gave the four test users
    Then run: pytest -v test_rls_access.py

If your test users have different passwords, edit the USERS dictionary below.
Never put the service role key in this file or in these environment variables.
"""

import os
import re

import pytest
import requests
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
ANON_KEY = os.environ["SUPABASE_ANON_KEY"]
PASSWORD = os.environ["TEST_PASSWORD"]

USERS = {
    "supervisor": ("supervisor@example.com", PASSWORD),
    "agent_a": ("agent.a@example.com", PASSWORD),
    "agent_b": ("agent.b@example.com", PASSWORD),
    "disabled": ("disabled@example.com", PASSWORD),
}

MASKED_PHONE = re.compile(r"^\d{4}\*{3}\d{4}$")
RAW_PHONE = re.compile(r"\d{11}")


def sign_in(email, password):
    r = requests.post(
        f"{SUPABASE_URL}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": ANON_KEY},
        json={"email": email, "password": password},
        timeout=30,
    )
    assert r.status_code == 200, f"Sign in failed for {email}: {r.text}"
    body = r.json()
    return {"token": body["access_token"], "id": body["user"]["id"]}


def headers(token=None):
    h = {"apikey": ANON_KEY, "Content-Type": "application/json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def rest_get(token, path, params=None):
    return requests.get(
        f"{SUPABASE_URL}/rest/v1/{path}",
        headers=headers(token),
        params=params,
        timeout=30,
    )


def rest_post(token, path, payload):
    return requests.post(
        f"{SUPABASE_URL}/rest/v1/{path}",
        headers=headers(token),
        json=payload,
        timeout=30,
    )


def visible(token, **params):
    """Call get_visible_reports with the caller's own token."""
    body = {f"p_{k}": v for k, v in params.items()}
    return rest_post(token, "rpc/get_visible_reports", body)


@pytest.fixture(scope="session")
def sessions():
    return {name: sign_in(*creds) for name, creds in USERS.items()}


@pytest.fixture(scope="session")
def tok(sessions):
    return {name: s["token"] for name, s in sessions.items()}


@pytest.fixture(scope="session")
def ids(sessions):
    return {name: s["id"] for name, s in sessions.items()}


# ---------------------------------------------------------------------------
# Direct table access
# ---------------------------------------------------------------------------

def test_anonymous_cannot_read_reports():
    r = rest_get(None, "reports", {"select": "id"})
    assert r.status_code in (401, 403)


def test_agent_sees_only_own_reports(tok, ids):
    r = rest_get(tok["agent_a"], "reports", {"select": "id,agent_id"})
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 3
    assert all(row["agent_id"] == ids["agent_a"] for row in rows)


def test_agent_cannot_read_other_agents_report_by_id(tok):
    b_rows = rest_get(tok["agent_b"], "reports", {"select": "id"}).json()
    assert b_rows, "Agent B should have seeded reports"
    target = b_rows[0]["id"]
    r = rest_get(tok["agent_a"], "reports", {"select": "id", "id": f"eq.{target}"})
    assert r.status_code == 200
    assert r.json() == []


def test_agent_cannot_select_customer_phone_column(tok):
    r = rest_get(tok["agent_a"], "reports", {"select": "customer_phone"})
    assert r.status_code in (401, 403)


def test_select_star_is_denied(tok):
    r = rest_get(tok["agent_a"], "reports", {"select": "*"})
    assert r.status_code in (401, 403)


def test_agent_cannot_insert_report_directly(tok, ids):
    r = rest_post(
        tok["agent_a"],
        "reports",
        {
            "agent_id": ids["agent_a"],
            "customer_phone": "08031234567",
            "original_description": "direct insert attempt",
        },
    )
    assert r.status_code in (401, 403)


def test_agent_cannot_change_own_role(tok, ids):
    r = requests.patch(
        f"{SUPABASE_URL}/rest/v1/profiles",
        headers=headers(tok["agent_a"]),
        params={"id": f"eq.{ids['agent_a']}"},
        json={"role": "supervisor"},
        timeout=30,
    )
    assert r.status_code in (401, 403)


def test_agent_cannot_read_audit_logs(tok):
    r = rest_get(tok["agent_a"], "audit_logs", {"select": "id"})
    assert r.status_code == 200
    assert r.json() == []


def test_supervisor_sees_all_reports(tok, ids):
    r = rest_get(tok["supervisor"], "reports", {"select": "id,agent_id"})
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) >= 5
    owners = {row["agent_id"] for row in rows}
    assert ids["agent_a"] in owners and ids["agent_b"] in owners


def test_supervisor_cannot_select_customer_phone_directly(tok):
    r = rest_get(tok["supervisor"], "reports", {"select": "customer_phone"})
    assert r.status_code in (401, 403)


# ---------------------------------------------------------------------------
# Disabled account
# ---------------------------------------------------------------------------

def test_disabled_user_reads_nothing(tok):
    for table in ("reports", "profiles", "report_categories", "report_analysis"):
        r = rest_get(tok["disabled"], table, {"select": "id"})
        assert r.status_code == 200, table
        assert r.json() == [], table


def test_disabled_user_blocked_from_rpc(tok):
    r = visible(tok["disabled"])
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# get_visible_reports: access rules and masking
# ---------------------------------------------------------------------------

def test_rpc_anonymous_denied():
    r = visible(None)
    assert r.status_code in (401, 403)


def test_rpc_agent_gets_only_own_masked_rows(tok, ids):
    r = visible(tok["agent_a"])
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 3
    assert all(row["agent_id"] == ids["agent_a"] for row in rows)
    assert all(MASKED_PHONE.match(row["customer_phone_masked"]) for row in rows)
    assert not RAW_PHONE.search(r.text), "A raw 11 digit phone number leaked"
    assert rows[0]["total_count"] == 3


def test_rpc_agent_cannot_filter_by_agent(tok, ids):
    r = visible(tok["agent_a"], agent_id=ids["agent_b"])
    assert r.status_code == 403


def test_rpc_supervisor_sees_all_and_masked(tok):
    r = visible(tok["supervisor"])
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) >= 5
    assert all(MASKED_PHONE.match(row["customer_phone_masked"]) for row in rows)
    assert not RAW_PHONE.search(r.text)


def test_rpc_supervisor_can_filter_by_agent(tok, ids):
    r = visible(tok["supervisor"], agent_id=ids["agent_b"])
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 2
    assert all(row["agent_id"] == ids["agent_b"] for row in rows)


def test_rpc_agent_cannot_find_other_agents_phone(tok):
    r = visible(tok["agent_a"], phone_query="08099998888")
    assert r.status_code == 200
    assert r.json() == []


def test_rpc_phone_search_requires_eleven_digits(tok):
    r = visible(tok["agent_a"], phone_query="0803123")
    assert r.status_code == 400


def test_rpc_phone_search_normalizes_spaces(tok):
    r = visible(tok["agent_a"], phone_query="0803 123 4567")
    assert r.status_code == 200
    assert len(r.json()) == 2


def test_rpc_single_report_lookup(tok):
    mine = visible(tok["agent_a"]).json()[0]["id"]
    ok = visible(tok["agent_a"], report_id=mine)
    assert ok.status_code == 200 and len(ok.json()) == 1
    theirs = visible(tok["agent_b"]).json()[0]["id"]
    hidden = visible(tok["agent_a"], report_id=theirs)
    assert hidden.status_code == 200 and hidden.json() == []


def test_rpc_limit_validation(tok):
    assert visible(tok["agent_a"], limit=0).status_code == 400
    assert visible(tok["agent_a"], limit=201).status_code == 400
    assert visible(tok["agent_a"], offset=-1).status_code == 400


def test_rpc_sentiment_filter(tok):
    r = visible(tok["supervisor"], sentiment="Positive")
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 1
    assert rows[0]["sentiment"] == "Positive"


# ---------------------------------------------------------------------------
# get_visible_reports: keyword search escaping
# ---------------------------------------------------------------------------

def descriptions(response):
    assert response.status_code == 200, response.text
    return [row["original_description"] for row in response.json()]


def test_search_percent_is_literal(tok):
    found = descriptions(visible(tok["supervisor"], search="50%"))
    assert found == ["Customer was 50% happy with the service"]


def test_search_underscore_is_literal(tok):
    found = descriptions(visible(tok["supervisor"], search="a_b"))
    assert found == ["Refund code a_b was mentioned on the call"]


def test_search_backslash_is_literal_and_does_not_error(tok):
    found = descriptions(visible(tok["supervisor"], search="\\"))
    assert len(found) == 1
    assert "\\" in found[0]


def test_search_trims_surrounding_spaces(tok):
    plain = descriptions(visible(tok["supervisor"], search="50%"))
    padded = descriptions(visible(tok["supervisor"], search="   50%   "))
    assert padded == plain


def test_search_empty_and_blank_mean_no_filter(tok):
    everything = descriptions(visible(tok["supervisor"]))
    assert descriptions(visible(tok["supervisor"], search="")) == everything
    assert descriptions(visible(tok["supervisor"], search="   ")) == everything


def test_search_is_case_insensitive(tok):
    found = descriptions(visible(tok["supervisor"], search="REFUND CODE"))
    assert len(found) == 1


def test_search_too_long_is_rejected(tok):
    r = visible(tok["supervisor"], search="x" * 201)
    assert r.status_code == 400
