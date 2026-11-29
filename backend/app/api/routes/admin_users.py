"""User management for supervisors.

Accounts are created by a supervisor with an initial password that is shown once.
The new user can sign in and work straight away; they may change the password later
from their own profile. A password RESET is different: it still forces the user to
choose a new password before they can use anything.
"""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.deps import get_supabase, require_supervisor
from app.core.supabase import AuthAdminError, SupabaseClient, UpstreamUnavailable
from app.schemas.auth import CurrentUser
from app.schemas.users import (
    UserCreate,
    UserListQuery,
    UserOut,
    UserUpdate,
    UserUpdated,
    UserWithPassword,
)
from app.services.passwords import generate_temporary_password

log = logging.getLogger("app.admin_users")

router = APIRouter(prefix="/admin/users", tags=["admin"])

USER_FIELDS = "id,full_name,email,role,status,must_change_password,created_at"
SIGN_IN_BAN = "876000h"   # about 100 years; "none" lifts it


def _no_store(response: Response) -> None:
    # Responses that contain a temporary password must never be cached.
    response.headers["Cache-Control"] = "no-store"


@router.get("", response_model=list[UserOut])
async def list_users(
    query: Annotated[UserListQuery, Query()],
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    params = {"select": USER_FIELDS, "order": "full_name.asc", "limit": "500"}
    if query.role:
        params["role"] = f"eq.{query.role}"
    if query.status:
        params["status"] = f"eq.{query.status}"
    return await sb.user_select(user.token, "profiles", params)


@router.post("", response_model=UserWithPassword, status_code=201)
async def create_user(
    payload: UserCreate,
    response: Response,
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    """Create an account. The initial password is returned once, in this response only.

    The new user is not forced to change it (must_change_password stays false)."""
    _no_store(response)
    password = generate_temporary_password()

    created = await sb.admin_create_user(payload.email, password)
    user_id = created["id"]
    try:
        rows = await sb.service_rpc(
            "admin_create_profile",
            {
                "p_actor_id": str(user.id),
                "p_user_id": user_id,
                "p_full_name": payload.full_name,
                "p_email": payload.email,
                "p_role": payload.role,
            },
        )
    except Exception:
        # Do not leave a sign in without a profile behind.
        try:
            await sb.admin_delete_user(user_id)
        except (AuthAdminError, UpstreamUnavailable):
            log.error("Could not remove auth user %s after a failed profile creation", user_id)
        raise
    return UserWithPassword(user=UserOut(**rows[0]), temporary_password=password)


async def _target(sb: SupabaseClient, supervisor: CurrentUser, user_id: UUID) -> dict:
    rows = await sb.user_select(
        supervisor.token, "profiles", {"select": "id,status", "id": f"eq.{user_id}"}
    )
    if not rows:
        raise HTTPException(status_code=404, detail="User not found")
    return rows[0]


@router.patch("/{user_id}", response_model=UserUpdated)
async def update_user(
    user_id: UUID,
    payload: UserUpdate,
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    """Change a role, or switch an account on or off."""
    target = await _target(sb, user, user_id)
    re_enabling = payload.status == "active" and target["status"] == "disabled"

    # Lift the sign in ban BEFORE re-enabling, so a failure leaves the account
    # disabled in the system rather than enabled but unable to sign in.
    if re_enabling:
        await sb.admin_update_user(str(user_id), {"ban_duration": "none"})

    rows = await sb.service_rpc(
        "admin_update_user",
        {
            "p_actor_id": str(user.id),
            "p_user_id": str(user_id),
            "p_role": payload.role,
            "p_status": payload.status,
        },
    )

    warnings: list[str] = []
    if payload.status == "disabled" and target["status"] != "disabled":
        # The account is already disabled in the system. Blocking sign in as well is
        # an extra layer, so a failure here is reported but does not undo the change.
        try:
            await sb.admin_update_user(str(user_id), {"ban_duration": SIGN_IN_BAN})
        except (AuthAdminError, UpstreamUnavailable):
            log.error("Could not ban auth user %s after disabling the profile", user_id)
            warnings.append(
                "The account is disabled and cannot use the system, but signing in could "
                "not be blocked at the sign in service. Try disabling again."
            )
    return UserUpdated(user=UserOut(**rows[0]), warnings=warnings)


@router.post("/{user_id}/reset-password", response_model=UserWithPassword)
async def reset_password(
    user_id: UUID,
    response: Response,
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    """Give a user a new temporary password. They must choose their own at next sign in."""
    _no_store(response)
    password = generate_temporary_password()

    # Flag first: if setting the password then fails, the user is merely made to
    # change their password sooner, never left with a temporary password and no flag.
    rows = await sb.service_rpc(
        "admin_mark_password_reset",
        {"p_actor_id": str(user.id), "p_user_id": str(user_id)},
    )
    await sb.admin_update_user(str(user_id), {"password": password})
    return UserWithPassword(user=UserOut(**rows[0]), temporary_password=password)
