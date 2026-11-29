from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.core.supabase import SupabaseClient
from app.schemas.auth import CurrentUser

_bearer = HTTPBearer(auto_error=False)

PASSWORD_CHANGE_REQUIRED = "Password change required before using the system"


def get_supabase(request: Request) -> SupabaseClient:
    return request.app.state.sb


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


async def get_current_user_allow_pending(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
) -> CurrentUser:
    """Verify the token with Supabase Auth, then require an active profile.

    Used only by the two endpoints a user with a temporary password may call
    (read their own profile, set a new password). Everything else uses
    get_current_user, which also refuses a pending password change.

    The profile is read with the user's own token, so database policies decide
    whether it is visible at all. A disabled account sees no profile row and is
    refused here as well as inside every database function.
    """
    if credentials is None or not credentials.credentials:
        raise _unauthorized()

    token = credentials.credentials
    auth_user = await sb.auth_user(token)
    if not auth_user or not auth_user.get("id"):
        raise _unauthorized("Invalid or expired token")

    rows = await sb.user_select(
        token,
        "profiles",
        {
            "select": "id,full_name,email,role,status,must_change_password",
            "id": f"eq.{auth_user['id']}",
        },
    )
    if not rows or rows[0].get("status") != "active":
        raise HTTPException(status_code=403, detail="Account is not active")

    return CurrentUser(**rows[0], token=token)


async def get_current_user(
    user: Annotated[CurrentUser, Depends(get_current_user_allow_pending)],
) -> CurrentUser:
    if user.must_change_password:
        raise HTTPException(status_code=403, detail=PASSWORD_CHANGE_REQUIRED)
    return user


async def require_supervisor(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    if user.role != "supervisor":
        raise HTTPException(status_code=403, detail="Supervisor access required")
    return user
