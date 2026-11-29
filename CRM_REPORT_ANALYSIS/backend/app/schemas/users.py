import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Role = Literal["agent", "supervisor"]
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    role: Role = "agent"

    @field_validator("full_name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The name must not be blank")
        return value

    @field_validator("email")
    @classmethod
    def _email(cls, value: str) -> str:
        value = value.strip().lower()
        if not _EMAIL.match(value):
            raise ValueError("Enter a valid email address")
        return value


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    status: Literal["active", "disabled"] | None = None

    @model_validator(mode="after")
    def _something(self):
        if self.role is None and self.status is None:
            raise ValueError("Provide a role or a status to change")
        return self


class UserListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role | None = None
    status: Literal["invited", "active", "disabled"] | None = None


class UserOut(BaseModel):
    id: UUID
    full_name: str
    email: str
    role: Role
    status: str
    must_change_password: bool
    created_at: datetime


class UserWithPassword(BaseModel):
    """Returned once. The temporary password is never stored or shown again."""

    user: UserOut
    temporary_password: str


class UserUpdated(BaseModel):
    user: UserOut
    warnings: list[str] = []


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(min_length=10, max_length=72)

    @field_validator("new_password")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The password must not be blank")
        return value
