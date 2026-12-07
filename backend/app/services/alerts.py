"""Alerts: watch one number from a dashboard tile and email members when a condition is met.

Conditions:
- above / below: the number is above / below a limit. People are emailed once when that
  STARTS being true (not on every check while it stays true); the alert re-arms when the
  number is back on the right side.
- drops_by / rises_by: the number fell / rose by at least N percent since the previous check.
  Every such change notifies: each check compares a new period with the one before.

Checks re-run the tile's saved, validated SQL (no AI call), on the same schedulers as
reports (see services/reports.py): the cron endpoint and the in-process loop.
"""

import html
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.email import EmailError, send_email
from app.core.security import create_unsubscribe_token
from app.models import Alert, AlertEvent, DashboardTile, Membership, Organization, User
from app.services.dashboard import TileData, TileError, run_tile_for_org
from app.services.reports import (
    ReportError,
    ScheduleSpec,
    access_of,
    format_value,
    is_number,
    next_run,
    org_members,
    validate_spec,
)

log = logging.getLogger("insightbi.alerts")

CONDITIONS = ("above", "below", "drops_by", "rises_by")
FREQUENCIES = ("hourly", "daily")
MAX_ALERTS_PER_ORG = 20
MAX_RECIPIENTS = 20
CHECK_NOW_COOLDOWN = timedelta(seconds=30)
MAX_DUE_PER_RUN = 100
EVENTS_SHOWN = 10


class AlertError(Exception):
    """A user-facing problem (validation, not found, limits, tile without a number...)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------- reading the number ----------

@dataclass
class NumberChoice:
    column: str
    value: float


def numbers_in(data: TileData) -> list[NumberChoice]:
    """The numeric cells of the tile's FIRST row: what an alert can watch."""
    if not data.rows:
        return []
    return [NumberChoice(c, float(v)) for c, v in zip(data.columns, data.rows[0]) if is_number(v)]


def read_value(data: TileData, column: str | None) -> float:
    choices = numbers_in(data)
    if not choices:
        raise AlertError("The tile returned no number to watch (it has no rows, or no numeric column)")
    if column is None:
        return choices[0].value
    for choice in choices:
        if choice.column == column:
            return choice.value
    raise AlertError(f"The tile no longer has a numeric column '{column}'")


def tile_numbers(db: Session, membership: Membership, tile_id: uuid.UUID) -> tuple[DashboardTile, list[NumberChoice]]:
    """For the form: which numbers a tile offers, with their current values."""
    tile = _tile(db, membership.organization_id, tile_id)
    try:
        return tile, numbers_in(run_tile_for_org(db, membership.organization_id, tile))
    except TileError as exc:
        raise AlertError(str(exc), 409)


# ---------- the condition ----------

def _pct(change: float, base: float) -> float:
    return abs(change) / abs(base) * 100


def evaluate(condition: str, threshold: float, value: float, previous: float | None) -> bool:
    if condition == "above":
        return value > threshold
    if condition == "below":
        return value < threshold
    if previous is None or previous == 0:  # nothing to compare with yet
        return False
    if condition == "drops_by":
        return value < previous and _pct(previous - value, previous) >= threshold
    return value > previous and _pct(value - previous, previous) >= threshold  # rises_by


def describe_condition(condition: str, threshold: float) -> str:
    limit = format_value(threshold)
    return {
        "above": f"goes above {limit}",
        "below": f"goes below {limit}",
        "drops_by": f"drops by {limit}% or more",
        "rises_by": f"rises by {limit}% or more",
    }[condition]


def _subject(title: str) -> str:
    """Tile titles are often the question asked: 'The answer to "How many orders...?"' reads
    better than '"How many orders...?" is 11,044'."""
    title = title.strip()
    return f'The answer to "{title}"' if title.endswith("?") else title


def message_for(alert: Alert, title: str, value: float, previous: float | None) -> str:
    title = _subject(title)
    now = format_value(value)
    if alert.condition in ("above", "below"):
        side = "above" if alert.condition == "above" else "below"
        return f"{title} is {now}, {side} your limit of {format_value(alert.threshold)}."
    moved = "dropped" if alert.condition == "drops_by" else "rose"
    pct = _pct(value - previous, previous)
    return (f"{title} {moved} {pct:.1f}%, from {format_value(previous)} to {now} "
            f"(your limit: {format_value(alert.threshold)}%).")


# ---------- schedule ----------

def next_check(alert: Alert, after: datetime) -> datetime:
    if alert.frequency == "hourly":
        return after.astimezone(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return next_run(ScheduleSpec("daily", alert.hour or 0, timezone=alert.timezone), after)


def describe_schedule(alert: Alert) -> str:
    if alert.frequency == "hourly":
        return "Checked every hour"
    return f"Checked every day at {alert.hour or 0:02d}:00 ({alert.timezone})"


# ---------- managing alerts ----------

def _tile(db: Session, organization_id: uuid.UUID, tile_id: uuid.UUID) -> DashboardTile:
    tile = db.scalar(
        select(DashboardTile).where(DashboardTile.id == tile_id, DashboardTile.organization_id == organization_id)
    )
    if tile is None:
        raise AlertError("That tile is not on your dashboard", 404)
    return tile


def list_alerts(db: Session, membership: Membership) -> list[Alert]:
    return list(
        db.scalars(select(Alert).where(Alert.organization_id == membership.organization_id).order_by(Alert.created_at))
    )


def get_alert(db: Session, membership: Membership, alert_id: uuid.UUID) -> Alert:
    alert = db.scalar(
        select(Alert).where(Alert.id == alert_id, Alert.organization_id == membership.organization_id)
    )
    if alert is None:
        raise AlertError("Alert not found", 404)
    return alert


def recent_events(db: Session, alert: Alert, limit: int = EVENTS_SHOWN) -> list[AlertEvent]:
    return list(
        db.scalars(
            select(AlertEvent).where(AlertEvent.alert_id == alert.id).order_by(AlertEvent.created_at.desc()).limit(limit)
        )
    )


def save_alert(
    db: Session,
    membership: Membership,
    *,
    name: str,
    tile_id: uuid.UUID,
    column: str | None,
    condition: str,
    threshold: float,
    frequency: str,
    hour: int | None,
    timezone: str,
    recipient_ids: list[uuid.UUID],
    enabled: bool = True,
    alert: Alert | None = None,
) -> Alert:
    """Creates an alert, or replaces the settings of `alert`."""
    if condition not in CONDITIONS:
        raise AlertError("Condition must be above, below, drops_by or rises_by")
    if frequency not in FREQUENCIES:
        raise AlertError("Check hourly or daily")
    if condition in ("drops_by", "rises_by") and not 0 < threshold <= 1000:
        raise AlertError("The percentage must be between 0 and 1000")
    if frequency == "daily":  # reuse the report rules for hour and time zone
        try:
            validate_spec(ScheduleSpec("daily", hour if hour is not None else -1, timezone=timezone))
        except ReportError as exc:
            raise AlertError(str(exc))
    _tile(db, membership.organization_id, tile_id)
    people = list(dict.fromkeys(recipient_ids))
    if not people:
        raise AlertError("Choose at least one person to notify")
    if len(people) > MAX_RECIPIENTS:
        raise AlertError(f"At most {MAX_RECIPIENTS} people per alert")
    if not set(people) <= {u.id for u in org_members(db, membership.organization_id)}:
        raise AlertError("Alerts can only be sent to members of your organization")

    if alert is None:
        count = db.scalar(
            select(func.count()).select_from(Alert).where(Alert.organization_id == membership.organization_id)
        )
        if count >= MAX_ALERTS_PER_ORG:
            raise AlertError(f"At most {MAX_ALERTS_PER_ORG} alerts per organization", 403)
        alert = Alert(organization_id=membership.organization_id, created_by_id=membership.user_id)
        db.add(alert)
    # A different number or rule means old state no longer applies.
    if (alert.tile_id, alert.column, alert.condition, alert.threshold) != (tile_id, column, condition, threshold):
        alert.last_value, alert.triggered = None, False
    alert.name = name.strip()[:200] or "Alert"
    alert.tile_id, alert.column, alert.condition, alert.threshold = tile_id, column or None, condition, threshold
    alert.frequency = frequency
    alert.hour = hour if frequency == "daily" else None
    alert.timezone = timezone
    alert.recipient_ids = [str(p) for p in people]
    alert.enabled = enabled
    alert.next_check_at = next_check(alert, datetime.now(UTC)) if enabled else None
    db.commit()
    db.refresh(alert)
    return alert


def delete_alert(db: Session, alert: Alert) -> None:
    db.delete(alert)
    db.commit()


# ---------- checking and notifying ----------

def _recipients(db: Session, alert: Alert) -> list[User]:
    wanted = set(alert.recipient_ids)
    return [u for u in org_members(db, alert.organization_id) if str(u.id) in wanted and u.email_verified_at is not None]


def render_email(org_name: str, alert: Alert, message: str, recipient: User) -> tuple[str, str, str]:
    base = get_settings().frontend_url.rstrip("/")
    dashboard_link, alerts_link = f"{base}/dashboard", f"{base}/alerts"
    token = create_unsubscribe_token(recipient.id, "alert", alert.id)
    unsubscribe_link = f"{base}/unsubscribe?token={token}"
    rule = f"Alert when the number {describe_condition(alert.condition, alert.threshold)}"
    subject = f"Alert: {alert.name} ({org_name})"
    text = (f"{alert.name} ({org_name})\n\n{message}\n\n{rule}. {describe_schedule(alert)}.\n\n"
            f"Open the dashboard: {dashboard_link}\nManage alerts: {alerts_link}\nUnsubscribe: {unsubscribe_link}")
    e = html.escape
    body = f"""<!DOCTYPE html>
<html><body style="margin:0;padding:24px;background:#f6f7f9;font-family:Arial,Helvetica,sans-serif;color:#111318">
  <table role="presentation" width="100%" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e4e6eb;border-radius:12px">
    <tr><td style="padding:28px">
      <p style="margin:0;font-size:13px;color:#b54708;font-weight:bold">ALERT · {e(org_name)}</p>
      <h1 style="margin:4px 0 16px;font-size:20px">{e(alert.name)}</h1>
      <p style="margin:0;padding:14px 16px;background:#fffaeb;border:1px solid #fedf89;border-radius:8px;font-size:15px">{e(message)}</p>
      <p style="margin:16px 0 0;font-size:13px;color:#52555e">{e(rule)}. {e(describe_schedule(alert))}.</p>
      <p style="margin:24px 0 0">
        <a href="{e(dashboard_link, quote=True)}" style="display:inline-block;background:#2a78d6;color:#ffffff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:bold">Open the dashboard</a>
      </p>
      <p style="margin:24px 0 0;font-size:12px;color:#868a94">You get this because you are a member of {e(org_name)}.
        <a href="{e(alerts_link, quote=True)}" style="color:#868a94">Manage alerts</a> ·
        <a href="{e(unsubscribe_link, quote=True)}" style="color:#868a94">Unsubscribe from this alert</a></p>
    </td></tr>
  </table>
</body></html>"""
    return subject, text, body


def _notify(db: Session, alert: Alert, message: str, tile: DashboardTile) -> tuple[int, list[str]]:
    org = db.get(Organization, alert.organization_id)
    sent, errors = 0, []
    recipients = _recipients(db, alert)
    access = access_of(db, alert.organization_id, recipients)
    for user in recipients:
        restrictions = access.get(user.id)
        if restrictions is None or restrictions.blocks(tile.sql):
            continue  # the number comes from columns this person can't see
        subject, text, body = render_email(org.name if org else "Your organization", alert, message, user)
        try:
            send_email(user.email, subject, text, body)
            sent += 1
        except EmailError as exc:
            log.error("Alert %s to user %s failed: %s", alert.id, user.id, exc)
            errors.append(f"{user.email}: {exc}")
    return sent, errors


@dataclass
class CheckResult:
    value: float | None
    fired: bool
    message: str | None = None
    error: str | None = None


def check_alert(db: Session, alert: Alert, now: datetime | None = None) -> CheckResult:
    """Reads the number, applies the rule, notifies if it fires. Does not commit."""
    now = now or datetime.now(UTC)
    alert.last_checked_at = now
    tile = db.get(DashboardTile, alert.tile_id)
    try:
        if tile is None:
            raise AlertError("The tile was removed from the dashboard")
        value = read_value(run_tile_for_org(db, alert.organization_id, tile), alert.column)
    except (AlertError, TileError) as exc:
        alert.last_error = str(exc)  # state is kept: a broken check is not a change in the data
        return CheckResult(None, False, error=str(exc))

    previous = alert.last_value
    hit = evaluate(alert.condition, alert.threshold, value, previous)
    level = alert.condition in ("above", "below")
    fires = hit and not (level and alert.triggered)  # level rules: only when it starts being true
    alert.triggered = hit if level else False
    alert.last_value = value
    alert.last_error = None
    if not fires:
        return CheckResult(value, False)

    message = message_for(alert, tile.title, value, previous)
    sent, errors = _notify(db, alert, message, tile)
    db.add(AlertEvent(alert_id=alert.id, value=value, previous_value=previous, message=message, notified=sent))
    alert.last_triggered_at = now
    if errors:
        alert.last_error = "; ".join(errors)[:1000]
    elif sent == 0:
        alert.last_error = ("Fired, but nobody was emailed (recipients left, unsubscribed, are unconfirmed "
                            "or can't see its data)")
    return CheckResult(value, True, message)


def check_now(db: Session, alert: Alert) -> CheckResult:
    """'Check now' button: same as a scheduled check; the schedule is unchanged."""
    if alert.last_checked_at and datetime.now(UTC) - alert.last_checked_at < CHECK_NOW_COOLDOWN:
        raise AlertError("This alert was just checked. Wait a few seconds.", 429)
    result = check_alert(db, alert)
    db.commit()
    return result


def run_due_alerts(db: Session, now: datetime | None = None) -> int:
    """Checks every enabled alert whose time has come, one at a time (FOR UPDATE SKIP LOCKED,
    like reports): returns how many were checked."""
    checked = 0
    while checked < MAX_DUE_PER_RUN:
        current = now or datetime.now(UTC)
        alert = db.scalar(
            select(Alert)
            .where(Alert.enabled.is_(True), Alert.next_check_at <= current)
            .order_by(Alert.next_check_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if alert is None:
            break
        alert_id, upcoming = alert.id, next_check(alert, current)
        alert.next_check_at = upcoming
        try:
            check_alert(db, alert, current)
        except Exception as exc:  # one broken alert must not stop the others
            log.exception("Alert %s failed", alert_id)
            db.rollback()
            alert = db.get(Alert, alert_id)
            alert.next_check_at = upcoming
            alert.last_error = f"Could not check: {exc}"[:1000]
        db.commit()
        checked += 1
    return checked
