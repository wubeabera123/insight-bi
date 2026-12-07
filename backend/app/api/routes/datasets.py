import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select

from app.api.deps import Audit, CurrentMembership, DataManager, DbSession
from app.core.config import get_settings
from app.models import Dataset, Membership
from app.schemas.dataset import ColumnAccessIn, DatasetOut, DatasetPreview
from app.services.access import AccessError, hidden_columns, set_restricted_columns, sees_everything, view_of
from app.services.ingestion import (
    IngestionError,
    delete_dataset,
    ingest_file,
    preview_rows,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])


def _get_org_dataset(db: DbSession, membership: Membership, dataset_id: uuid.UUID) -> Dataset:
    """Loads a dataset ONLY if it belongs to the caller's organization."""
    dataset = db.scalar(
        select(Dataset).where(
            Dataset.id == dataset_id,
            Dataset.organization_id == membership.organization_id,
        )
    )
    if dataset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found")
    return dataset


def _out(membership: Membership, dataset: Dataset) -> DatasetOut:
    """The dataset as this person may see it (see services/access.py)."""
    if sees_everything(membership):
        return DatasetOut.model_validate(dataset)
    view = view_of(membership, dataset)
    return DatasetOut.model_validate(view).model_copy(update={
        "restricted_columns": {}, "hidden_column_count": len(dataset.columns) - len(view.columns),
    })


@router.post("/upload", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    db: DbSession,
    membership: DataManager,
    record: Audit,
    file: Annotated[UploadFile, File(description=".csv or .xlsx file")],
    name: Annotated[str | None, Form(max_length=200)] = None,
) -> Dataset:
    """Upload a CSV/Excel file; it becomes a queryable table for your organization."""
    settings = get_settings()
    if settings.max_datasets_per_org:
        count = db.scalar(
            select(func.count()).select_from(Dataset).where(Dataset.organization_id == membership.organization_id)
        )
        if count >= settings.max_datasets_per_org:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Demo limit: at most {settings.max_datasets_per_org} datasets per organization. Delete one first.",
            )
    max_bytes = settings.max_upload_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"File is larger than {get_settings().max_upload_mb} MB",
        )
    try:
        dataset = ingest_file(db, membership, file.filename or "upload.csv", content, name)
    except IngestionError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    record("dataset.uploaded", dataset, dataset.name, file=dataset.source_filename, rows=dataset.row_count)
    return dataset


@router.get("", response_model=list[DatasetOut])
def list_datasets(db: DbSession, membership: CurrentMembership) -> list[DatasetOut]:
    datasets = db.scalars(
        select(Dataset)
        .where(Dataset.organization_id == membership.organization_id)
        .order_by(Dataset.created_at.desc())
    )
    return [_out(membership, d) for d in datasets]


@router.get("/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: uuid.UUID, db: DbSession, membership: CurrentMembership) -> DatasetOut:
    return _out(membership, _get_org_dataset(db, membership, dataset_id))


@router.get("/{dataset_id}/preview", response_model=DatasetPreview)
def preview_dataset(
    dataset_id: uuid.UUID,
    db: DbSession,
    membership: CurrentMembership,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DatasetPreview:
    dataset = _get_org_dataset(db, membership, dataset_id)
    hidden = hidden_columns(membership, dataset)
    rows = [{k: v for k, v in row.items() if k not in hidden} for row in preview_rows(db, dataset, limit)]
    return DatasetPreview(dataset=_out(membership, dataset), rows=jsonable_encoder(rows))


@router.put("/{dataset_id}/access", response_model=DatasetOut)
def set_column_access(
    dataset_id: uuid.UUID, data: ColumnAccessIn, db: DbSession, membership: DataManager, record: Audit
) -> DatasetOut:
    """Restrict columns (salaries, costs, phone numbers...): hidden from members except the
    listed ones, everywhere: Ask, the dashboard, reports, previews. Owners and admins see all."""
    dataset = _get_org_dataset(db, membership, dataset_id)
    before = dict(dataset.restricted_columns or {})
    try:
        dataset = set_restricted_columns(db, membership, dataset, data.restricted_columns)
    except AccessError as exc:
        raise HTTPException(exc.status, str(exc))
    if dataset.restricted_columns != before:
        record("dataset.access_changed", dataset, dataset.name,
               **{"from": _access_text(before), "to": _access_text(dataset.restricted_columns)})
    return _out(membership, dataset)


def _access_text(restricted: dict[str, list[str]]) -> str:
    """'salary_etb (1 member), discount' or 'nothing restricted'."""
    parts = [f"{c} ({len(p)} member{'s' if len(p) != 1 else ''})" if p else c for c, p in sorted(restricted.items())]
    return ", ".join(parts) or "nothing restricted"


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_dataset(dataset_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> None:
    dataset = _get_org_dataset(db, membership, dataset_id)
    delete_dataset(db, dataset)
    record("dataset.deleted", dataset, dataset.name, rows=dataset.row_count)
