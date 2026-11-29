from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.core.deps import get_current_user, get_current_user_allow_pending, get_supabase
from app.core.supabase import SupabaseClient
from app.schemas.auth import CurrentUser, Profile
from app.schemas.reports import CategoryOut
from app.schemas.users import PasswordChange

router = APIRouter(tags=["session"])


@router.get("/me", response_model=Profile)
async def me(user: Annotated[CurrentUser, Depends(get_current_user_allow_pending)]):
    """Who am I. Also tells the app whether a password change is still required."""
    return user


@router.post("/me/password", status_code=204, response_class=Response)
async def change_my_password(
    payload: PasswordChange,
    user: Annotated[CurrentUser, Depends(get_current_user_allow_pending)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    """Choose your own password. Clears the temporary password requirement."""
    await sb.change_own_password(user.token, payload.new_password)
    await sb.service_rpc("clear_must_change_password", {"p_user_id": str(user.id)})
    return Response(status_code=204)


@router.get("/categories", response_model=list[CategoryOut])
async def categories(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    rows = await sb.user_select(
        user.token,
        "report_categories",
        {"select": "id,name", "is_active": "eq.true", "order": "name.asc"},
    )
    return rows
