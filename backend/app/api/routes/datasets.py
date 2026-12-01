import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status
from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select

from app.api.deps import CurrentMembership, DataManager, DbSession
from app.core.config import get_settings
from app.models import Dataset, Membership
from app.schemas.dataset import DatasetOut, DatasetPreview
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


@router.post("/upload", response_model=DatasetOut, status_code=status.HTTP_201_CREATED)
async def upload_dataset(
    db: DbSession,
    membership: DataManager,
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
        return ingest_file(db, membership, file.filename or "upload.csv", content, name)
    except IngestionError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))


@router.get("", response_model=list[DatasetOut])
def list_datasets(db: DbSession, membership: CurrentMembership) -> list[Dataset]:
    return list(
        db.scalars(
            select(Dataset)
            .where(Dataset.organization_id == membership.organization_id)
            .order_by(Dataset.created_at.desc())
        )
    )


@router.get("/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: uuid.UUID, db: DbSession, membership: CurrentMembership) -> Dataset:
    return _get_org_dataset(db, membership, dataset_id)


@router.get("/{dataset_id}/preview", response_model=DatasetPreview)
def preview_dataset(
    dataset_id: uuid.UUID,
    db: DbSession,
    membership: CurrentMembership,
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
) -> DatasetPreview:
    dataset = _get_org_dataset(db, membership, dataset_id)
    rows = jsonable_encoder(preview_rows(db, dataset, limit))
    return DatasetPreview(dataset=DatasetOut.model_validate(dataset), rows=rows)


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_dataset(dataset_id: uuid.UUID, db: DbSession, membership: DataManager) -> None:
    delete_dataset(db, _get_org_dataset(db, membership, dataset_id))
