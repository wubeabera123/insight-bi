import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class TileCreate(BaseModel):
    log_id: uuid.UUID = Field(description="The answered question to save (its id from Ask or History)")
    title: str | None = Field(default=None, max_length=200)


class TileUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    move: Literal["up", "down"] | None = None


class TileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    question: str
    dataset_ids: list[str]
    position: int
    created_by_id: uuid.UUID | None
    created_at: datetime


class TileDataOut(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    refreshed_at: datetime
