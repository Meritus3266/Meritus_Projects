"""The natural language assistant: question in, checked plan, database figures, fixed wording out."""

from datetime import date
from typing import Protocol

from app.schemas.assistant import Interpretation
from app.services import assistant_text as text
from app.services.assistant_exec import ResolvedTime, Result
from app.services.assistant_plan import (
    Plan,
    build_schema,
    build_system_prompt,
    build_user_prompt,
)
from app.services.gemini import GeminiClassifier


class Interpreter(Protocol):
    async def interpret(
        self, question: str, history: list[tuple[str, str]], category_names: list[str], today: date
    ) -> str: ...


class AssistantInterpreter:
    """Asks the model to fill in the plan form. Sends the question and today's date only,
    never report text, names or phone numbers."""

    def __init__(self, gemini: GeminiClassifier, model: str = ""):
        self._gemini = gemini
        self._model = model

    async def interpret(
        self, question: str, history: list[tuple[str, str]], category_names: list[str], today: date
    ) -> str:
        return await self._gemini.generate_json(
            system_prompt=build_system_prompt(category_names, today),
            user_text=build_user_prompt(question, history),
            schema=build_schema(category_names),
            model=self._model or None,
            max_output_tokens=2048,
        )


def compose(plan: Plan, resolved: ResolvedTime | None, result: Result) -> tuple[str, str]:
    """Returns (status, answer). Every word comes from fixed templates."""
    if plan.intent == "overview":
        return "answered", text.overview(resolved, plan.focus, plan.compare, result)
    if plan.intent == "breakdown_by_category":
        return "answered", text.by_category(resolved, result)
    if plan.intent == "breakdown_by_agent":
        status = "answered" if result.outcome == "ok" else "needs_clarification"
        return status, text.by_agent(resolved, result)
    if plan.intent == "timeseries":
        return "answered", text.timeseries(resolved, plan.focus, result)
    if plan.intent == "queue":
        return "answered", text.queue(resolved, result)
    return "answered", text.list_messages(resolved, plan.sentiment, plan.category, result)


def describe(plan: Plan, resolved: ResolvedTime | None, timezone: str) -> Interpretation:
    return Interpretation(
        intent=plan.intent,
        period=resolved.label if resolved else None,
        start_date=resolved.start_date if resolved else None,
        end_date=resolved.end_date if resolved else None,
        timezone=timezone,
        compared_with=resolved.compare_label if (resolved and plan.compare and plan.intent == "overview") else None,
    )
