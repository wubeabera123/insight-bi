"""convert uploaded 'number' columns from double precision to exact NUMERIC

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-01

Money stored as floating point is imprecise, and Postgres has no ROUND(double, int):
AI-generated `ROUND(SUM(total_etb), 2)` failed on it in the evaluation. New uploads
already use NUMERIC; this converts tables uploaded before.
"""
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _number_columns():
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT schema_name, table_name, columns FROM datasets")).all()
    for schema, table, columns in rows:
        for col in columns:
            if col.get("type") == "number":
                names = (schema, table, col["name"])
                if all(_IDENT.match(n) for n in names):
                    yield names


def _convert(target: str) -> None:
    conn = op.get_bind()
    for schema, table, column in _number_columns():
        exists = conn.execute(
            sa.text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = :s AND table_name = :t AND column_name = :c"
            ),
            {"s": schema, "t": table, "c": column},
        ).first()
        if exists:
            op.execute(
                f'ALTER TABLE "{schema}"."{table}" ALTER COLUMN "{column}" '
                f'TYPE {target} USING "{column}"::{target}'
            )


def upgrade() -> None:
    _convert("numeric")


def downgrade() -> None:
    _convert("double precision")
