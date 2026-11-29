"""An in memory stand in for SupabaseClient so API logic can be tested offline."""

from app.core.supabase import PostgrestError, UpstreamUnavailable

AGENT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_ID = "22222222-2222-2222-2222-222222222222"
SUPERVISOR_ID = "33333333-3333-3333-3333-333333333333"
DISABLED_ID = "44444444-4444-4444-4444-444444444444"
CATEGORY_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
REPORT_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


def profile(user_id, role="agent", status="active", name="Test User"):
    return {
        "id": user_id,
        "full_name": name,
        "email": f"{name.lower().replace(' ', '.')}@example.com",
        "role": role,
        "status": status,
    }


class FakeSupabase:
    def __init__(self):
        self.tokens = {
            "agent-token": {"id": AGENT_ID, "email": "agent@example.com"},
            "other-token": {"id": OTHER_ID, "email": "other@example.com"},
            "supervisor-token": {"id": SUPERVISOR_ID, "email": "sup@example.com"},
            "disabled-token": {"id": DISABLED_ID, "email": "off@example.com"},
        }
        self.profiles = {
            AGENT_ID: profile(AGENT_ID, name="Agent A"),
            OTHER_ID: profile(OTHER_ID, name="Agent B"),
            SUPERVISOR_ID: profile(SUPERVISOR_ID, role="supervisor", name="Sup"),
            DISABLED_ID: profile(DISABLED_ID, status="disabled", name="Off"),
        }
        self.categories = [{"id": CATEGORY_ID, "name": "Customer Feedback"}]
        self.calls: list[tuple] = []
        self.unavailable = False
        self.rpc_result: dict[str, object] = {}

    async def auth_user(self, token):
        self.calls.append(("auth_user", token))
        if self.unavailable:
            raise UpstreamUnavailable()
        return self.tokens.get(token)

    async def user_select(self, token, table, params):
        self.calls.append(("user_select", token, table, params))
        if table == "profiles":
            user_id = params["id"].removeprefix("eq.")
            row = self.profiles.get(user_id)
            # Row Level Security: a disabled account cannot see its own profile.
            if row and row["status"] == "active":
                return [row]
            return []
        if table == "report_categories":
            return self.categories
        raise AssertionError(f"unexpected table {table}")

    async def user_rpc(self, token, function, body):
        self.calls.append(("user_rpc", token, function, body))
        return self._result(function)

    async def service_rpc(self, function, body):
        self.calls.append(("service_rpc", function, body))
        return self._result(function)

    def _result(self, function):
        result = self.rpc_result.get(function, [])
        if isinstance(result, Exception):
            raise result
        return result

    def last(self, kind):
        return [c for c in self.calls if c[0] == kind][-1]

    def last_rpc(self, function):
        """The most recent user token call of one named database function."""
        return [c for c in self.calls if c[0] == "user_rpc" and c[2] == function][-1]



def created_row(duplicate=False, analysis_status="pending"):
    return [
        {
            "report_id": REPORT_ID,
            "report_status": "Logged",
            "report_created_at": "2026-11-02T08:30:00+00:00",
            "analysis_status": analysis_status,
            "duplicate": duplicate,
        }
    ]


def visible_row(**overrides):
    row = {
        "id": REPORT_ID,
        "agent_id": AGENT_ID,
        "category_id": CATEGORY_ID,
        "customer_phone_masked": "0803***4567",
        "original_description": "Great service",
        "status": "Logged",
        "created_at": "2026-11-02T08:30:00+00:00",
        "sentiment": "Positive",
        "total_count": 1,
    }
    row.update(overrides)
    return row


def db_error(message, status=400, code="P0001"):
    return PostgrestError(status=status, code=code, message=message)
