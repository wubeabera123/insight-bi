import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.ai.embeddings import DIMENSIONS
from app.db.base import Base, IdMixin, TimestampMixin


class GlossaryTerm(IdMixin, TimestampMixin, Base):
    """A company's own definition of a business term ("Net revenue", "Active customer").

    Terms relevant to a question are added to the AI's prompt, so "net revenue" is
    calculated the company's way every time, by everyone.
    """

    __tablename__ = "glossary_terms"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    term: Mapped[str] = mapped_column(String(100))
    definition: Mapped[str] = mapped_column(Text)  # plain language, for people and the AI
    calculation: Mapped[str | None] = mapped_column(Text)  # optional hint, e.g. "total_etb - discount_etb"
    synonyms: Mapped[list[str]] = mapped_column(JSONB, default=list)  # other words people use
    # Meaning-based search (optional, see app/ai/embeddings.py). Null until computed.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(DIMENSIONS))
