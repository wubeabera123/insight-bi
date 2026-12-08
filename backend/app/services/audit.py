"""Audit log: who changed what in an organization, when, and from where.

Routes record events through the `Audit` dependency (app/api/deps.py) after a change
succeeded. Rows are append-only (database trigger, migration 0016).
"""

import csv
import io
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, User

# Every action the app records, grouped for the filter on the Audit log page.
ACTIONS: dict[str, str] = {
    "dataset.uploaded": "Uploaded a dataset",
    "dataset.imported": "Imported a dataset from a database",
    "dataset.deleted": "Deleted a dataset",
    "dataset.replaced": "Uploaded new data for a dataset",
    "dataset.restored": "Restored earlier data of a dataset",
    "dataset.access_changed": "Changed column access",
    "connection.added": "Added a database connection",
    "connection.synced": "Synced a database connection",
    "connection.deleted": "Removed a database connection",
    "tile.added": "Added a dashboard tile",
    "tile.renamed": "Renamed a dashboard tile",
    "tile.deleted": "Removed a dashboard tile",
    "report.created": "Created a scheduled report",
    "report.updated": "Changed a scheduled report",
    "report.deleted": "Deleted a scheduled report",
    "report.sent": "Sent a report now",
    "alert.created": "Created an alert",
    "alert.updated": "Changed an alert",
    "alert.deleted": "Deleted an alert",
    "glossary.added": "Added a glossary term",
    "glossary.updated": "Changed a glossary term",
    "glossary.deleted": "Deleted a glossary term",
    "member.invited": "Invited someone",
    "member.invitation_resent": "Resent an invitation",
    "member.invitation_revoked": "Revoked an invitation",
    "member.joined": "Joined the organization",
    "member.role_changed": "Changed a member's role",
    "member.removed": "Removed a member",
    "member.left": "Left the organization",
    "export.answer": "Exported an answer",
    "export.dashboard": "Exported the dashboard",
}
CATEGORIES = sorted({a.split(".")[0] for a in ACTIONS})
PAGE_MAX = 200


def actor_name(user: User | None) -> str:
    if user is None:
        return "System"
    return f"{user.full_name} <{user.email}>"[:200]


def record(
    db: Session,
    organization_id: uuid.UUID,
    actor: User | None,
    action: str,
    *,
    target_type: str | None = None,
    target_id: uuid.UUID | None = None,
    target_label: str | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditEvent:
    """Adds an event and commits it (the change it describes is already saved)."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown audit action: {action}")  # keeps the filter list complete
    event = AuditEvent(
        # The real moment, not Postgres now() (= transaction start, shared by events in one transaction).
        created_at=datetime.now(UTC),
        organization_id=organization_id, actor_id=actor.id if actor else None, actor_name=actor_name(actor),
        action=action, target_type=target_type, target_id=target_id,
        target_label=(target_label or "")[:300] or None, details=details or {}, ip_address=ip_address,
    )
    db.add(event)
    db.commit()
    return event


def list_events(
    db: Session,
    organization_id: uuid.UUID,
    *,
    before: datetime | None = None,
    before_id: uuid.UUID | None = None,
    category: str | None = None,
    actor_id: uuid.UUID | None = None,
    limit: int = 50,
) -> list[AuditEvent]:
    """Newest first. Next page: `before`/`before_id` = `created_at`/`id` of the last event shown
    (the id settles events with the same time, so paging never skips or repeats one)."""
    query = select(AuditEvent).where(AuditEvent.organization_id == organization_id)
    if before is not None and before_id is not None:
        query = query.where(or_(AuditEvent.created_at < before,
                                and_(AuditEvent.created_at == before, AuditEvent.id < before_id)))
    elif before is not None:
        query = query.where(AuditEvent.created_at < before)
    if category:
        query = query.where(AuditEvent.action.startswith(f"{category}."))
    if actor_id is not None:
        query = query.where(AuditEvent.actor_id == actor_id)
    query = query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    return list(db.scalars(query.limit(min(limit, PAGE_MAX))))


def describe(event: AuditEvent) -> str:
    """One readable line, e.g. 'Changed a member's role: Hana (member -> admin)'."""
    text = ACTIONS.get(event.action, event.action)
    if event.target_label:
        text += f": {event.target_label}"
    change = event.details.get("from"), event.details.get("to")
    if change[0] is not None and change[1] is not None:
        text += f" ({change[0]} -> {change[1]})"
    return text


def _cell(value: Any) -> Any:
    """Neutralises spreadsheet formulas: a dataset named '=HYPERLINK(...)' must stay text."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(events: list[AuditEvent]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["time_utc", "who", "action", "description", "target_type", "target_id", "ip_address"])
    for e in events:
        writer.writerow([_cell(v) for v in (
            e.created_at.isoformat(), e.actor_name, e.action, describe(e), e.target_type, e.target_id, e.ip_address,
        )])
    return out.getvalue()
