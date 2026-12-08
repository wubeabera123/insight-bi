import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.dataset import DatasetOut


class ConnectionParamsIn(BaseModel):
    kind: Literal["postgresql", "mysql", "sqlserver"] = Field(
        default="postgresql", description="postgresql, mysql (also MariaDB) or sqlserver")
    host: str = Field(min_length=1, max_length=255, examples=["ep-cool-name.eu-central-1.aws.neon.tech"])
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=1024)
    ssl_mode: str = Field(default="require", description=(
        "disable | prefer | require | verify-ca | verify-full (PostgreSQL); MySQL: up to verify-ca; "
        "SQL Server: disable | prefer | require"))


class ConnectionCreate(ConnectionParamsIn):
    name: str = Field(min_length=1, max_length=200, examples=["Sales database"])


class SourceTableOut(BaseModel):
    schema_: str = Field(alias="schema", serialization_alias="schema")
    name: str
    qualified: str
    rows_estimate: int | None

    model_config = ConfigDict(populate_by_name=True)


class ConnectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: str
    host: str
    port: int
    database: str
    username: str
    ssl_mode: str
    last_synced_at: datetime | None
    last_error: str | None
    created_at: datetime
    dataset_count: int = 0


class TestResult(BaseModel):
    ok: bool
    tables: list[SourceTableOut]


class ImportRequest(BaseModel):
    tables: list[str] = Field(min_length=1, max_length=10, examples=[["public.orders", "public.customers"]])


class ImportResult(BaseModel):
    datasets: list[DatasetOut]
    errors: list[str]


class SyncResult(BaseModel):
    synced: int
    errors: list[str]
