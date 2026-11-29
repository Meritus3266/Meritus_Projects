"""Thin HTTP client for Supabase Auth and the PostgREST data API.

Two kinds of calls exist and they are kept apart on purpose:

* user calls carry the signed in user's own token, so database Row Level
  Security and the database functions apply to that user;
* service calls use the service role key and are used only for the narrow
  write operations the backend performs on the user's behalf.
"""

import logging
from typing import Any

import httpx

from app.core.config import Settings

log = logging.getLogger("app.supabase")


class UpstreamUnavailable(Exception):
    """Supabase could not be reached or answered with a server error."""


class AuthAdminError(Exception):
    """Supabase Auth refused a user operation (for example, the email already exists)."""

    def __init__(self, status: int, code: str | None, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class PostgrestError(Exception):
    def __init__(self, status: int, code: str | None, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class SupabaseClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self._s = settings
        self._http = http

    def _user_headers(self, token: str) -> dict[str, str]:
        return {
            "apikey": self._s.supabase_anon_key,
            "Authorization": f"Bearer {token}",
        }

    def _service_headers(self) -> dict[str, str]:
        key = self._s.supabase_service_role_key
        headers = {"apikey": key}
        # Legacy service role keys are JWTs and are also sent as a bearer token.
        # New style secret keys (sb_secret_...) are sent in the apikey header only.
        if key.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {key}"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        params: dict | None = None,
        json: dict | None = None,
    ) -> httpx.Response:
        try:
            return await self._http.request(
                method,
                f"{self._s.base_url}{path}",
                headers=headers,
                params=params,
                json=json,
            )
        except httpx.HTTPError as exc:
            log.error("Supabase request failed: %s", type(exc).__name__)
            raise UpstreamUnavailable() from exc

    @staticmethod
    def _raise_for_postgrest(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        if response.status_code >= 500:
            log.error("Supabase returned HTTP %s", response.status_code)
            raise UpstreamUnavailable()
        try:
            body = response.json()
        except ValueError:
            body = {}
        raise PostgrestError(
            status=response.status_code,
            code=body.get("code"),
            message=str(body.get("message") or ""),
        )

    async def auth_user(self, token: str) -> dict | None:
        """Ask Supabase Auth who owns this token. None means not valid."""
        response = await self._request(
            "GET", "/auth/v1/user", headers=self._user_headers(token)
        )
        if response.status_code == 200:
            return response.json()
        if response.status_code >= 500:
            raise UpstreamUnavailable()
        return None

    async def user_select(self, token: str, table: str, params: dict) -> list[dict]:
        response = await self._request(
            "GET", f"/rest/v1/{table}", headers=self._user_headers(token), params=params
        )
        self._raise_for_postgrest(response)
        return response.json()

    async def user_rpc(self, token: str, function: str, body: dict) -> list[dict]:
        response = await self._request(
            "POST",
            f"/rest/v1/rpc/{function}",
            headers=self._user_headers(token),
            json=body,
        )
        self._raise_for_postgrest(response)
        return response.json()

    async def service_rpc(self, function: str, body: dict) -> Any:
        """Returns a list of rows for table functions, or a plain value for scalar ones."""
        response = await self._request(
            "POST",
            f"/rest/v1/rpc/{function}",
            headers=self._service_headers(),
            json=body,
        )
        self._raise_for_postgrest(response)
        return response.json()

    @staticmethod
    def _raise_for_auth(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        if response.status_code >= 500:
            log.error("Supabase Auth returned HTTP %s", response.status_code)
            raise UpstreamUnavailable()
        try:
            body = response.json()
        except ValueError:
            body = {}
        code = body.get("error_code")
        if code is None and isinstance(body.get("code"), str):
            code = body["code"]
        message = str(body.get("msg") or body.get("message") or body.get("error_description") or "")
        raise AuthAdminError(status=response.status_code, code=code, message=message)

    async def admin_create_user(self, email: str, password: str) -> dict:
        """Create a confirmed Auth user. Needs the service role key."""
        response = await self._request(
            "POST",
            "/auth/v1/admin/users",
            headers=self._service_headers(),
            json={"email": email, "password": password, "email_confirm": True},
        )
        self._raise_for_auth(response)
        return response.json()

    async def admin_update_user(self, user_id: str, fields: dict) -> dict:
        """Change an Auth user, for example the password or the sign in ban."""
        response = await self._request(
            "PUT",
            f"/auth/v1/admin/users/{user_id}",
            headers=self._service_headers(),
            json=fields,
        )
        self._raise_for_auth(response)
        return response.json()

    async def admin_delete_user(self, user_id: str) -> None:
        response = await self._request(
            "DELETE", f"/auth/v1/admin/users/{user_id}", headers=self._service_headers()
        )
        self._raise_for_auth(response)

    async def change_own_password(self, token: str, new_password: str) -> None:
        """A user changing their own password with their own token."""
        response = await self._request(
            "PUT",
            "/auth/v1/user",
            headers=self._user_headers(token),
            json={"password": new_password},
        )
        self._raise_for_auth(response)
