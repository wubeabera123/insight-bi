import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin


class Alert(IdMixin, TimestampMixin, Base):
    """Watches one number from a dashboard tile and emails members when a condition is met,
    e.g. "yesterday's revenue dropped more than 20%". Checks re-run the tile's saved SQL:
    no AI call."""

    __tablename__ = "alerts"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200))
    # Removing the tile from the dashboard removes its alerts.
    tile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("dashboard_tiles.id", ondelete="CASCADE"), index=True)
    column: Mapped[str | None] = mapped_column(String(200))  # None = first number in the first row
    condition: Mapped[str] = mapped_column(String(10))  # above | below | drops_by | rises_by
    threshold: Mapped[float] = mapped_column(Float)  # a value, or a percentage for drops_by/rises_by
    frequency: Mapped[str] = mapped_column(String(10))  # hourly | daily
    hour: Mapped[int | None] = mapped_column(Integer)  # daily: local hour in `timezone`
    timezone: Mapped[str] = mapped_column(String(64), default="Africa/Addis_Ababa")
    recipient_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)  # members' user ids
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_value: Mapped[float | None] = mapped_column(Float)  # what drops_by/rises_by compare against
    # above/below: True while the condition holds, so people are emailed once when it
    # starts, not on every check while it stays true.
    triggered: Mapped[bool] = mapped_column(Boolean, default=False)
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class AlertEvent(IdMixin, TimestampMixin, Base):
    """One time an alert fired: shown as the alert's history."""

    __tablename__ = "alert_events"

    alert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    value: Mapped[float] = mapped_column(Float)
    previous_value: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str] = mapped_column(Text)
    notified: Mapped[int] = mapped_column(Integer, default=0)  # emails sent
