"""Runs an approved plan: works out the dates, calls the same database functions the
dashboard uses, and returns the exact figures. No AI is involved from here on."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.core.supabase import SupabaseClient
from app.services.assistant_plan import Plan, TimeSpec
from app.services.periods import day_bounds, resolve_period

COUNT_FIELDS = (
    "total_reports", "feedback_reports", "positive", "negative",
    "neutral", "pending", "failed", "review_flagged",
)
LIST_LIMIT = 20
MAX_DAYS = 400


class AssistantUserError(Exception):
    """Something the supervisor can fix by rephrasing. The message is safe to show."""


# ---------------------------------------------------------------- date wording

def fmt_date(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b} {d.year}"


def _fmt_short(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def fmt_range(a: date, b: date) -> str:
    if a == b:
        return fmt_date(a)
    if a.year == b.year:
        return f"{_fmt_short(a)} to {fmt_date(b)}"
    return f"{fmt_date(a)} to {fmt_date(b)}"


def _month_name(d: date) -> str:
    return f"{d:%B} {d.year}"


# ---------------------------------------------------------------- resolving time

@dataclass(frozen=True)
class ResolvedTime:
    kind: str
    start: datetime              # first instant of the period
    end: datetime                # first instant after it
    start_date: date
    end_date: date               # last day, inclusive
    label: str
    in_progress: bool
    compare_start: datetime
    compare_end: datetime
    compare_label: str


def _anchor(kind: str, offset: int, today: date) -> date:
    if kind == "day":
        return today + timedelta(days=offset)
    if kind == "week":
        return today + timedelta(days=7 * offset)
    index = today.year * 12 + (today.month - 1) + offset
    return date(index // 12, index % 12 + 1, 1)


def _calendar_label(kind: str, offset: int, start: date, end: date) -> str:
    if kind == "day":
        base = fmt_date(start)
        return {0: f"today ({base})", -1: f"yesterday ({base})"}.get(offset, base)
    if kind == "week":
        span = fmt_range(start, end)
        return {0: f"this week ({span})", -1: f"last week ({span})"}.get(offset, f"the week of {span}")
    name = _month_name(start)
    return {0: f"this month ({name})", -1: f"last month ({name})"}.get(offset, name)


def _compare_label(kind: str, in_progress: bool, start: datetime, end: datetime) -> str:
    span = fmt_range(start.date(), (end - timedelta(seconds=1)).date())
    if in_progress:
        return f"the same point in the previous {kind} ({span})"
    return f"the previous {kind} ({span})"


def resolve_time(spec: TimeSpec, tz: ZoneInfo, now: datetime) -> ResolvedTime:
    today = now.astimezone(tz).date()

    if spec.kind in ("day", "week", "month"):
        period = resolve_period(spec.kind, _anchor(spec.kind, spec.offset, today), tz, now)
        return ResolvedTime(
            kind=spec.kind,
            start=period.start,
            end=period.full_end,
            start_date=period.start_date,
            end_date=period.end_date,
            label=_calendar_label(spec.kind, spec.offset, period.start_date, period.end_date),
            in_progress=period.in_progress,
            compare_start=period.compare_start,
            compare_end=period.compare_end,
            compare_label=_compare_label(spec.kind, period.in_progress, period.compare_start, period.compare_end),
        )

    if spec.kind == "last_days":
        length = spec.days
        end_day = today
        start_day = today - timedelta(days=length - 1)
        label = f"the last {length} days ({fmt_range(start_day, end_day)})"
        in_progress = True
    else:  # explicit range
        start_day, end_day = spec.start, spec.end
        length = (end_day - start_day).days + 1
        if length > MAX_DAYS:
            raise AssistantUserError("That period is longer than 400 days. Please ask about a shorter one.")
        label = fmt_range(start_day, end_day)
        in_progress = False

    start, end = day_bounds(start_day, end_day, tz)
    prev_start_day = start_day - timedelta(days=length)
    prev_end_day = start_day - timedelta(days=1)
    c_start, c_end = day_bounds(prev_start_day, prev_end_day, tz)
    return ResolvedTime(
        kind=spec.kind,
        start=start,
        end=end,
        start_date=start_day,
        end_date=end_day,
        label=label,
        in_progress=in_progress,
        compare_start=c_start,
        compare_end=c_end,
        compare_label=f"the {length} days before that ({fmt_range(prev_start_day, prev_end_day)})",
    )


# ---------------------------------------------------------------- running the plan

@dataclass
class Result:
    outcome: str = "ok"                  # ok, agent_not_found, agent_ambiguous
    data: dict[str, Any] = field(default_factory=dict)
    drilldown: dict | None = None


def _window(start: datetime, end: datetime) -> dict:
    return {"p_start": start.isoformat(), "p_end": end.isoformat()}


def _counts(row: dict) -> dict:
    values = {name: int(row[name]) for name in COUNT_FIELDS}
    values["classified_feedback"] = values["positive"] + values["negative"] + values["neutral"]
    return values


def _change(current: dict, previous: dict) -> dict:
    result = {}
    for name in (*COUNT_FIELDS, "classified_feedback"):
        now_value, before = current[name], previous[name]
        percent = None if before == 0 else round((now_value - before) / before * 100, 1)
        result[name] = {"absolute": now_value - before, "percent": percent}
    return result


def _reports_link(resolved: ResolvedTime | None, **extra) -> dict:
    params = {k: v for k, v in extra.items() if v is not None}
    if resolved:
        params["start_date"] = resolved.start_date.isoformat()
        params["end_date"] = resolved.end_date.isoformat()
    return {"endpoint": "/api/v1/reports", "method": "GET", "params": params}


def _match_agents(rows: list[dict], wanted: str) -> list[dict]:
    wanted = wanted.lower().strip()
    exact = [r for r in rows if r["agent_name"].lower() == wanted]
    if exact:
        return exact
    parts = wanted.split()
    return [r for r in rows if all(p in r["agent_name"].lower() for p in parts)]


async def execute(
    plan: Plan,
    *,
    sb: SupabaseClient,
    token: str,
    resolved: ResolvedTime | None,
    categories: list[dict],
    tz_name: str,
) -> Result:
    """Every call below uses the supervisor's own token, so database rules apply to them."""
    category_ids = {c["name"]: c["id"] for c in categories}
    category_names = {c["id"]: c["name"] for c in categories}

    if plan.intent == "overview":
        rows = await sb.user_rpc(token, "analytics_overview", _window(resolved.start, resolved.end))
        current = _counts(rows[0])
        data: dict[str, Any] = {"counts": current}
        if plan.compare:
            previous_rows = await sb.user_rpc(
                token, "analytics_overview", _window(resolved.compare_start, resolved.compare_end)
            )
            previous = _counts(previous_rows[0])
            data.update(previous_counts=previous, change=_change(current, previous))
        if plan.focus in ("positive", "negative", "neutral"):
            link = _reports_link(resolved, sentiment=plan.focus.capitalize())
        elif plan.focus in ("pending", "failed", "review"):
            link = {"endpoint": "/api/v1/analytics/queue", "method": "GET",
                    "params": {"status": plan.focus, "start_date": resolved.start_date.isoformat(),
                               "end_date": resolved.end_date.isoformat()}}
        else:
            link = _reports_link(resolved)
        return Result(data=data, drilldown=link)

    if plan.intent == "breakdown_by_category":
        rows = await sb.user_rpc(token, "analytics_by_category", _window(resolved.start, resolved.end))
        items = [{"category_id": r["category_id"], "name": r["category_name"], "report_count": int(r["report_count"])} for r in rows]
        selected = next((i for i in items if plan.category and i["name"] == plan.category), None)
        link = _reports_link(resolved, category_id=category_ids.get(plan.category) if plan.category else None)
        return Result(
            data={"categories": items, "selected": selected, "total_reports": sum(i["report_count"] for i in items)},
            drilldown=link,
        )

    if plan.intent == "breakdown_by_agent":
        rows = await sb.user_rpc(token, "analytics_by_agent", _window(resolved.start, resolved.end))
        agents = sorted(
            ({k: (int(v) if k not in ("agent_id", "agent_name") else v) for k, v in r.items()} for r in rows),
            key=lambda r: (-r["total_reports"], r["agent_name"].lower()),
        )
        data = {"agents": agents, "agent_count": len(agents), "total_reports": sum(a["total_reports"] for a in agents), "selected": None}
        if plan.agent_name:
            matches = _match_agents(agents, plan.agent_name)
            if not matches:
                data["known_agents"] = [a["agent_name"] for a in agents[:10]]
                return Result(outcome="agent_not_found", data=data)
            if len(matches) > 1:
                data["matches"] = [a["agent_name"] for a in matches[:5]]
                return Result(outcome="agent_ambiguous", data=data)
            data["selected"] = matches[0]
        return Result(data=data, drilldown=_reports_link(resolved))

    if plan.intent == "timeseries":
        rows = await sb.user_rpc(
            token,
            "analytics_timeseries",
            {**_window(resolved.start, resolved.end), "p_bucket": plan.bucket, "p_tz": tz_name},
        )
        points = [{k: (v if k == "bucket_start" else int(v)) for k, v in r.items()} for r in rows]
        return Result(data={"bucket": plan.bucket, "points": points}, drilldown=_reports_link(resolved))

    if plan.intent == "queue":
        body: dict[str, Any] = {"p_status": plan.queue_status, "p_limit": LIST_LIMIT, "p_offset": 0}
        if resolved:
            body.update(_window(resolved.start, resolved.end))
        rows = await sb.user_rpc(token, "analytics_queue", body)
        items = [
            {
                "analysis_id": r["q_analysis_id"],
                "report_id": r["q_report_id"],
                "agent_name": r["q_agent_name"],
                "category": r["q_category_name"],
                "customer_phone_masked": r["q_phone_masked"],
                "original_description": r["q_description"],
                "analysis_status": r["q_status"],
                "sentiment": r["q_sentiment"],
                "confidence": None if r["q_confidence"] is None else float(r["q_confidence"]),
                "review_required": r["q_review_required"],
                "submitted_at": r["q_created_at"],
            }
            for r in rows
        ]
        params: dict[str, Any] = {"status": plan.queue_status}
        if resolved:
            params.update(start_date=resolved.start_date.isoformat(), end_date=resolved.end_date.isoformat())
        return Result(
            data={"status": plan.queue_status, "items": items, "total": int(rows[0]["q_total"]) if rows else 0},
            drilldown={"endpoint": "/api/v1/analytics/queue", "method": "GET", "params": params},
        )

    if plan.intent == "list_messages":
        body = {**_window(resolved.start, resolved.end), "p_limit": LIST_LIMIT, "p_offset": 0}
        if plan.sentiment:
            body["p_sentiment"] = plan.sentiment
        if plan.category:
            body["p_category_id"] = category_ids[plan.category]
        rows = await sb.user_rpc(token, "get_visible_reports", body)
        items = [
            {
                "id": r["id"],
                "category": category_names.get(r["category_id"], "Unknown"),
                "original_description": r["original_description"],
                "sentiment": r["sentiment"],
                "customer_phone_masked": r["customer_phone_masked"],
                "submitted_at": r["created_at"],
            }
            for r in rows
        ]
        link = _reports_link(
            resolved, sentiment=plan.sentiment, category_id=category_ids.get(plan.category) if plan.category else None
        )
        return Result(data={"items": items, "total": int(rows[0]["total_count"]) if rows else 0}, drilldown=link)

    raise AssistantUserError("That kind of question is not supported.")
