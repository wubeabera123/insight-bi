"""query_logs: answer feedback (thumbs up / down, with an optional note)

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("query_logs", sa.Column("feedback", sa.String(10), nullable=True))
    op.add_column("query_logs", sa.Column("feedback_note", sa.Text(), nullable=True))
    op.add_column("query_logs", sa.Column("feedback_by_id", sa.Uuid(), nullable=True))
    op.add_column("query_logs", sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_query_logs_feedback_by_id_users"), "query_logs", "users", ["feedback_by_id"], ["id"], ondelete="SET NULL"
    )
    op.create_check_constraint(op.f("ck_query_logs_feedback"), "query_logs", "feedback IN ('up', 'down')")
    # Ask looks up an organization's liked answers on every question; History filters by rating.
    op.create_index(
        "ix_query_logs_org_feedback", "query_logs", ["organization_id", "feedback"],
        postgresql_where=sa.text("feedback IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_query_logs_org_feedback", table_name="query_logs")
    op.drop_constraint(op.f("ck_query_logs_feedback"), "query_logs", type_="check")
    op.drop_constraint(op.f("fk_query_logs_feedback_by_id_users"), "query_logs", type_="foreignkey")
    for column in ("feedback_at", "feedback_by_id", "feedback_note", "feedback"):
        op.drop_column("query_logs", column)
