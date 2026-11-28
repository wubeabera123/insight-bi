"""Turns an uploaded CSV/Excel file into a Postgres table owned by one organization."""

import io
import re
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from pandas.api import types as ptypes
from sqlalchemy import select, text
from sqlalchemy import types as sa_types
from sqlalchemy.orm import Session

from app.models import Dataset, Membership

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
MAX_ROWS = 500_000
MAX_COLUMNS = 200
# A column becomes number/date if at least this share of its values parse as one.
TYPE_MATCH_THRESHOLD = 0.95
# Every table/schema/column name we create must match this (safe to quote in SQL).
IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class IngestionError(ValueError):
    """A user-facing problem with the uploaded file."""


# ---------- names ----------

def org_schema_name(organization_id: uuid.UUID) -> str:
    return f"org_{organization_id.hex}"


def to_identifier(raw: Any, fallback: str) -> str:
    """'Total Sales (ETB)' -> 'total_sales_etb'; always a safe SQL identifier."""
    name = re.sub(r"[^a-z0-9]+", "_", str(raw).strip().lower()).strip("_")
    if not name:
        name = fallback
    if name[0].isdigit():
        name = f"c_{name}"
    return name[:63]


def clean_column_names(columns: list[Any]) -> list[str]:
    used: set[str] = set()
    result = []
    for i, col in enumerate(columns, start=1):
        base = to_identifier(col, f"column_{i}")
        name, n = base, 1
        while name in used:
            n += 1
            name = f"{base[:58]}_{n}"
        used.add(name)
        result.append(name)
    return result


def assert_identifier(name: str) -> str:
    if not IDENTIFIER_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


# ---------- reading & typing ----------

def read_file(filename: str, content: bytes) -> pd.DataFrame:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionError("Only .csv and .xlsx files are supported")
    try:
        if ext == ".xlsx":
            return pd.read_excel(io.BytesIO(content), engine="openpyxl")
        try:
            return pd.read_csv(io.BytesIO(content), encoding="utf-8-sig")
        except UnicodeDecodeError:
            return pd.read_csv(io.BytesIO(content), encoding="latin-1")
    except IngestionError:
        raise
    except Exception as exc:  # malformed CSV, corrupt xlsx, empty file...
        raise IngestionError(f"Could not read the file: {exc}") from exc


def _parse_text_column(series: pd.Series) -> pd.Series:
    """Text columns that are really numbers ('1,250') or dates get converted."""
    as_str = series.astype("string").str.strip()
    values = as_str.dropna()
    values = values[values != ""]
    if values.empty:
        return series

    numbers = pd.to_numeric(values.str.replace(",", "", regex=False), errors="coerce")
    if numbers.notna().mean() >= TYPE_MATCH_THRESHOLD:
        return pd.to_numeric(as_str.str.replace(",", "", regex=False), errors="coerce")

    dates = pd.to_datetime(values, errors="coerce", format="mixed")
    if dates.notna().mean() >= TYPE_MATCH_THRESHOLD:
        return pd.to_datetime(as_str, errors="coerce", format="mixed")

    return series


def infer_types(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict], dict]:
    """Returns (converted df, column type labels, SQLAlchemy types for to_sql)."""
    df = df.copy()
    labels: list[dict] = []
    sql_types: dict = {}

    for col in df.columns:
        s = df[col]
        if s.dtype == object:
            s = _parse_text_column(s)

        if ptypes.is_bool_dtype(s):
            label, sql_type = "boolean", sa_types.Boolean()
        elif ptypes.is_integer_dtype(s):
            label, sql_type = "integer", sa_types.BigInteger()
        elif ptypes.is_float_dtype(s):
            non_null = s.dropna()
            if not non_null.empty and (non_null % 1 == 0).all() and non_null.abs().max() < 2**53:
                s = s.astype("Int64")  # e.g. quantities that had blanks
                label, sql_type = "integer", sa_types.BigInteger()
            else:
                label, sql_type = "number", sa_types.Float(precision=53)
        elif ptypes.is_datetime64_any_dtype(s):
            if s.dt.tz is not None:
                s = s.dt.tz_convert(None)
            non_null = s.dropna()
            if not non_null.empty and (non_null == non_null.dt.normalize()).all():
                s = s.dt.date.where(s.notna(), None)
                label, sql_type = "date", sa_types.Date()
            else:
                label, sql_type = "datetime", sa_types.DateTime()
        else:
            s = s.astype("string")
            label, sql_type = "text", sa_types.Text()

        df[col] = s
        labels.append({"name": col, "type": label})
        sql_types[col] = sql_type

    return df, labels, sql_types


# ---------- writing ----------

def _unique_table_name(db: Session, organization_id: uuid.UUID, base: str) -> str:
    name, n = base, 1
    while db.scalar(
        select(Dataset.id).where(
            Dataset.organization_id == organization_id, Dataset.table_name == name
        )
    ):
        n += 1
        name = f"{base[:58]}_{n}"
    return name


def ingest_file(
    db: Session,
    membership: Membership,
    filename: str,
    content: bytes,
    name: str | None = None,
) -> Dataset:
    df = read_file(filename, content)
    df = df.dropna(how="all")  # drop fully blank rows
    if df.empty or len(df.columns) == 0:
        raise IngestionError("The file has no data rows")
    if len(df.columns) > MAX_COLUMNS:
        raise IngestionError(f"Too many columns (max {MAX_COLUMNS})")
    if len(df) > MAX_ROWS:
        raise IngestionError(f"Too many rows (max {MAX_ROWS:,})")

    original_names = [str(c) for c in df.columns]
    df.columns = clean_column_names(original_names)
    df, labels, sql_types = infer_types(df)
    for meta, original in zip(labels, original_names):
        meta["original_name"] = original

    org_id = membership.organization_id
    display_name = (name or Path(filename).stem).strip()[:200] or "Dataset"
    schema = assert_identifier(org_schema_name(org_id))
    table = assert_identifier(
        _unique_table_name(db, org_id, to_identifier(display_name, "dataset"))
    )

    # Schema, table, rows and metadata are created in ONE transaction:
    # if anything fails, nothing is left half-written.
    conn = db.connection()
    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    df.to_sql(
        table,
        conn,
        schema=schema,
        index=False,
        if_exists="fail",
        dtype=sql_types,
        method="multi",
        chunksize=max(1, 60_000 // len(df.columns)),  # stay under Postgres' param limit
    )

    dataset = Dataset(
        organization_id=org_id,
        created_by_id=membership.user_id,
        name=display_name,
        schema_name=schema,
        table_name=table,
        source_filename=filename[:255],
        row_count=len(df),
        columns=labels,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    return dataset


def preview_rows(db: Session, dataset: Dataset, limit: int) -> list[dict]:
    schema = assert_identifier(dataset.schema_name)
    table = assert_identifier(dataset.table_name)
    result = db.execute(
        text(f'SELECT * FROM "{schema}"."{table}" LIMIT :limit'), {"limit": limit}
    )
    return [dict(row._mapping) for row in result]


def delete_dataset(db: Session, dataset: Dataset) -> None:
    schema = assert_identifier(dataset.schema_name)
    table = assert_identifier(dataset.table_name)
    db.execute(text(f'DROP TABLE IF EXISTS "{schema}"."{table}"'))
    db.delete(dataset)
    db.commit()
