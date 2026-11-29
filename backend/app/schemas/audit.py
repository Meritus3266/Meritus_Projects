from datetime import date as DateType
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AuditQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: DateType | None = None
    end_date: DateType | None = None
    action: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z_.]+$")
    entity_type: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z_]+$")
    entity_id: UUID | None = None
    actor_id: UUID | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _range(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date")
        return self


class AuditEntry(BaseModel):
    id: UUID
    created_at: datetime
    # Empty when the user acted on their own account, for example choosing their own password.
    actor_id: UUID | None
    actor_name: str | None
    action: str
    action_label: str
    entity_type: str
    entity_id: UUID | None
    # The name of the user the entry is about, when entity_type is "user".
    entity_name: str | None
    metadata: dict


class AuditResponse(BaseModel):
    items: list[AuditEntry]
    total: int
    limit: int
    offset: int


class AuditActionInfo(BaseModel):
    action: str
    label: str
