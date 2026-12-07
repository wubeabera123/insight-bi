import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ReportIn(BaseModel):
    name: str = Field(min_length=1, max_length=200, examples=["Weekly sales summary"])
    frequency: Literal["daily", "weekly", "monthly"]
    hour: int = Field(ge=0, le=23, description="Local hour in `timezone`")
    weekday: int | None = Field(default=None, ge=0, le=6, description="Weekly: 0 = Monday ... 6 = Sunday")
    day_of_month: int | None = Field(default=None, ge=1, le=28, description="Monthly: 1-28")
    timezone: str = Field(default="Africa/Addis_Ababa", max_length=64)
    tile_ids: list[uuid.UUID] = Field(default=[], max_length=30, description="Empty = every dashboard tile")
    recipient_ids: list[uuid.UUID] = Field(min_length=1, max_length=20, description="Members' user ids")
    enabled: bool = True


class Recipient(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str


class ReportOut(BaseModel):
    id: uuid.UUID
    name: str
    frequency: str
    hour: int
    weekday: int | None
    day_of_month: int | None
    timezone: str
    schedule: str  # "Every Monday at 08:00 (Africa/Addis_Ababa)"
    tile_ids: list[uuid.UUID]
    recipients: list[Recipient]  # current members only
    enabled: bool
    next_run_at: datetime | None
    last_sent_at: datetime | None
    last_error: str | None


class SendResult(BaseModel):
    sent: int
    errors: list[str]


class UnsubscribeIn(BaseModel):
    token: str = Field(max_length=2000)


class UnsubscribeOut(BaseModel):
    report: str
