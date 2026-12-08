"""query_logs: follow-up questions

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-08

follow_up_of_id links a follow-up ("now only for Hawassa") to the answer it builds on, so the
AI sees the earlier questions and their SQL. context keeps the earlier questions as text
("Revenue by branch last month"), so History, dashboards and exports can show the full question.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: Union[str, None] = "0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "query_logs",
        sa.Column("follow_up_of_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("query_logs.id", ondelete="SET NULL"), nullable=True),
    )
    op.add_column("query_logs", sa.Column("context", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("query_logs", "context")
    op.drop_column("query_logs", "follow_up_of_id")
