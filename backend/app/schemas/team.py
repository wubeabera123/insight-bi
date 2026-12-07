import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.models.membership import Role


class MemberOut(BaseModel):
    id: uuid.UUID  # membership id
    user_id: uuid.UUID
    email: str
    full_name: str
    role: Role
    joined_at: datetime
    is_you: bool


class RoleIn(BaseModel):
    role: Role


class InviteIn(BaseModel):
    email: EmailStr
    role: Literal["admin", "member"] = "member"


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    invited_by: str | None
    sent_at: datetime
    expires_at: datetime
    expired: bool


class InviteTokenIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)


class InviteInfo(BaseModel):
    organization: str
    email: str
    role: str
    invited_by: str | None
    account_exists: bool


class InviteRegisterIn(InviteTokenIn):
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class JoinedOut(BaseModel):
    organization_id: uuid.UUID
    access_token: str | None = None  # set when the account was just created
    token_type: str = "bearer"
    expires_in: int | None = None
