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
    version: int = 1  # data version: a new upload of the file adds one


class DatasetPreview(BaseModel):
    dataset: DatasetOut
    rows: list[dict[str, Any]]


class ColumnAccessIn(BaseModel):
    """Replaces the restricted columns: column -> members who may see it (owners/admins always can)."""

    restricted_columns: dict[str, list[uuid.UUID]] = Field(
        default_factory=dict, examples=[{"salary_etb": ["5f1c...member user id"]}]
    )


class DatasetVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    source_filename: str
    row_count: int
    column_count: int
    created_at: datetime
    created_by: str | None = None  # name or email of who uploaded it
    current: bool = False
    kept: bool = True  # are its rows still kept (can be previewed and restored)?
    restored_from: int | None = None


class ColumnChangesOut(BaseModel):
    """What a new upload changes: shown before the data is replaced."""

    old_rows: int
    new_rows: int
    added: list[str]
    removed: list[str]
    retyped: list[dict[str, str]]  # {"column", "old", "new"}
    affected_tiles: list[str]  # dashboard tiles that read a removed column


class ReplaceOut(BaseModel):
    dataset: DatasetOut
    changes: ColumnChangesOut


class VersionPreview(BaseModel):
    version: DatasetVersionOut
    rows: list[dict[str, Any]]
