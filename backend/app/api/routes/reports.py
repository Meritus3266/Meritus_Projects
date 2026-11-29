import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response

from app.core.config import Settings
from app.core.deps import get_app_settings, get_current_user, get_supabase
from app.core.supabase import PostgrestError, SupabaseClient
from app.schemas.auth import CurrentUser
from app.schemas.reports import (
    ReportCreate,
    ReportCreated,
    ReportItem,
    ReportListQuery,
    ReportPage,
    ReportSearch,
)
from app.services.reports import build_rpc_params

log = logging.getLogger(__name__)

router = APIRouter(prefix="/reports", tags=["reports"])

IdempotencyKey = Annotated[
    str,
    Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._:-]{8,128}$"),
]


@router.post("", response_model=ReportCreated, status_code=201)
async def create_report(
    payload: ReportCreate,
    response: Response,
    idempotency_key: IdempotencyKey,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    """Create a report. The agent is always the signed in user, never a request field."""
    rows = await sb.service_rpc(
        "create_report_atomic",
        {
            "p_agent_id": str(user.id),
            "p_category_id": str(payload.category_id),
            "p_phone": payload.customer_phone,
            "p_description": payload.original_description,
            "p_idempotency_key": idempotency_key,
        },
    )
    if not rows:
        raise HTTPException(status_code=500, detail="Internal server error")
    row = rows[0]
    if row["duplicate"]:
        response.status_code = 200
    return ReportCreated(
        id=row["report_id"],
        status=row["report_status"],
        created_at=row["report_created_at"],
        analysis_status=row["analysis_status"],
        duplicate=row["duplicate"],
    )


async def _visible_reports(
    sb: SupabaseClient,
    settings: Settings,
    user: CurrentUser,
    filters: ReportListQuery,
    report_id: UUID | None = None,
) -> list[dict]:
    # Called with the user's own token so database rules decide what is visible.
    rows = await sb.user_rpc(
        user.token,
        "get_visible_reports",
        build_rpc_params(filters, settings.app_timezone, report_id),
    )
    return await _with_analysis_status(sb, user, rows)


async def _with_analysis_status(sb: SupabaseClient, user: CurrentUser, rows: list[dict]) -> list[dict]:
    """Add the latest analysis status to each visible report (one extra call per page).

    The database function repeats the visibility rule, so a user only ever gets the status of
    reports they may see. If that function is missing or refuses, the list still works and the
    status is left empty rather than breaking the whole screen.
    """
    if not rows:
        return rows
    try:
        found = await sb.user_rpc(
            user.token,
            "report_analysis_statuses",
            {"p_report_ids": [str(row["id"]) for row in rows]},
        )
    except PostgrestError as exc:
        if exc.status == 401:
            raise  # an expired token is still an expired token
        log.warning("could not load analysis statuses: %s", exc)
        found = []
    by_report = {str(item["report_id"]): item["analysis_status"] for item in found}
    return [{**row, "analysis_status": by_report.get(str(row["id"]))} for row in rows]


def _page(rows: list[dict], filters: ReportListQuery) -> ReportPage:
    total = int(rows[0]["total_count"]) if rows else 0
    items = [{k: v for k, v in row.items() if k != "total_count"} for row in rows]
    return ReportPage(items=items, total=total, limit=filters.limit, offset=filters.offset)


@router.get("", response_model=ReportPage)
async def list_reports(
    filters: Annotated[ReportListQuery, Query()],
    user: Annotated[CurrentUser, Depends(get_current_user)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    rows = await _visible_reports(sb, settings, user, filters)
    return _page(rows, filters)


@router.post("/search", response_model=ReportPage)
async def search_reports(
    filters: ReportSearch,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    """Free text and phone search. Uses a request body so customer data stays out of URLs and logs."""
    rows = await _visible_reports(sb, settings, user, filters)
    return _page(rows, filters)


@router.get("/{report_id}", response_model=ReportItem)
async def get_report(
    report_id: UUID,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    rows = await _visible_reports(sb, settings, user, ReportListQuery(limit=1), report_id)
    if not rows:
        # Same answer for "missing" and "not yours", so ids cannot be probed.
        raise HTTPException(status_code=404, detail="Report not found")
    return {k: v for k, v in rows[0].items() if k != "total_count"}
