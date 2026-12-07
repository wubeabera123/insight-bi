"""query_logs: dataset_ids, so History can be filtered by dataset

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07

Older questions are back-filled from their SQL: a log belongs to every dataset of the
same organization whose table name appears as a whole word in the query.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "query_logs",
        sa.Column("dataset_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.execute(
        r"""
        UPDATE query_logs q
        SET dataset_ids = COALESCE(
            (SELECT jsonb_agg(d.id::text)
             FROM datasets d
             WHERE d.organization_id = q.organization_id
               AND q.sql ~ ('\m' || d.table_name || '\M')),
            '[]'::jsonb)
        WHERE q.sql IS NOT NULL
        """
    )
    op.create_index("ix_query_logs_dataset_ids", "query_logs", ["dataset_ids"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_query_logs_dataset_ids", table_name="query_logs")
    op.drop_column("query_logs", "dataset_ids")
