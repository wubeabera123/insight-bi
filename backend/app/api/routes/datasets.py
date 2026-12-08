import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select

from app.api.deps import Audit, CurrentMembership, DataManager, DbSession
from app.core.config import get_settings
from app.models import Dataset, DatasetVersion, Membership, User
from app.schemas.dataset import (
    ColumnAccessIn,
    ColumnChangesOut,
    DatasetOut,
    DatasetPreview,
    DatasetVersionOut,
    ReplaceOut,
    VersionPreview,
)
from app.services import versions as versions_svc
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


async def _read_upload(file: UploadFile) -> bytes:
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            f"File is larger than {get_settings().max_upload_mb} MB")
    return content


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
    content = await _read_upload(file)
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


# ---------- versions: upload newer data, keep the earlier data ----------

def _version_out(db: DbSession, dataset: Dataset, v: DatasetVersion) -> DatasetVersionOut:
    user = db.get(User, v.created_by_id) if v.created_by_id else None
    return DatasetVersionOut(
        id=v.id, version=v.version, source_filename=v.source_filename, row_count=v.row_count,
        column_count=len(v.columns), created_at=v.created_at, restored_from=v.restored_from,
        created_by=(user.full_name or user.email) if user else None,
        current=v.version == dataset.version, kept=v.version == dataset.version or bool(v.archive_table),
    )


def _version_error(exc: versions_svc.VersionError) -> HTTPException:
    return HTTPException(exc.status, str(exc))


@router.post("/{dataset_id}/versions/check", response_model=ColumnChangesOut)
async def check_new_version(
    dataset_id: uuid.UUID,
    db: DbSession,
    membership: DataManager,
    file: Annotated[UploadFile, File(description=".csv or .xlsx file")],
) -> ColumnChangesOut:
    """What uploading this file would change (rows, added/removed columns, affected tiles). Writes nothing."""
    dataset = _get_org_dataset(db, membership, dataset_id)
    content = await _read_upload(file)
    try:
        changes = versions_svc.check_upload(db, dataset, file.filename or "upload.csv", content)
    except IngestionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except versions_svc.VersionError as exc:
        raise _version_error(exc)
    return ColumnChangesOut(**vars(changes))


@router.post("/{dataset_id}/versions", response_model=ReplaceOut, status_code=status.HTTP_201_CREATED)
async def upload_new_version(
    dataset_id: uuid.UUID,
    db: DbSession,
    membership: DataManager,
    record: Audit,
    file: Annotated[UploadFile, File(description=".csv or .xlsx file")],
    allow_removed: Annotated[bool, Form(description="Replace even if columns are missing from the new file")] = False,
) -> ReplaceOut:
    """Replace the dataset's data with a newer file. The dataset keeps its id, so dashboards, History
    and permissions keep working; the previous data is kept as an earlier version."""
    dataset = _get_org_dataset(db, membership, dataset_id)
    content = await _read_upload(file)
    try:
        version, changes = versions_svc.replace_data(db, membership, dataset, file.filename or "upload.csv",
                                                     content, allow_removed)
    except IngestionError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except versions_svc.VersionError as exc:
        db.rollback()
        raise _version_error(exc)
    record("dataset.replaced", dataset, dataset.name, version=version.version, file=version.source_filename,
           rows=version.row_count, previous_rows=changes.old_rows, added=changes.added, removed=changes.removed)
    return ReplaceOut(dataset=_out(membership, dataset), changes=ColumnChangesOut(**vars(changes)))


@router.get("/{dataset_id}/versions", response_model=list[DatasetVersionOut])
def list_versions(dataset_id: uuid.UUID, db: DbSession, membership: DataManager) -> list[DatasetVersionOut]:
    """Every upload of this dataset, newest first."""
    dataset = _get_org_dataset(db, membership, dataset_id)
    rows = versions_svc.list_versions(db, dataset)
    db.commit()  # the current version's row is created for datasets from before versions existed
    return [_version_out(db, dataset, v) for v in rows]


@router.get("/{dataset_id}/versions/{version_id}/preview", response_model=VersionPreview)
def preview_version(dataset_id: uuid.UUID, version_id: uuid.UUID, db: DbSession,
                    membership: DataManager) -> VersionPreview:
    dataset = _get_org_dataset(db, membership, dataset_id)
    try:
        version, rows = versions_svc.preview(db, dataset, version_id)
    except versions_svc.VersionError as exc:
        raise _version_error(exc)
    return VersionPreview(version=_version_out(db, dataset, version), rows=jsonable_encoder(rows))


@router.post("/{dataset_id}/versions/{version_id}/restore", response_model=DatasetOut)
def restore_version(dataset_id: uuid.UUID, version_id: uuid.UUID, db: DbSession, membership: DataManager,
                    record: Audit) -> DatasetOut:
    """Bring an earlier version's data back. It becomes a new version, so nothing is lost."""
    dataset = _get_org_dataset(db, membership, dataset_id)
    try:
        version = versions_svc.restore(db, membership, dataset, version_id)
    except versions_svc.VersionError as exc:
        db.rollback()
        raise _version_error(exc)
    record("dataset.restored", dataset, dataset.name, version=version.version, restored_from=version.restored_from,
           rows=version.row_count)
    return _out(membership, dataset)
