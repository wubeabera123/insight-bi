"""Describes an organization's tables to the LLM (it cannot see the database itself)."""

from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import Connection, text

from app.core.identifiers import assert_identifier
from app.models import Dataset

MAX_LISTED_VALUES = 20  # text columns with <= this many distinct values are listed in full
MAX_VALUE_LENGTH = 60


def profile_columns(
    conn: Connection, schema: str, table: str, columns: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Adds sample values (text) or min/max (numbers, dates) to each column's metadata."""
    qualified = f'"{assert_identifier(schema)}"."{assert_identifier(table)}"'
    profiled = []
    for column in columns:
        meta = dict(column)
        col = f'"{assert_identifier(column["name"])}"'
        if column["type"] == "text":
            rows = conn.execute(
                text(
                    f"SELECT {col} FROM {qualified} WHERE {col} IS NOT NULL "
                    f"GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT {MAX_LISTED_VALUES + 1}"
                )
            ).scalars().all()
            values = [str(v)[:MAX_VALUE_LENGTH] for v in rows]
            if len(values) <= MAX_LISTED_VALUES:
                meta["values"] = values
            else:
                meta["examples"] = values[:3]
        elif column["type"] in ("integer", "number", "date", "datetime"):
            low, high = conn.execute(
                text(f"SELECT MIN({col}), MAX({col}) FROM {qualified}")
            ).one()
            meta["min"], meta["max"] = jsonable_encoder(low), jsonable_encoder(high)
        meta["profiled"] = True
        profiled.append(meta)
    return profiled


def _quote(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def describe_column(column: dict[str, Any]) -> str:
    line = f"  {column['name']} ({column['type']})"
    original = column.get("original_name")
    if original and original != column["name"]:
        line += f"  -- original header: {original}"
    if "values" in column:
        line += f"\n      one of: {', '.join(_quote(v) for v in column['values'])}"
    elif "examples" in column:
        line += f"\n      e.g. {', '.join(_quote(v) for v in column['examples'])}"
    elif column.get("min") is not None:
        line += f"\n      from {column['min']} to {column['max']}"
    return line


def build_schema_context(datasets: list[Dataset]) -> str:
    blocks = []
    for d in datasets:
        header = f'Table {d.table_name}  -- dataset "{d.name}", {d.row_count:,} rows'
        blocks.append("\n".join([header, *(describe_column(c) for c in d.columns)]))
    return "\n\n".join(blocks)
