"""data_connections + datasets.connection_id/source_table (import from company databases)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "data_connections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False, server_default="postgresql"),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False, server_default="5432"),
        sa.Column("database", sa.String(length=255), nullable=False),
        sa.Column("username", sa.String(length=255), nullable=False),
        sa.Column("password_encrypted", sa.Text(), nullable=False),
        sa.Column("ssl_mode", sa.String(length=20), nullable=False, server_default="require"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=op.f("fk_data_connections_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], name=op.f("fk_data_connections_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_connections")),
    )
    op.create_index(op.f("ix_data_connections_organization_id"), "data_connections", ["organization_id"])
    op.add_column("datasets", sa.Column("connection_id", sa.Uuid(), nullable=True))
    op.add_column("datasets", sa.Column("source_table", sa.String(length=255), nullable=True))
    op.create_foreign_key(op.f("fk_datasets_connection_id_data_connections"), "datasets", "data_connections",
                          ["connection_id"], ["id"], ondelete="SET NULL")
    op.create_index(op.f("ix_datasets_connection_id"), "datasets", ["connection_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_datasets_connection_id"), table_name="datasets")
    op.drop_constraint(op.f("fk_datasets_connection_id_data_connections"), "datasets", type_="foreignkey")
    op.drop_column("datasets", "source_table")
    op.drop_column("datasets", "connection_id")
    op.drop_table("data_connections")
