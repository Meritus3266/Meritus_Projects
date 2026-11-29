"""POST /api/v1/analytics/assistant

A supervisor asks a question in plain words. The model only picks which approved report to
run and for which period. The database produces every figure, and the wording of the answer
comes from fixed templates, so the assistant cannot invent or misquote a number.
"""

import logging
import math
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request

from app.api.routes.analytics import get_now
from app.core.config import Settings
from app.core.deps import get_app_settings, get_supabase, require_supervisor
from app.core.supabase import SupabaseClient
from app.schemas.assistant import AssistantRequest, AssistantResponse
from app.schemas.auth import CurrentUser
from app.services import assistant_text as text
from app.services.assistant import Interpreter, compose, describe
from app.services.assistant_exec import AssistantUserError, execute, resolve_time
from app.services.assistant_plan import parse_plan
from app.services.gemini import (
    ProviderBlocked,
    ProviderMisconfigured,
    ProviderRejected,
    ProviderRetryable,
)
from app.services.sentiment import InvalidModelOutput
from datetime import datetime

log = logging.getLogger("app.assistant")

router = APIRouter(prefix="/analytics", tags=["assistant"])


def get_interpreter(request: Request) -> Interpreter:
    interpreter = getattr(request.app.state, "assistant", None)
    if interpreter is None:
        raise HTTPException(status_code=503, detail="The assistant is not configured on this server")
    return interpreter


def _reply(status: str, answer: str) -> AssistantResponse:
    return AssistantResponse(status=status, answer=answer)


@router.post("/assistant", response_model=AssistantResponse)
async def ask(
    payload: AssistantRequest,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_supervisor)],
    sb: Annotated[SupabaseClient, Depends(get_supabase)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    now: Annotated[datetime, Depends(get_now)],
    interpreter: Annotated[Interpreter, Depends(get_interpreter)],
):
    wait = request.app.state.assistant_limiter.check(str(user.id))
    if wait is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many questions in a short time. Please wait a moment and try again.",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )

    tz = ZoneInfo(settings.app_timezone)
    categories = await sb.user_select(
        user.token, "report_categories", {"select": "id,name", "is_active": "eq.true", "order": "name.asc"}
    )
    names = [c["name"] for c in categories]

    try:
        raw = await interpreter.interpret(
            payload.question,
            [(item.role, item.text) for item in payload.history],
            names,
            now.astimezone(tz).date(),
        )
    except ProviderMisconfigured:
        log.error("The assistant's AI provider is misconfigured")
        raise HTTPException(status_code=503, detail="The assistant is not available right now") from None
    except ProviderRetryable:
        raise HTTPException(status_code=503, detail="The assistant is busy. Please try again in a moment") from None
    except (ProviderBlocked, ProviderRejected):
        return _reply("unsupported", "I cannot process that question.")

    try:
        plan = parse_plan(raw, names)
    except InvalidModelOutput:
        return _reply("needs_clarification", text.clarification("unclear"))

    # Only the intent is logged, never the question, which may contain personal details.
    log.info("assistant intent=%s", plan.intent)

    if plan.intent == "clarify":
        return _reply("needs_clarification", text.clarification(plan.reason))
    if plan.intent == "unsupported":
        return _reply("unsupported", text.unsupported(plan.reason))

    try:
        resolved = resolve_time(plan.time, tz, now) if plan.time else None
        result = await execute(
            plan, sb=sb, token=user.token, resolved=resolved, categories=categories, tz_name=settings.app_timezone
        )
    except AssistantUserError as exc:
        return _reply("needs_clarification", str(exc))

    status, answer = compose(plan, resolved, result)
    return AssistantResponse(
        status=status,
        answer=answer,
        interpretation=describe(plan, resolved, settings.app_timezone),
        data=result.data,
        drilldown=result.drilldown,
    )
