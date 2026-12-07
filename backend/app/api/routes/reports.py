import hmac
import uuid
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status

from app.api.deps import Audit, DataManager, DbSession
from app.core.config import get_settings
from app.models import ReportSchedule
from app.schemas.reports import Recipient, ReportIn, ReportOut, SendResult, UnsubscribeIn, UnsubscribeOut
from app.services import reports as svc
from app.services.alerts import run_due_alerts

router = APIRouter(prefix="/reports", tags=["reports"])


def _http(exc: svc.ReportError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


def _out(db: DbSession, report: ReportSchedule) -> ReportOut:
    members = {str(u.id): u for u in svc.org_members(db, report.organization_id)}
    return ReportOut(
        id=report.id,
        name=report.name,
        frequency=report.frequency,
        hour=report.hour,
        weekday=report.weekday,
        day_of_month=report.day_of_month,
        timezone=report.timezone,
        schedule=svc.describe(svc.spec_of(report)),
        tile_ids=[uuid.UUID(t) for t in report.tile_ids],
        recipients=[
            Recipient(id=members[r].id, email=members[r].email, full_name=members[r].full_name)
            for r in report.recipient_ids if r in members
        ],
        enabled=report.enabled,
        next_run_at=report.next_run_at,
        last_sent_at=report.last_sent_at,
        last_error=report.last_error,
    )


def _save(data: ReportIn, db: DbSession, membership: DataManager, report: ReportSchedule | None = None) -> ReportOut:
    spec = svc.ScheduleSpec(data.frequency, data.hour, data.weekday, data.day_of_month, data.timezone)
    try:
        saved = svc.save_report(
            db, membership, name=data.name, spec=spec, tile_ids=data.tile_ids,
            recipient_ids=data.recipient_ids, enabled=data.enabled, report=report,
        )
    except svc.ReportError as exc:
        raise _http(exc)
    return _out(db, saved)


@router.get("", response_model=list[ReportOut])
def list_reports(db: DbSession, membership: DataManager) -> list[ReportOut]:
    """Scheduled email reports of your organization (owners and admins)."""
    return [_out(db, r) for r in svc.list_reports(db, membership)]


@router.get("/recipients", response_model=list[Recipient])
def recipients(db: DbSession, membership: DataManager) -> list[Recipient]:
    """Who can receive reports: the organization's members."""
    return [Recipient(id=u.id, email=u.email, full_name=u.full_name)
            for u in svc.org_members(db, membership.organization_id)]


@router.post("", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def create_report(data: ReportIn, db: DbSession, membership: DataManager, record: Audit) -> ReportOut:
    """Schedule dashboard tiles to be emailed daily, weekly or monthly (no AI cost: saved SQL re-runs)."""
    out = _save(data, db, membership)
    record("report.created", db.get(ReportSchedule, out.id), out.name, schedule=out.schedule)
    return out


@router.put("/{report_id}", response_model=ReportOut)
def update_report(
    report_id: uuid.UUID, data: ReportIn, db: DbSession, membership: DataManager, record: Audit
) -> ReportOut:
    try:
        report = svc.get_report(db, membership, report_id)
    except svc.ReportError as exc:
        raise _http(exc)
    out = _save(data, db, membership, report)
    record("report.updated", report, out.name, schedule=out.schedule, enabled=out.enabled)
    return out


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> None:
    try:
        report = svc.get_report(db, membership, report_id)
        svc.delete_report(db, report)
    except svc.ReportError as exc:
        raise _http(exc)
    record("report.deleted", report, report.name)


@router.post("/{report_id}/send", response_model=SendResult)
def send_now(report_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> SendResult:
    """Email the report right now (the schedule is unchanged)."""
    try:
        report = svc.get_report(db, membership, report_id)
        sent, errors = svc.send_now(db, report)
    except svc.ReportError as exc:
        raise _http(exc)
    record("report.sent", report, report.name, recipients=sent, failed=len(errors))
    return SendResult(sent=sent, errors=errors)


@router.post("/unsubscribe", response_model=UnsubscribeOut)
def unsubscribe(data: UnsubscribeIn, db: DbSession) -> UnsubscribeOut:
    """The link in each report and alert email (no sign-in needed: the signed token is the permission).
    POST, not GET, so email scanners that open links can't unsubscribe people."""
    try:
        report = svc.unsubscribe(db, data.token)
    except svc.ReportError as exc:
        raise _http(exc)
    return UnsubscribeOut(report=report.name)  # a report's or an alert's name


@router.post("/run-due", include_in_schema=False)
def run_due(db: DbSession, x_cron_secret: Annotated[str, Header()] = "") -> dict[str, int]:
    """Called by the scheduler (GitHub Actions / cron) every few minutes: sends due reports
    and checks due alerts."""
    secret = get_settings().cron_secret
    if not secret or not hmac.compare_digest(x_cron_secret.encode(), secret.encode()):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")  # don't advertise it
    return {"sent": svc.run_due_reports(db), "alerts_checked": run_due_alerts(db)}
