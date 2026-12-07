import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.deps import Audit, CurrentMembership, DbSession
from app.models import Organization
from app.services import exports as svc

router = APIRouter(prefix="/export", tags=["export"])

Format = Annotated[Literal["xlsx", "pdf", "pptx"], Query(description="xlsx (Excel), pdf or pptx (PowerPoint)")]


def _file(content: bytes, fmt: str, title: str) -> Response:
    return Response(content, media_type=svc.FORMATS[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{svc.filename(title, fmt)}"'})


def _subtitle(db: DbSession, membership: CurrentMembership) -> str:
    org = db.get(Organization, membership.organization_id)
    return f"{org.name if org else 'InsightBI'} · exported {datetime.now(UTC):%Y-%m-%d %H:%M} UTC"


@router.get("/answer/{log_id}", response_class=Response)
def export_answer(log_id: uuid.UUID, format: Format, db: DbSession, membership: CurrentMembership,
                  record: Audit) -> Response:
    """An answer (table, chart, explanation) as a file; its query is re-run on the latest data."""
    try:
        section = svc.answer_section(db, membership, log_id)
        content = svc.render(format, section.title, _subtitle(db, membership), [section])
    except svc.ExportError as exc:
        raise HTTPException(exc.status, str(exc))
    record("export.answer", None, section.title, format=format, rows=len(section.rows))
    return _file(content, format, section.title)


@router.get("/dashboard", response_class=Response)
def export_dashboard(format: Format, db: DbSession, membership: CurrentMembership, record: Audit) -> Response:
    """Every dashboard tile: a sheet each (Excel), a page each (PDF) or slides (PowerPoint)."""
    try:
        sections = svc.dashboard_sections(db, membership)
        content = svc.render(format, "Dashboard", _subtitle(db, membership), sections)
    except svc.ExportError as exc:
        raise HTTPException(exc.status, str(exc))
    record("export.dashboard", None, "Dashboard", format=format, tiles=len(sections))
    return _file(content, format, "dashboard")
