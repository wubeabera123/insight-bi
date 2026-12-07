"""Scheduled email reports: dashboard tiles re-run on the latest data and emailed to members.

No AI call is involved: each tile re-runs its saved, validated SQL (see services/dashboard.py),
so a report costs nothing to send and shows the same numbers the dashboard shows.

Something has to wake up and send due reports. `run_due_reports` does that; it is called by
POST /api/reports/run-due (an external cron, e.g. the GitHub Actions workflow) and, if
REPORT_CHECK_INTERVAL_SECONDS is set, by a loop inside the API process. Each due report is
claimed with FOR UPDATE SKIP LOCKED, so two schedulers running at once never send twice.
"""

import html
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.email import EmailError, send_email
from app.core.security import create_unsubscribe_token, decode_unsubscribe_token
from app.models import Alert, DashboardTile, Dataset, Membership, Organization, ReportSchedule, User
from app.services.access import Restrictions, restrictions_for
from app.services.dashboard import TileData, TileError, run_tile_for_org

log = logging.getLogger("insightbi.reports")

FREQUENCIES = ("daily", "weekly", "monthly")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MAX_REPORTS_PER_ORG = 10
MAX_RECIPIENTS = 20
SEND_NOW_COOLDOWN = timedelta(seconds=60)
MAX_DUE_PER_RUN = 50
EMAIL_ROWS = 10  # rows of each table shown in the email; the dashboard has the rest
EMAIL_COLUMNS = 6


class ReportError(Exception):
    """A user-facing problem (validation, not found, limits...)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class ScheduleSpec:
    frequency: str
    hour: int
    weekday: int | None = None
    day_of_month: int | None = None
    timezone: str = "Africa/Addis_Ababa"


# ---------- when to send ----------

def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ReportError(f"Unknown time zone '{name}'")


def validate_spec(spec: ScheduleSpec) -> ScheduleSpec:
    if spec.frequency not in FREQUENCIES:
        raise ReportError("Frequency must be daily, weekly or monthly")
    if not 0 <= spec.hour <= 23:
        raise ReportError("Hour must be between 0 and 23")
    _zone(spec.timezone)
    if spec.frequency == "weekly":
        if spec.weekday is None or not 0 <= spec.weekday <= 6:
            raise ReportError("Choose the day of the week")
    if spec.frequency == "monthly":
        if spec.day_of_month is None or not 1 <= spec.day_of_month <= 28:
            raise ReportError("Choose a day of the month between 1 and 28")
    # Only keep the field the frequency uses.
    return ScheduleSpec(
        spec.frequency,
        spec.hour,
        spec.weekday if spec.frequency == "weekly" else None,
        spec.day_of_month if spec.frequency == "monthly" else None,
        spec.timezone,
    )


def next_run(spec: ScheduleSpec, after: datetime) -> datetime:
    """The first send time strictly after `after`, in UTC. Times are local to the schedule's
    time zone, so "every day at 8:00" stays 8:00 for the reader."""
    tz = _zone(spec.timezone)
    local = after.astimezone(tz)

    def at(day: date) -> datetime:
        return datetime(day.year, day.month, day.day, spec.hour, tzinfo=tz)

    if spec.frequency == "daily":
        candidate = at(local.date())
        if candidate <= local:
            candidate = at(local.date() + timedelta(days=1))
    elif spec.frequency == "weekly":
        days_ahead = (spec.weekday - local.weekday()) % 7
        candidate = at(local.date() + timedelta(days=days_ahead))
        if candidate <= local:
            candidate = at(local.date() + timedelta(days=days_ahead + 7))
    else:  # monthly; day_of_month <= 28 exists in every month
        candidate = at(local.date().replace(day=spec.day_of_month))
        if candidate <= local:
            year, month = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
            candidate = at(date(year, month, spec.day_of_month))
    return candidate.astimezone(UTC)


def describe(spec: ScheduleSpec) -> str:
    """'Every Monday at 08:00 (Africa/Addis_Ababa)'."""
    when = f"at {spec.hour:02d}:00 ({spec.timezone})"
    if spec.frequency == "daily":
        return f"Every day {when}"
    if spec.frequency == "weekly":
        return f"Every {WEEKDAYS[spec.weekday]} {when}"
    return f"Monthly on day {spec.day_of_month} {when}"


def spec_of(schedule: ReportSchedule) -> ScheduleSpec:
    return ScheduleSpec(schedule.frequency, schedule.hour, schedule.weekday, schedule.day_of_month, schedule.timezone)


# ---------- managing reports ----------

def org_members(db: Session, organization_id: uuid.UUID) -> list[User]:
    """Everyone who may receive this organization's reports."""
    return list(
        db.scalars(
            select(User)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.organization_id == organization_id)
            .order_by(User.full_name, User.email)
        )
    )


def list_reports(db: Session, membership: Membership) -> list[ReportSchedule]:
    return list(
        db.scalars(
            select(ReportSchedule)
            .where(ReportSchedule.organization_id == membership.organization_id)
            .order_by(ReportSchedule.created_at)
        )
    )


def get_report(db: Session, membership: Membership, report_id: uuid.UUID) -> ReportSchedule:
    report = db.scalar(
        select(ReportSchedule).where(
            ReportSchedule.id == report_id, ReportSchedule.organization_id == membership.organization_id
        )
    )
    if report is None:
        raise ReportError("Report not found", 404)
    return report


def _checked_ids(
    db: Session, organization_id: uuid.UUID, tile_ids: list[uuid.UUID], recipient_ids: list[uuid.UUID]
) -> tuple[list[str], list[str]]:
    """Tiles must be on this organization's dashboard; recipients must be its members."""
    tiles = list(dict.fromkeys(tile_ids))
    if tiles:
        found = set(
            db.scalars(
                select(DashboardTile.id).where(
                    DashboardTile.organization_id == organization_id, DashboardTile.id.in_(tiles)
                )
            )
        )
        if len(found) != len(tiles):
            raise ReportError("Some chosen tiles are not on your dashboard")
    people = list(dict.fromkeys(recipient_ids))
    if not people:
        raise ReportError("Choose at least one recipient")
    if len(people) > MAX_RECIPIENTS:
        raise ReportError(f"At most {MAX_RECIPIENTS} recipients per report")
    members = {u.id for u in org_members(db, organization_id)}
    if not set(people) <= members:
        raise ReportError("Reports can only be sent to members of your organization")
    return [str(t) for t in tiles], [str(p) for p in people]


def save_report(
    db: Session,
    membership: Membership,
    *,
    name: str,
    spec: ScheduleSpec,
    tile_ids: list[uuid.UUID],
    recipient_ids: list[uuid.UUID],
    enabled: bool = True,
    report: ReportSchedule | None = None,
) -> ReportSchedule:
    """Creates a report, or replaces the settings of `report`."""
    spec = validate_spec(spec)
    tiles, people = _checked_ids(db, membership.organization_id, tile_ids, recipient_ids)
    if report is None:
        count = db.scalar(
            select(func.count())
            .select_from(ReportSchedule)
            .where(ReportSchedule.organization_id == membership.organization_id)
        )
        if count >= MAX_REPORTS_PER_ORG:
            raise ReportError(f"At most {MAX_REPORTS_PER_ORG} scheduled reports per organization", 403)
        report = ReportSchedule(organization_id=membership.organization_id, created_by_id=membership.user_id)
        db.add(report)
    report.name = name.strip()[:200] or "Report"
    report.frequency, report.hour, report.weekday = spec.frequency, spec.hour, spec.weekday
    report.day_of_month, report.timezone = spec.day_of_month, spec.timezone
    report.tile_ids, report.recipient_ids, report.enabled = tiles, people, enabled
    report.next_run_at = next_run(spec, datetime.now(UTC)) if enabled else None
    db.commit()
    db.refresh(report)
    return report


def delete_report(db: Session, report: ReportSchedule) -> None:
    db.delete(report)
    db.commit()


def unsubscribe(db: Session, token: str) -> ReportSchedule | Alert:
    """Removes the token's recipient from the token's report or alert (clicking twice is fine)."""
    decoded = decode_unsubscribe_token(token)
    if decoded is None:
        raise ReportError("This unsubscribe link is invalid")
    user_id, kind, target_id = decoded
    target = db.get(ReportSchedule if kind == "report" else Alert, target_id)
    if target is None:
        raise ReportError(f"This {kind} no longer exists", 404)
    if str(user_id) in target.recipient_ids:
        target.recipient_ids = [r for r in target.recipient_ids if r != str(user_id)]
        db.commit()
    return target


# ---------- building and sending ----------

@dataclass
class Section:
    title: str
    data: TileData | None
    error: str | None = None


def access_of(db: Session, organization_id: uuid.UUID, users: list[User]) -> dict[uuid.UUID, Restrictions]:
    """Each person's column restrictions (column-level permissions), for sending them only what they may see."""
    memberships = {m.user_id: m for m in db.scalars(
        select(Membership).where(Membership.organization_id == organization_id))}
    datasets = list(db.scalars(select(Dataset).where(Dataset.organization_id == organization_id)))
    return {u.id: restrictions_for(memberships[u.id], datasets) for u in users if u.id in memberships}


def build_sections(db: Session, report: ReportSchedule, restrictions: Restrictions | None = None) -> list[Section]:
    query = select(DashboardTile).where(DashboardTile.organization_id == report.organization_id)
    if report.tile_ids:
        query = query.where(DashboardTile.id.in_([uuid.UUID(t) for t in report.tile_ids]))
    sections = []
    for tile in db.scalars(query.order_by(DashboardTile.position, DashboardTile.created_at)):
        try:
            sections.append(Section(tile.title, run_tile_for_org(db, report.organization_id, tile, restrictions)))
        except TileError as exc:
            sections.append(Section(tile.title, None, str(exc)))
    return sections


def format_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, (float, Decimal)):
        return f"{value:,.2f}" if value % 1 else f"{value:,.0f}"  # 2,125,226.40 / 2,587,525
    return str(value)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _label(column: str) -> str:
    return column.replace("_", " ").strip().capitalize()


def render_email(
    org_name: str, report: ReportSchedule, sections: list[Section], recipient: User, today: date
) -> tuple[str, str, str]:
    """Returns (subject, plain text, HTML). Every value from the data is HTML-escaped."""
    settings = get_settings()
    base = settings.frontend_url.rstrip("/")
    dashboard_link = f"{base}/dashboard"
    token = create_unsubscribe_token(recipient.id, "report", report.id)
    unsubscribe_link = f"{base}/unsubscribe?token={token}"
    when = describe(spec_of(report))
    subject = f"{report.name}: {org_name}, {today:%d %b %Y}"
    e = html.escape

    text_parts = [f"{report.name} ({org_name})", f"{today:%A, %d %B %Y}", ""]
    html_parts = []
    for s in sections:
        text_parts.append(s.title)
        html_parts.append(f'<h2 style="margin:24px 0 8px;font-size:15px">{e(s.title)}</h2>')
        if s.data is None:
            text_parts += [f"  Not available: {s.error}", ""]
            html_parts.append(f'<p style="margin:0;color:#b42318;font-size:13px">Not available: {e(s.error or "")}</p>')
            continue
        columns, rows = s.data.columns[:EMAIL_COLUMNS], [r[:EMAIL_COLUMNS] for r in s.data.rows[:EMAIL_ROWS]]
        if s.data.row_count == 1 and len(s.data.columns) == 1:  # a single number: show it big
            value = format_value(rows[0][0])
            text_parts += [f"  {value}", ""]
            html_parts.append(f'<p style="margin:0;font-size:28px;font-weight:bold">{e(value)}</p>')
            continue
        if not rows:
            text_parts += ["  No rows.", ""]
            html_parts.append('<p style="margin:0;color:#52555e;font-size:13px">No rows.</p>')
            continue
        for row in rows:
            text_parts.append("  " + " | ".join(format_value(v) for v in row))
        # Numbers right-aligned (header too), so digits line up.
        align = ["right" if is_number(rows[0][i]) else "left" for i in range(len(columns))]
        head = "".join(
            f'<th style="text-align:{a};padding:6px 8px;border-bottom:1px solid #e4e6eb;font-size:12px;color:#52555e">{e(_label(c))}</th>'
            for c, a in zip(columns, align)
        )
        body = "".join(
            "<tr>" + "".join(
                f'<td style="padding:6px 8px;border-bottom:1px solid #f0f1f4;font-size:13px;text-align:{a}">{e(format_value(v))}</td>'
                for v, a in zip(row, align)
            ) + "</tr>"
            for row in rows
        )
        html_parts.append(f'<table role="presentation" width="100%" style="border-collapse:collapse"><tr>{head}</tr>{body}</table>')
        if s.data.row_count > len(rows):
            hidden = s.data.row_count - len(rows)
            more = f"{hidden:,} more row{'s' if hidden > 1 else ''} on the dashboard"
            text_parts.append(f"  ...{more}")
            html_parts.append(f'<p style="margin:6px 0 0;font-size:12px;color:#868a94">{e(more)}</p>')
        text_parts.append("")
    if not sections:
        text_parts.append("This report has no tiles. Add answers to the dashboard first.")
        html_parts.append("<p>This report has no tiles. Add answers to the dashboard first.</p>")

    text_parts += [f"Open the dashboard: {dashboard_link}", "", f"{when}. Unsubscribe: {unsubscribe_link}"]
    body = f"""<!DOCTYPE html>
<html><body style="margin:0;padding:24px;background:#f6f7f9;font-family:Arial,Helvetica,sans-serif;color:#111318">
  <table role="presentation" width="100%" style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #e4e6eb;border-radius:12px">
    <tr><td style="padding:28px">
      <p style="margin:0;font-size:13px;color:#52555e">InsightBI · {e(org_name)}</p>
      <h1 style="margin:4px 0 0;font-size:20px">{e(report.name)}</h1>
      <p style="margin:4px 0 0;font-size:13px;color:#52555e">{today:%A, %d %B %Y} · numbers from the latest data</p>
      {"".join(html_parts)}
      <p style="margin:28px 0 0">
        <a href="{e(dashboard_link, quote=True)}" style="display:inline-block;background:#2a78d6;color:#ffffff;text-decoration:none;padding:10px 18px;border-radius:8px;font-weight:bold">Open the dashboard</a>
      </p>
      <p style="margin:24px 0 0;font-size:12px;color:#868a94">{e(when)}. You get this because you are a member of {e(org_name)}.
        <a href="{e(unsubscribe_link, quote=True)}" style="color:#868a94">Unsubscribe from this report</a></p>
    </td></tr>
  </table>
</body></html>"""
    return subject, "\n".join(text_parts), body


def _recipients(db: Session, report: ReportSchedule) -> list[User]:
    """Current members among the report's recipients, with a confirmed email address."""
    wanted = set(report.recipient_ids)
    return [
        u for u in org_members(db, report.organization_id)
        if str(u.id) in wanted and u.email_verified_at is not None
    ]


def deliver(db: Session, report: ReportSchedule) -> tuple[int, list[str]]:
    """Builds the report once and emails it to each recipient. Does not commit."""
    org = db.get(Organization, report.organization_id)
    recipients = _recipients(db, report)
    if not recipients:
        report.last_error = "No recipients: they left the organization, unsubscribed or haven't confirmed their email"
        return 0, [report.last_error]
    access = access_of(db, report.organization_id, recipients)
    built: dict[tuple, list[Section]] = {}  # once per group of people who see the same columns
    today = datetime.now(UTC).astimezone(_zone(report.timezone)).date()
    sent, errors = 0, []
    for user in recipients:
        restrictions = access.get(user.id, Restrictions())
        key = tuple(sorted((table, tuple(cols)) for table, cols in restrictions.visible.items()))
        if key not in built:
            built[key] = build_sections(db, report, restrictions or None)
        sections = built[key]
        subject, text, body = render_email(org.name if org else "Your organization", report, sections, user, today)
        try:
            send_email(user.email, subject, text, body)
            sent += 1
        except EmailError as exc:
            log.error("Report %s to user %s failed: %s", report.id, user.id, exc)
            errors.append(f"{user.email}: {exc}")
    report.last_sent_at = datetime.now(UTC) if sent else report.last_sent_at
    report.last_error = "; ".join(errors)[:1000] or None
    return sent, errors


def send_now(db: Session, report: ReportSchedule) -> tuple[int, list[str]]:
    """'Send now' button: the same email, immediately; the schedule is unchanged."""
    if report.last_sent_at and datetime.now(UTC) - report.last_sent_at < SEND_NOW_COOLDOWN:
        raise ReportError("This report was just sent. Wait a minute before sending it again.", 429)
    result = deliver(db, report)
    db.commit()
    return result


def run_due_reports(db: Session, now: datetime | None = None) -> int:
    """Sends every enabled report whose time has come, one at a time; returns how many ran.

    A report missed while the server was asleep is sent once, then scheduled from now:
    no burst of old reports after downtime.
    """
    ran = 0
    while ran < MAX_DUE_PER_RUN:
        current = now or datetime.now(UTC)
        report = db.scalar(
            select(ReportSchedule)
            .where(ReportSchedule.enabled.is_(True), ReportSchedule.next_run_at <= current)
            .order_by(ReportSchedule.next_run_at)
            .limit(1)
            .with_for_update(skip_locked=True)  # another scheduler may be sending it right now
        )
        if report is None:
            break
        report_id, upcoming = report.id, next_run(spec_of(report), current)
        report.next_run_at = upcoming
        try:
            deliver(db, report)
        except Exception as exc:  # one broken report must not stop the others
            log.exception("Report %s failed", report_id)
            db.rollback()
            report = db.get(ReportSchedule, report_id)
            report.next_run_at = upcoming  # never retry in a tight loop
            report.last_error = f"Could not build the report: {exc}"[:1000]
        db.commit()  # releases the lock
        ran += 1
    return ran
