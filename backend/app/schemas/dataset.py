import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class ColumnInfo(BaseModel):
    name: str
    original_name: str
    type: Literal["integer", "number", "text", "date", "datetime", "boolean"]


class DatasetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    table_name: str
    source_filename: str
    row_count: int
    columns: list[ColumnInfo]
    created_at: datetime


class DatasetPreview(BaseModel):
    dataset: DatasetOut
    rows: list[dict[str, Any]]
