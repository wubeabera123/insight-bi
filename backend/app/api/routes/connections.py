import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import Audit, DataManager, DbSession
from app.models import DataConnection, Dataset
from app.schemas.connections import (
    ConnectionCreate,
    ConnectionOut,
    ConnectionParamsIn,
    ImportRequest,
    ImportResult,
    SourceTableOut,
    SyncResult,
    TestResult,
)
from app.schemas.dataset import DatasetOut
from app.services.connections import (
    ConnectionError_,
    ConnectionParams,
    SourceTable,
    create_connection,
    delete_connection,
    get_connection,
    import_tables,
    list_connections,
    list_tables,
    params_of,
    sync_connection,
)

# Owners/admins only: connections hold company credentials and create datasets.
router = APIRouter(prefix="/connections", tags=["connections"])


def _params(data: ConnectionParamsIn) -> ConnectionParams:
    return ConnectionParams(data.host, data.port, data.database, data.username, data.password, data.ssl_mode,
                            data.kind)


def _tables_out(tables: list[SourceTable]) -> list[SourceTableOut]:
    return [SourceTableOut(schema=t.schema, name=t.name, qualified=t.qualified, rows_estimate=t.rows_estimate) for t in tables]


def _out(db: DbSession, connection: DataConnection) -> ConnectionOut:
    count = db.scalar(select(func.count()).select_from(Dataset).where(Dataset.connection_id == connection.id))
    return ConnectionOut.model_validate(connection).model_copy(update={"dataset_count": count})


def _bad(exc: ConnectionError_) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if str(exc) == "Connection not found" else status.HTTP_400_BAD_REQUEST
    return HTTPException(code, str(exc))


@router.post("/test", response_model=TestResult)
def test_connection(data: ConnectionParamsIn, membership: DataManager) -> TestResult:
    """Try the credentials and list the tables, without saving anything."""
    try:
        return TestResult(ok=True, tables=_tables_out(list_tables(_params(data))))
    except ConnectionError_ as exc:
        raise _bad(exc)


@router.post("", response_model=ConnectionOut, status_code=status.HTTP_201_CREATED)
def add_connection(data: ConnectionCreate, db: DbSession, membership: DataManager, record: Audit) -> ConnectionOut:
    """Save a working connection (the password is stored encrypted)."""
    try:
        connection = create_connection(db, membership, data.name, _params(data))
    except ConnectionError_ as exc:
        raise _bad(exc)
    record("connection.added", connection, connection.name, kind=data.kind, host=data.host, database=data.database)
    return _out(db, connection)


@router.get("", response_model=list[ConnectionOut])
def connections(db: DbSession, membership: DataManager) -> list[ConnectionOut]:
    return [_out(db, c) for c in list_connections(db, membership)]


@router.get("/{connection_id}/tables", response_model=list[SourceTableOut])
def connection_tables(connection_id: uuid.UUID, db: DbSession, membership: DataManager) -> list[SourceTableOut]:
    try:
        return _tables_out(list_tables(params_of(get_connection(db, membership, connection_id))))
    except ConnectionError_ as exc:
        raise _bad(exc)


@router.post("/{connection_id}/import", response_model=ImportResult)
def import_from_connection(
    connection_id: uuid.UUID, data: ImportRequest, db: DbSession, membership: DataManager, record: Audit
) -> ImportResult:
    """Copy the chosen tables into InsightBI as datasets."""
    try:
        connection = get_connection(db, membership, connection_id)
        datasets, errors = import_tables(db, membership, connection, data.tables)
    except ConnectionError_ as exc:
        raise _bad(exc)
    for d in datasets:
        record("dataset.imported", d, d.name, connection=connection.name, table=d.source_table, rows=d.row_count)
    return ImportResult(datasets=[DatasetOut.model_validate(d) for d in datasets], errors=errors)


@router.post("/{connection_id}/sync", response_model=SyncResult)
def sync(connection_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> SyncResult:
    """Re-read every table imported from this connection (dataset ids stay the same)."""
    try:
        connection = get_connection(db, membership, connection_id)
        synced, errors = sync_connection(db, membership, connection)
    except ConnectionError_ as exc:
        raise _bad(exc)
    record("connection.synced", connection, connection.name, synced=synced, failed=len(errors))
    return SyncResult(synced=synced, errors=errors)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_connection(connection_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> None:
    """Delete the stored credentials. Imported datasets stay as static copies."""
    try:
        connection = get_connection(db, membership, connection_id)
        delete_connection(db, connection)
    except ConnectionError_ as exc:
        raise _bad(exc)
    record("connection.deleted", connection, connection.name)
