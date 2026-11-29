from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Profile(BaseModel):
    id: UUID
    full_name: str
    email: str
    role: Literal["agent", "supervisor"]
    status: str
    must_change_password: bool = False


class CurrentUser(Profile):
    """A verified, active user plus the token used to call the database as them."""

    token: str
