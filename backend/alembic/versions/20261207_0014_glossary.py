"""glossary_terms: the company's definitions of business terms (with optional embeddings)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-07

No vector index: a glossary has tens to hundreds of terms per organization, which an
exact scan compares in well under a millisecond.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "glossary_terms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_id", sa.Uuid(), nullable=True),
        sa.Column("term", sa.String(100), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column("calculation", sa.Text(), nullable=True),
        sa.Column("synonyms", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("embedding", Vector(768), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"],
                                name=op.f("fk_glossary_terms_organization_id_organizations"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"],
                                name=op.f("fk_glossary_terms_created_by_id_users"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_glossary_terms")),
    )
    op.create_index(op.f("ix_glossary_terms_organization_id"), "glossary_terms", ["organization_id"])
    # One definition per term per organization, whatever the capitalization.
    op.create_index("uq_glossary_terms_org_term", "glossary_terms", ["organization_id", sa.text("lower(term)")],
                    unique=True)


def downgrade() -> None:
    op.drop_index("uq_glossary_terms_org_term", table_name="glossary_terms")
    op.drop_index(op.f("ix_glossary_terms_organization_id"), table_name="glossary_terms")
    op.drop_table("glossary_terms")
