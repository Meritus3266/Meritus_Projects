"""Reading the audit log. Supervisors only, read only, newest entries first."""

from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings
from app.core.deps import get_app_settings, get_supabase, require_supervisor
from app.core.supabase import SupabaseClient
from app.schemas.audit import AuditActionInfo, AuditEntry, AuditQuery, AuditResponse
from app.schemas.auth import CurrentUser
from app.services.audit import ACTIONS, label_for
from app.services.periods import day_bounds

router = APIRouter(prefix="/audit-logs", tags=["audit"], dependencies=[Depends(require_supervisor)])


@router.get("", response_model=AuditResponse)
async def list_audit_logs(
    query: Annotated[AuditQuery, Query()],
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    """Audit entries, newest first. Dates are calendar days in Africa/Lagos, end day included."""
    tz = ZoneInfo(settings.app_timezone)
    body: dict = {"p_limit": query.limit, "p_offset": query.offset}
    if query.action:
        body["p_action"] = query.action
    if query.entity_type:
        body["p_entity_type"] = query.entity_type
    if query.entity_id:
        body["p_entity_id"] = str(query.entity_id)
    if query.actor_id:
        body["p_actor_id"] = str(query.actor_id)
    if query.start_date:
        body["p_start"] = day_bounds(query.start_date, query.start_date, tz)[0].isoformat()
    if query.end_date:
        body["p_end"] = day_bounds(query.end_date, query.end_date, tz)[1].isoformat()

    rows = await sb.user_rpc(user.token, "audit_log_search", body)
    items = [
        AuditEntry(
            id=row["a_id"],
            created_at=row["a_created_at"],
            actor_id=row["a_actor_id"],
            actor_name=row["a_actor_name"],
            action=row["a_action"],
            action_label=label_for(row["a_action"]),
            entity_type=row["a_entity_type"],
            entity_id=row["a_entity_id"],
            entity_name=row["a_entity_name"],
            metadata=row["a_metadata"] or {},
        )
        for row in rows
    ]
    total = int(rows[0]["a_total"]) if rows else 0
    return AuditResponse(items=items, total=total, limit=query.limit, offset=query.offset)


@router.get("/actions", response_model=list[AuditActionInfo])
async def audit_actions():
    """The actions the system records, with plain labels, for the filter on the screen."""
    return [AuditActionInfo(action=action, label=label) for action, label in ACTIONS.items()]
