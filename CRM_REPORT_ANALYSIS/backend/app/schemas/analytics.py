from datetime import date as DateType
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

PeriodKind = Literal["day", "week", "month"]
MAX_DAYS = 400


class PeriodQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    period: PeriodKind = "week"
    # Sent as ?date=YYYY-MM-DD: any day inside the wanted period. Default is today.
    anchor: DateType | None = Field(default=None, alias="date")


class RangeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: DateType
    end_date: DateType

    @model_validator(mode="after")
    def _range(self):
        if self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        if (self.end_date - self.start_date).days >= MAX_DAYS:
            raise ValueError(f"the range cannot be longer than {MAX_DAYS} days")
        return self


class TimeseriesQuery(RangeQuery):
    bucket: Literal["day", "week", "month"] = "day"


class QueueQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["review", "failed", "pending"] = "review"
    start_date: DateType | None = None
    end_date: DateType | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _range(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        return self


class Counts(BaseModel):
    total_reports: int
    feedback_reports: int
    positive: int
    negative: int
    neutral: int
    pending: int
    failed: int
    review_flagged: int
    classified_feedback: int   # positive + negative + neutral


class PeriodInfo(BaseModel):
    kind: PeriodKind
    start_date: DateType
    end_date: DateType
    timezone: str
    in_progress: bool
    as_of: datetime | None


class ComparisonWindow(BaseModel):
    start: datetime
    end: datetime
    counts: Counts


class Change(BaseModel):
    absolute: int
    percent: float | None   # None when the earlier figure is 0


class OverviewResponse(BaseModel):
    period: PeriodInfo
    current: Counts
    previous: ComparisonWindow
    change: dict[str, Change]


class CategoryRow(BaseModel):
    category_id: UUID
    category_name: str
    report_count: int


class AgentRow(BaseModel):
    agent_id: UUID
    agent_name: str
    total_reports: int
    feedback_reports: int
    positive: int
    negative: int
    neutral: int
    pending: int
    failed: int


class BreakdownResponse(BaseModel):
    period: PeriodInfo
    by_category: list[CategoryRow]
    by_agent: list[AgentRow]


class SeriesPoint(BaseModel):
    bucket_start: DateType
    total_reports: int
    feedback_reports: int
    positive: int
    negative: int
    neutral: int
    pending: int
    failed: int


class TimeseriesResponse(BaseModel):
    timezone: str
    bucket: str
    start_date: DateType
    end_date: DateType
    points: list[SeriesPoint]


class QueueItem(BaseModel):
    analysis_id: UUID | None
    report_id: UUID
    agent_id: UUID
    agent_name: str
    category: str
    customer_phone_masked: str
    original_description: str
    analysis_status: str
    sentiment: str | None
    confidence: float | None
    review_required: bool
    attempts: int
    last_error: str | None
    submitted_at: datetime


class QueueResponse(BaseModel):
    items: list[QueueItem]
    total: int
    limit: int
    offset: int


class ReanalysisResponse(BaseModel):
    report_id: UUID
    analysis_id: UUID
    analysis_status: str
    already_queued: bool
