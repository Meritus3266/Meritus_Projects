from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    text: str = Field(max_length=500)


class AssistantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=500)
    # Earlier turns, so "what about last week?" can be understood. Optional.
    history: list[HistoryItem] = Field(default_factory=list, max_length=6)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The question must not be blank")
        return value


class Interpretation(BaseModel):
    """How the question was understood, so the supervisor can check it."""

    intent: str
    period: str | None
    start_date: date | None
    end_date: date | None
    timezone: str
    compared_with: str | None


class AssistantResponse(BaseModel):
    status: Literal["answered", "needs_clarification", "unsupported"]
    answer: str
    interpretation: Interpretation | None = None
    data: dict[str, Any] | None = None         # the exact figures the database returned
    drilldown: dict[str, Any] | None = None    # the existing API call that lists the reports behind the figures
