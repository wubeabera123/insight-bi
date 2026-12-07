import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import DataManager, DbSession
from app.models import AuditEvent
from app.schemas.audit import AuditCategoryOut, AuditEventOut
from app.services import audit as svc

router = APIRouter(prefix="/audit", tags=["audit"])

EXPORT_MAX = 10_000
Category = Annotated[str | None, Query(pattern=f"^({'|'.join(svc.CATEGORIES)})$")]


def _out(event: AuditEvent) -> AuditEventOut:
    return AuditEventOut(
        id=event.id, created_at=event.created_at, actor_id=event.actor_id, actor_name=event.actor_name,
        action=event.action, description=svc.describe(event), target_type=event.target_type,
        target_id=event.target_id, target_label=event.target_label, details=event.details,
        ip_address=event.ip_address,
    )


@router.get("", response_model=list[AuditEventOut])
def events(
    db: DbSession,
    membership: DataManager,
    category: Category = None,
    actor_id: uuid.UUID | None = None,
    before: datetime | None = None,
    before_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=svc.PAGE_MAX)] = 50,
) -> list[AuditEventOut]:
    """Who changed what in your organization, newest first (owners and admins).
    For the next page pass `before` and `before_id` = `created_at` and `id` of the last event you got."""
    return [_out(e) for e in svc.list_events(db, membership.organization_id, before=before, before_id=before_id,
                                             category=category, actor_id=actor_id, limit=limit)]


@router.get("/categories", response_model=list[AuditCategoryOut])
def categories(membership: DataManager) -> list[AuditCategoryOut]:
    """The kinds of events recorded, for filters."""
    return [AuditCategoryOut(category=c, actions={a: d for a, d in svc.ACTIONS.items() if a.startswith(f"{c}.")})
            for c in svc.CATEGORIES]


@router.get("/export", response_class=Response)
def export(
    db: DbSession, membership: DataManager, category: Category = None, actor_id: uuid.UUID | None = None
) -> Response:
    """The log as a CSV file (the latest 10,000 events matching the filters)."""
    rows: list[AuditEvent] = []
    while len(rows) < EXPORT_MAX:
        last = rows[-1] if rows else None
        page = svc.list_events(db, membership.organization_id, before=last and last.created_at,
                               before_id=last and last.id, category=category, actor_id=actor_id, limit=svc.PAGE_MAX)
        rows += page
        if len(page) < svc.PAGE_MAX:
            break
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Response(
        svc.to_csv(rows[:EXPORT_MAX]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit-log-{stamp}.csv"'},
    )
