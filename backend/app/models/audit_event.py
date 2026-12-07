import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class AuditEvent(IdMixin, TimestampMixin, Base):
    """One change made in an organization: who did what, to what, when, from where.

    Append-only: a database trigger (migration 0016) refuses UPDATE and DELETE statements;
    only cascades (an organization or user being deleted) may touch rows. Names are
    copied at the time of the event, so the log still reads right after renames and removals.
    """

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_org_created", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_name: Mapped[str] = mapped_column(String(200))  # e.g. "Hana Tesfaye <hana@company.com>"
    action: Mapped[str] = mapped_column(String(64), index=True)  # e.g. "dataset.deleted"
    target_type: Mapped[str | None] = mapped_column(String(32))  # "dataset", "member", ...
    target_id: Mapped[uuid.UUID | None] = mapped_column()
    target_label: Mapped[str | None] = mapped_column(String(300))  # its name at the time
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(45))
