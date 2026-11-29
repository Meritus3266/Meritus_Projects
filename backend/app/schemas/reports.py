from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.phone import normalize_phone

Sentiment = Literal["Positive", "Negative", "Neutral"]


class CategoryOut(BaseModel):
    id: UUID
    name: str


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_id: UUID
    customer_phone: str
    original_description: str = Field(min_length=1, max_length=5000)

    @field_validator("customer_phone")
    @classmethod
    def _phone(cls, value: str) -> str:
        return normalize_phone(value)

    @field_validator("original_description")
    @classmethod
    def _description(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Description must not be blank")
        return value  # stored exactly as typed


class ReportCreated(BaseModel):
    id: UUID
    status: str
    created_at: datetime
    analysis_status: str | None
    duplicate: bool


class ReportListQuery(BaseModel):
    """Structured filters that are safe to send in a URL."""

    model_config = ConfigDict(extra="forbid")

    category_id: UUID | None = None
    agent_id: UUID | None = None
    start_date: date | None = None
    end_date: date | None = None
    sentiment: Sentiment | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _period(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        return self


class ReportSearch(ReportListQuery):
    """Adds free text and phone search. Sent in a request body, never a URL."""

    search: str | None = Field(default=None, max_length=200)
    phone: str | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return normalize_phone(value)


class ReportItem(BaseModel):
    id: UUID
    agent_id: UUID
    category_id: UUID
    customer_phone_masked: str
    original_description: str
    status: str
    created_at: datetime
    sentiment: Sentiment | None
    # State of the latest analysis: pending, completed or failed. None when the report has no
    # analysis at all (a category that is not analysed).
    analysis_status: str | None = None


class ReportPage(BaseModel):
    items: list[ReportItem]
    total: int
    limit: int
    offset: int
