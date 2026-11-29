"""Supervisor analytics. Every figure is calculated by the database, never by an AI model."""

import math
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.core.config import Settings
from app.core.deps import get_app_settings, get_supabase, require_supervisor
from app.core.supabase import SupabaseClient
from app.schemas.analytics import (
    AgentRow,
    BreakdownResponse,
    CategoryRow,
    Change,
    ComparisonWindow,
    Counts,
    OverviewResponse,
    PeriodInfo,
    PeriodQuery,
    QueueItem,
    QueueQuery,
    QueueResponse,
    ReanalysisResponse,
    SeriesPoint,
    TimeseriesQuery,
    TimeseriesResponse,
)
from app.schemas.auth import CurrentUser
from app.services.periods import Period, day_bounds, resolve_period

router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[Depends(require_supervisor)])

COUNT_FIELDS = (
    "total_reports",
    "feedback_reports",
    "positive",
    "negative",
    "neutral",
    "pending",
    "failed",
    "review_flagged",
)


def get_now() -> datetime:
    """The current moment. Tests replace this to control the clock."""
    return datetime.now(timezone.utc)


def _counts(row: dict) -> Counts:
    values = {name: int(row[name]) for name in COUNT_FIELDS}
    values["classified_feedback"] = values["positive"] + values["negative"] + values["neutral"]
    return Counts(**values)


def _change(current: Counts, previous: Counts) -> dict[str, Change]:
    result = {}
    for name in (*COUNT_FIELDS, "classified_feedback"):
        now_value, before = getattr(current, name), getattr(previous, name)
        percent = None if before == 0 else round((now_value - before) / before * 100, 1)
        result[name] = Change(absolute=now_value - before, percent=percent)
    return result


def _resolve(query: PeriodQuery, settings: Settings, now: datetime) -> tuple[Period, ZoneInfo]:
    tz = ZoneInfo(settings.app_timezone)
    anchor = query.anchor or now.astimezone(tz).date()
    return resolve_period(query.period, anchor, tz, now), tz


def _info(period: Period, settings: Settings) -> PeriodInfo:
    return PeriodInfo(
        kind=period.kind,
        start_date=period.start_date,
        end_date=period.end_date,
        timezone=settings.app_timezone,
        in_progress=period.in_progress,
        as_of=period.as_of,
    )


def _window(start: datetime, end: datetime) -> dict:
    return {"p_start": start.isoformat(), "p_end": end.isoformat()}


async def _one(sb: SupabaseClient, user: CurrentUser, function: str, body: dict) -> dict:
    rows = await sb.user_rpc(user.token, function, body)
    return rows[0]


@router.get("/overview", response_model=OverviewResponse)
async def overview(
    query: Annotated[PeriodQuery, Query()],
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    now: Annotated[datetime, Depends(get_now)],
):
    period, _ = _resolve(query, settings, now)
    current = _counts(await _one(sb, user, "analytics_overview", _window(period.start, period.full_end)))
    previous = _counts(
        await _one(sb, user, "analytics_overview", _window(period.compare_start, period.compare_end))
    )
    return OverviewResponse(
        period=_info(period, settings),
        current=current,
        previous=ComparisonWindow(start=period.compare_start, end=period.compare_end, counts=previous),
        change=_change(current, previous),
    )


@router.get("/breakdown", response_model=BreakdownResponse)
async def breakdown(
    query: Annotated[PeriodQuery, Query()],
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    now: Annotated[datetime, Depends(get_now)],
):
    period, _ = _resolve(query, settings, now)
    window = _window(period.start, period.full_end)
    categories = await sb.user_rpc(user.token, "analytics_by_category", window)
    agents = await sb.user_rpc(user.token, "analytics_by_agent", window)
    return BreakdownResponse(
        period=_info(period, settings),
        by_category=[CategoryRow(**row) for row in categories],
        by_agent=[AgentRow(**row) for row in agents],
    )


@router.get("/timeseries", response_model=TimeseriesResponse)
async def timeseries(
    query: Annotated[TimeseriesQuery, Query()],
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    start, end = day_bounds(query.start_date, query.end_date, ZoneInfo(settings.app_timezone))
    rows = await sb.user_rpc(
        user.token,
        "analytics_timeseries",
        {**_window(start, end), "p_bucket": query.bucket, "p_tz": settings.app_timezone},
    )
    return TimeseriesResponse(
        timezone=settings.app_timezone,
        bucket=query.bucket,
        start_date=query.start_date,
        end_date=query.end_date,
        points=[SeriesPoint(**row) for row in rows],
    )


@router.get("/queue", response_model=QueueResponse)
async def queue(
    query: Annotated[QueueQuery, Query()],
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
):
    """Feedback needing attention: flagged for review, failed analysis, or still waiting."""
    tz = ZoneInfo(settings.app_timezone)
    body: dict = {"p_status": query.status, "p_limit": query.limit, "p_offset": query.offset}
    if query.start_date:
        body["p_start"] = day_bounds(query.start_date, query.start_date, tz)[0].isoformat()
    if query.end_date:
        body["p_end"] = day_bounds(query.end_date, query.end_date, tz)[1].isoformat()
    rows = await sb.user_rpc(user.token, "analytics_queue", body)
    items = [
        QueueItem(
            analysis_id=row["q_analysis_id"],
            report_id=row["q_report_id"],
            agent_id=row["q_agent_id"],
            agent_name=row["q_agent_name"],
            category=row["q_category_name"],
            customer_phone_masked=row["q_phone_masked"],
            original_description=row["q_description"],
            analysis_status=row["q_status"],
            sentiment=row["q_sentiment"],
            confidence=None if row["q_confidence"] is None else float(row["q_confidence"]),
            review_required=row["q_review_required"],
            attempts=row["q_attempts"],
            last_error=row["q_last_error"],
            submitted_at=row["q_created_at"],
        )
        for row in rows
    ]
    total = int(rows[0]["q_total"]) if rows else 0
    return QueueResponse(items=items, total=total, limit=query.limit, offset=query.offset)


@router.post("/reports/{report_id}/reanalyze", response_model=ReanalysisResponse, status_code=202)
async def reanalyze(
    report_id: UUID,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
):
    """Ask for a Customer Feedback report to be analysed again.

    A new pending job is queued and the sentiment worker handles it. Until it finishes the
    report counts as pending, and earlier results are kept as history. If a job for this
    report is already waiting, no second one is created and already_queued is true.
    """
    wait = request.app.state.reanalysis_limiter.check(str(user.id))
    if wait is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many reanalysis requests in a short time. Please wait a moment and try again.",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )
    rows = await sb.service_rpc(
        "request_reanalysis", {"p_actor_id": str(user.id), "p_report_id": str(report_id)}
    )
    row = rows[0]
    return ReanalysisResponse(
        report_id=report_id,
        analysis_id=row["out_analysis_id"],
        analysis_status=row["out_status"],
        already_queued=row["out_already_queued"],
    )
