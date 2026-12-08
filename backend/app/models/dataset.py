import uuid
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class Dataset(IdMixin, TimestampMixin, Base):
    """Metadata about one uploaded file and the Postgres table holding its rows.

    The actual rows live in `<schema_name>.<table_name>`, a schema owned by the
    organization (e.g. org_3f2a....sales). `columns` describes that table and is
    what we will later give the LLM so it knows what it can query.
    """

    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("organization_id", "table_name"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(200))
    schema_name: Mapped[str] = mapped_column(String(63))
    table_name: Mapped[str] = mapped_column(String(63))
    source_filename: Mapped[str] = mapped_column(String(255))
    row_count: Mapped[int] = mapped_column(Integer)
    # [{"name": "total_etb", "original_name": "Total (ETB)", "type": "number"}, ...]
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Set when imported from a connected database (None = uploaded file): sync re-reads it.
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("data_connections.id", ondelete="SET NULL"), index=True
    )
    source_table: Mapped[str | None] = mapped_column(String(255))  # e.g. "public.orders"
    # Column-level permissions: {"salary_etb": ["<user id>", ...]}. A listed column is hidden
    # from members except the listed ones; owners and admins always see every column.
    restricted_columns: Mapped[dict[str, list[str]]] = mapped_column(JSONB, default=dict)
    # Number of the current data version (see DatasetVersion): a new upload of the file adds one.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
