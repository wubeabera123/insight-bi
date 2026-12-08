import uuid
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class DatasetVersion(IdMixin, TimestampMixin, Base):
    """One upload of a dataset's data. The current version's rows are the dataset's table; an
    older version's rows are kept in `archive_table`, in the organization's history schema
    (the AI's read-only role has no access there). Only the latest few are kept; older ones
    keep their details with archive_table = None."""

    __tablename__ = "dataset_versions"
    __table_args__ = (UniqueConstraint("dataset_id", "version"),)

    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source_filename: Mapped[str] = mapped_column(String(255))
    row_count: Mapped[int] = mapped_column(Integer)
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    archive_table: Mapped[str | None] = mapped_column(String(63))  # None: current, or no longer kept
    restored_from: Mapped[int | None] = mapped_column(Integer)  # "restored from version 2"
