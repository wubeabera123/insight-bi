import uuid

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class QueryLog(IdMixin, TimestampMixin, Base):
    """Every question asked: for history, debugging and measuring AI accuracy."""

    __tablename__ = "query_logs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    question: Mapped[str] = mapped_column(Text)
    sql: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20))  # success | failed | cannot_answer | about_data | off_topic
    error: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    row_count: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(100))
    # Datasets the question was about (the chosen one, or the tables its SQL read), as id strings.
    dataset_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # User feedback on the answer: "up" (correct) or "down" (wrong). Answers marked "up"
    # become verified examples the SQL prompt learns from (see services/feedback.py).
    feedback: Mapped[str | None] = mapped_column(String(10))
    feedback_note: Mapped[str | None] = mapped_column(Text)  # "what was wrong?"
    feedback_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Follow-up questions ("now only for Hawassa"): the answer this one builds on, and the
    # earlier questions of the conversation as text ("Revenue by branch last month").
    follow_up_of_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("query_logs.id", ondelete="SET NULL"))
    context: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(5))  # answer language: "en" or "am" (Amharic)

    @property
    def full_question(self) -> str:
        """The question with its conversation, readable on its own (History, dashboards, exports)."""
        return f"{self.context} → {self.question}" if self.context else self.question
