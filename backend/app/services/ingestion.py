"""Turns an uploaded CSV/Excel file into a Postgres table owned by one organization."""

import io
import re
import uuid
from pathlib import Path
from typing import Any

import pandas as pd
from pandas.api import types as ptypes
from sqlalchemy import select, text, update
from sqlalchemy import types as sa_types
from sqlalchemy.orm import Session

from app.ai.executor import ensure_reader_role
from app.ai.schema_context import profile_columns
from app.core.identifiers import assert_identifier, org_history_schema_name, org_schema_name
from app.models import Dataset, DatasetVersion, Membership

ALLOWED_EXTENSIONS = {".csv", ".xlsx"}
MAX_ROWS = 500_000
MAX_COLUMNS = 200
# A column becomes number/date if at least this share of its values parse as one.
TYPE_MATCH_THRESHOLD = 0.95


class IngestionError(ValueError):
    """A user-facing problem with the uploaded file."""


# ---------- names ----------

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
                label, sql_type = "number", sa_types.Numeric()  # exact decimals: right for money, ROUND(x, 2) works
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


def prepare_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict], dict]:
    """Shared by uploads and database imports: validate, clean names, detect types."""
    df = df.dropna(how="all")  # drop fully blank rows
    if df.empty or len(df.columns) == 0:
        raise IngestionError("The data has no rows")
    if len(df.columns) > MAX_COLUMNS:
        raise IngestionError(f"Too many columns (max {MAX_COLUMNS})")
    if len(df) > MAX_ROWS:
        raise IngestionError(f"Too many rows (max {MAX_ROWS:,})")
    original_names = [str(c) for c in df.columns]
    df.columns = clean_column_names(original_names)
    df, labels, sql_types = infer_types(df)
    for meta, original in zip(labels, original_names):
        meta["original_name"] = original
    return df, labels, sql_types


def _write_table(conn, organization_id: uuid.UUID, table: str, df: pd.DataFrame, sql_types: dict, labels: list[dict]) -> list[dict]:
    """Creates <org schema>.<table> from the dataframe, grants the read-only role, profiles columns."""
    schema = assert_identifier(org_schema_name(organization_id))
    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    df.to_sql(
        assert_identifier(table),
        conn,
        schema=schema,
        index=False,
        if_exists="fail",
        dtype=sql_types,
        method="multi",
        chunksize=max(1, 60_000 // len(df.columns)),  # stay under Postgres' param limit
    )
    ensure_reader_role(conn, organization_id)  # AI queries run as this read-only role
    return profile_columns(conn, schema, table, labels)  # sample values for the LLM


def ingest_dataframe(
    db: Session,
    membership: Membership,
    df: pd.DataFrame,
    name: str,
    source_label: str,
    connection_id: uuid.UUID | None = None,
    source_table: str | None = None,
) -> Dataset:
    """Turns a dataframe (from a file or a connected database) into a new dataset.
    Schema, table, rows and metadata are created in ONE transaction: if anything
    fails, nothing is left half-written."""
    df, labels, sql_types = prepare_dataframe(df)
    org_id = membership.organization_id
    display_name = name.strip()[:200] or "Dataset"
    table = assert_identifier(_unique_table_name(db, org_id, to_identifier(display_name, "dataset")))
    labels = _write_table(db.connection(), org_id, table, df, sql_types, labels)
    dataset = Dataset(
        organization_id=org_id,
        created_by_id=membership.user_id,
        name=display_name,
        schema_name=org_schema_name(org_id),
        table_name=table,
        source_filename=source_label[:255],
        row_count=len(df),
        columns=labels,
        connection_id=connection_id,
        source_table=source_table,
    )
    db.add(dataset)
    db.flush()
    db.add(DatasetVersion(dataset_id=dataset.id, version=1, created_by_id=membership.user_id,
                          source_filename=dataset.source_filename, row_count=dataset.row_count, columns=labels))
    db.commit()
    db.refresh(dataset)
    return dataset


def replace_dataset_data(db: Session, dataset: Dataset, df: pd.DataFrame) -> Dataset:
    """Sync: swaps in fresh rows but keeps the dataset (same id and table name), so dashboard
    tiles, History filters and saved questions keep working. One transaction."""
    df, labels, sql_types = prepare_dataframe(df)
    conn = db.connection()
    schema = assert_identifier(dataset.schema_name)
    table = assert_identifier(dataset.table_name)
    conn.execute(text(f'DROP TABLE IF EXISTS "{schema}"."{table}"'))
    dataset.columns = _write_table(conn, dataset.organization_id, table, df, sql_types, labels)
    dataset.row_count = len(df)
    db.execute(update(DatasetVersion)  # a sync refreshes the current version, it doesn't add one
               .where(DatasetVersion.dataset_id == dataset.id, DatasetVersion.version == dataset.version)
               .values(row_count=dataset.row_count, columns=dataset.columns))
    db.commit()
    db.refresh(dataset)
    return dataset


def ingest_file(
    db: Session,
    membership: Membership,
    filename: str,
    content: bytes,
    name: str | None = None,
) -> Dataset:
    df = read_file(filename, content)
    return ingest_dataframe(db, membership, df, name or Path(filename).stem, filename)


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
    history = assert_identifier(org_history_schema_name(dataset.organization_id))
    archives = db.scalars(select(DatasetVersion.archive_table).where(
        DatasetVersion.dataset_id == dataset.id, DatasetVersion.archive_table.is_not(None)))
    for archive in archives:  # earlier versions' rows go with the dataset
        db.execute(text(f'DROP TABLE IF EXISTS "{history}"."{assert_identifier(archive)}"'))
    db.delete(dataset)
    db.commit()
