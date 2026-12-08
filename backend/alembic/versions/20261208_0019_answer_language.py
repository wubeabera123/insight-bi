"""query_logs.language: the language an answer was written in (Amharic support)

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: Union[str, None] = "0018"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("query_logs", sa.Column("language", sa.String(5), nullable=True))


def downgrade() -> None:
    op.drop_column("query_logs", "language")
