import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.reports import Recipient


class AlertIn(BaseModel):
    name: str = Field(min_length=1, max_length=200, examples=["Daily revenue drop"])
    tile_id: uuid.UUID = Field(description="The dashboard tile whose number is watched")
    column: str | None = Field(default=None, max_length=200, description="Numeric column; default: the first one")
    condition: Literal["above", "below", "drops_by", "rises_by"]
    threshold: float = Field(description="A value (above/below) or a percentage (drops_by/rises_by)")
    frequency: Literal["hourly", "daily"] = "daily"
    hour: int | None = Field(default=8, ge=0, le=23, description="Daily: local hour in `timezone`")
    timezone: str = Field(default="Africa/Addis_Ababa", max_length=64)
    recipient_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    enabled: bool = True


class AlertEventOut(BaseModel):
    value: float
    previous_value: float | None
    message: str
    notified: int
    created_at: datetime


class AlertOut(BaseModel):
    id: uuid.UUID
    name: str
    tile_id: uuid.UUID
    tile_title: str
    column: str | None
    condition: str
    threshold: float
    rule: str  # "drops by 20% or more"
    frequency: str
    hour: int | None
    timezone: str
    schedule: str  # "Checked every day at 08:00 (Africa/Addis_Ababa)"
    recipients: list[Recipient]
    enabled: bool
    triggered: bool
    last_value: float | None
    last_checked_at: datetime | None
    next_check_at: datetime | None
    last_triggered_at: datetime | None
    last_error: str | None
    events: list[AlertEventOut]


class NumberOut(BaseModel):
    column: str
    value: float


class CheckOut(BaseModel):
    value: float | None
    fired: bool
    message: str | None
    error: str | None
