import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ColumnInfo(BaseModel):
    name: str
    original_name: str
    type: Literal["integer", "number", "text", "date", "datetime", "boolean"]
    # Profile computed at upload: listed values (low-cardinality text) or range (numbers/dates).
    values: list[str] | None = None
    min: Any = None
    max: Any = None


class DatasetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    table_name: str
    source_filename: str
    row_count: int
    columns: list[ColumnInfo]
    created_at: datetime
    connection_id: uuid.UUID | None = None  # set when imported from a connected database
    source_table: str | None = None
    updated_at: datetime | None = None  # last sync for database imports
    # Column-level permissions. Owners/admins: column -> members who may see it.
    # Members get {} and only the columns they can see, plus how many are hidden from them.
    restricted_columns: dict[str, list[uuid.UUID]] = {}
    hidden_column_count: int = 0


class DatasetPreview(BaseModel):
    dataset: DatasetOut
    rows: list[dict[str, Any]]


class ColumnAccessIn(BaseModel):
    """Replaces the restricted columns: column -> members who may see it (owners/admins always can)."""

    restricted_columns: dict[str, list[uuid.UUID]] = Field(
        default_factory=dict, examples=[{"salary_etb": ["5f1c...member user id"]}]
    )
