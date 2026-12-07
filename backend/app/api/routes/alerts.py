import uuid
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status

from app.api.deps import Audit, DataManager, DbSession
from app.models import Alert, DashboardTile
from app.schemas.alerts import AlertEventOut, AlertIn, AlertOut, CheckOut, NumberOut
from app.schemas.reports import Recipient
from app.services import alerts as svc
from app.services.reports import org_members

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _http(exc: svc.AlertError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


def _out(db: DbSession, alert: Alert) -> AlertOut:
    members = {str(u.id): u for u in org_members(db, alert.organization_id)}
    tile = db.get(DashboardTile, alert.tile_id)
    return AlertOut(
        id=alert.id,
        name=alert.name,
        tile_id=alert.tile_id,
        tile_title=tile.title if tile else "(removed tile)",
        column=alert.column,
        condition=alert.condition,
        threshold=alert.threshold,
        rule=svc.describe_condition(alert.condition, alert.threshold),
        frequency=alert.frequency,
        hour=alert.hour,
        timezone=alert.timezone,
        schedule=svc.describe_schedule(alert),
        recipients=[
            Recipient(id=members[r].id, email=members[r].email, full_name=members[r].full_name)
            for r in alert.recipient_ids if r in members
        ],
        enabled=alert.enabled,
        triggered=alert.triggered,
        last_value=alert.last_value,
        last_checked_at=alert.last_checked_at,
        next_check_at=alert.next_check_at,
        last_triggered_at=alert.last_triggered_at,
        last_error=alert.last_error,
        events=[
            AlertEventOut(value=e.value, previous_value=e.previous_value, message=e.message,
                          notified=e.notified, created_at=e.created_at)
            for e in svc.recent_events(db, alert)
        ],
    )


def _save(data: AlertIn, db: DbSession, membership: DataManager, alert: Alert | None = None) -> AlertOut:
    try:
        saved = svc.save_alert(db, membership, **data.model_dump(), alert=alert)
    except svc.AlertError as exc:
        raise _http(exc)
    return _out(db, saved)


@router.get("", response_model=list[AlertOut])
def list_alerts(db: DbSession, membership: DataManager) -> list[AlertOut]:
    """Your organization's alerts with their recent history (owners and admins)."""
    return [_out(db, a) for a in svc.list_alerts(db, membership)]


@router.get("/tiles/{tile_id}/numbers", response_model=list[NumberOut])
def tile_numbers(tile_id: uuid.UUID, db: DbSession, membership: DataManager) -> list[NumberOut]:
    """The numbers a dashboard tile offers (its first row's numeric columns), with current values."""
    try:
        _, numbers = svc.tile_numbers(db, membership, tile_id)
    except svc.AlertError as exc:
        raise _http(exc)
    return [NumberOut(**asdict(n)) for n in numbers]


@router.post("", response_model=AlertOut, status_code=status.HTTP_201_CREATED)
def create_alert(data: AlertIn, db: DbSession, membership: DataManager, record: Audit) -> AlertOut:
    """Email members when a dashboard number goes above/below a limit, or drops/rises by N%."""
    out = _save(data, db, membership)
    record("alert.created", db.get(Alert, out.id), out.name, rule=out.rule)
    return out


@router.put("/{alert_id}", response_model=AlertOut)
def update_alert(
    alert_id: uuid.UUID, data: AlertIn, db: DbSession, membership: DataManager, record: Audit
) -> AlertOut:
    try:
        alert = svc.get_alert(db, membership, alert_id)
    except svc.AlertError as exc:
        raise _http(exc)
    out = _save(data, db, membership, alert)
    record("alert.updated", alert, out.name, rule=out.rule, enabled=out.enabled)
    return out


@router.delete("/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_alert(alert_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> None:
    try:
        alert = svc.get_alert(db, membership, alert_id)
        svc.delete_alert(db, alert)
    except svc.AlertError as exc:
        raise _http(exc)
    record("alert.deleted", alert, alert.name)


@router.post("/{alert_id}/check", response_model=CheckOut)
def check_now(alert_id: uuid.UUID, db: DbSession, membership: DataManager) -> CheckOut:
    """Check right now (emails people if it fires); the schedule is unchanged."""
    try:
        result = svc.check_now(db, svc.get_alert(db, membership, alert_id))
    except svc.AlertError as exc:
        raise _http(exc)
    return CheckOut(**asdict(result))


@router.get("/recipients", response_model=list[Recipient], include_in_schema=False)
def recipients(db: DbSession, membership: DataManager) -> list[Recipient]:
    return [Recipient(id=u.id, email=u.email, full_name=u.full_name)
            for u in org_members(db, membership.organization_id)]
