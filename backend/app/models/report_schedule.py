import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class ReportSchedule(IdMixin, TimestampMixin, Base):
    """A scheduled email report: chosen dashboard tiles, re-run on the latest data
    (no AI call) and emailed to members of the organization."""

    __tablename__ = "report_schedules"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200))
    frequency: Mapped[str] = mapped_column(String(10))  # daily | weekly | monthly
    hour: Mapped[int] = mapped_column(Integer)  # 0-23, local time in `timezone`
    weekday: Mapped[int | None] = mapped_column(Integer)  # weekly: 0 = Monday ... 6 = Sunday
    day_of_month: Mapped[int | None] = mapped_column(Integer)  # monthly: 1-28 (exists every month)
    timezone: Mapped[str] = mapped_column(String(64), default="Africa/Addis_Ababa")
    # Dashboard tile ids (strings); empty = every tile on the dashboard at send time.
    tile_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # User ids (strings). Only CURRENT members get the email: removing someone from the
    # organization stops their reports without editing every schedule.
    recipient_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
