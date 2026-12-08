"""Dataset versions: upload a newer file for a dataset and keep its earlier data.

The dataset keeps its id and table name, so dashboard tiles, History, alerts, reports and
column permissions keep working. The replaced rows move to the organization's history schema
(`org_<id>_history`), which the AI's read-only role can't reach; the latest MAX_KEPT_VERSIONS
earlier versions keep their rows and can be restored.
"""

import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ai.executor import ensure_reader_role
from app.ai.schema_context import profile_columns
from app.ai.sql_guard import uses_hidden
from app.core.identifiers import assert_identifier, org_history_schema_name, org_reader_role
from app.models import DashboardTile, Dataset, DatasetVersion, Membership
from app.services.ingestion import _write_table, prepare_dataframe, read_file

MAX_KEPT_VERSIONS = 5  # earlier versions whose rows are kept (older ones keep only their details)
PREVIEW_ROWS = 20
# Changing between these doesn't change how the column is used in a query.
_SAME_KIND = {"integer": "number", "number": "number", "date": "date", "datetime": "date"}


class VersionError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Changes:
    """What a new upload changes, shown before replacing the data."""

    old_rows: int
    new_rows: int
    added: list[str] = field(default_factory=list)  # original (readable) column names
    removed: list[str] = field(default_factory=list)
    retyped: list[dict[str, str]] = field(default_factory=list)  # {"column", "old", "new"}
    affected_tiles: list[str] = field(default_factory=list)  # dashboard tiles reading removed columns


def compare(db: Session, dataset: Dataset, new_columns: list[dict], new_rows: int) -> Changes:
    old = {c["name"]: c for c in dataset.columns}
    new = {c["name"]: c for c in new_columns}
    changes = Changes(old_rows=dataset.row_count, new_rows=new_rows)
    changes.added = [c.get("original_name", n) for n, c in new.items() if n not in old]
    removed = [n for n in old if n not in new]
    changes.removed = [old[n].get("original_name", n) for n in removed]
    for name in old.keys() & new.keys():
        before, after = old[name]["type"], new[name]["type"]
        if _SAME_KIND.get(before, before) != _SAME_KIND.get(after, after):
            changes.retyped.append({"column": old[name].get("original_name", name), "old": before, "new": after})
    changes.retyped.sort(key=lambda r: r["column"])
    if removed:
        tiles = db.scalars(select(DashboardTile).where(DashboardTile.organization_id == dataset.organization_id))
        gone = {dataset.table_name.lower(): {n.lower() for n in removed}}
        changes.affected_tiles = [t.title for t in tiles if uses_hidden(t.sql, gone, star=False)]
    return changes


def _load(filename: str, content: bytes):
    df = read_file(filename, content)
    return prepare_dataframe(df)


def check_upload(db: Session, dataset: Dataset, filename: str, content: bytes) -> Changes:
    """What uploading this file would change (nothing is written)."""
    _ensure_file_dataset(dataset)
    df, labels, _ = _load(filename, content)
    return compare(db, dataset, labels, len(df))


def _ensure_file_dataset(dataset: Dataset) -> None:
    if dataset.connection_id is not None:
        raise VersionError("This dataset is imported from a database. Use Sync on the Connections page to refresh it.")


def _current(db: Session, dataset: Dataset) -> DatasetVersion:
    """The row describing the data in the dataset's table now (created if missing)."""
    row = db.scalar(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id,
                                                 DatasetVersion.version == dataset.version))
    if row is None:
        row = DatasetVersion(dataset_id=dataset.id, version=dataset.version, created_by_id=dataset.created_by_id,
                             source_filename=dataset.source_filename, row_count=dataset.row_count,
                             columns=dataset.columns)
        db.add(row)
    return row


def _archive_current(db: Session, dataset: Dataset) -> None:
    """Moves the dataset's table to the history schema, out of the AI's reach."""
    conn = db.connection()
    schema = assert_identifier(dataset.schema_name)
    table = assert_identifier(dataset.table_name)
    history = assert_identifier(org_history_schema_name(dataset.organization_id))
    archive = assert_identifier(f"d_{dataset.id.hex}_v{dataset.version}")
    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{history}"'))
    conn.execute(text(f'DROP TABLE IF EXISTS "{history}"."{archive}"'))  # left over from a failed attempt
    conn.execute(text(f'ALTER TABLE "{schema}"."{table}" SET SCHEMA "{history}"'))
    conn.execute(text(f'ALTER TABLE "{history}"."{table}" RENAME TO "{archive}"'))
    role = assert_identifier(org_reader_role(dataset.organization_id))
    conn.execute(text(f'REVOKE ALL ON "{history}"."{archive}" FROM "{role}"'))
    _current(db, dataset).archive_table = archive


def _new_version(db: Session, membership: Membership, dataset: Dataset, filename: str,
                 restored_from: int | None = None) -> DatasetVersion:
    """Records the data now in the dataset's table as the next version."""
    visible = {c["name"] for c in dataset.columns}
    dataset.restricted_columns = {c: ids for c, ids in (dataset.restricted_columns or {}).items() if c in visible}
    dataset.version += 1
    dataset.source_filename = filename[:255]
    row = DatasetVersion(dataset_id=dataset.id, version=dataset.version, created_by_id=membership.user_id,
                         source_filename=dataset.source_filename, row_count=dataset.row_count,
                         columns=dataset.columns, restored_from=restored_from)
    db.add(row)
    db.flush()
    _prune(db, dataset)
    return row


def _prune(db: Session, dataset: Dataset) -> None:
    """Drops the rows of earlier versions beyond MAX_KEPT_VERSIONS (their details stay)."""
    kept = db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id,
                                                   DatasetVersion.archive_table.is_not(None))
                      .order_by(DatasetVersion.version.desc()))
    history = assert_identifier(org_history_schema_name(dataset.organization_id))
    for old in list(kept)[MAX_KEPT_VERSIONS:]:
        db.execute(text(f'DROP TABLE IF EXISTS "{history}"."{assert_identifier(old.archive_table)}"'))
        old.archive_table = None


def replace_data(db: Session, membership: Membership, dataset: Dataset, filename: str, content: bytes,
                 allow_removed: bool = False) -> tuple[DatasetVersion, Changes]:
    """Makes the file the dataset's data; the previous data becomes an earlier version. One transaction."""
    _ensure_file_dataset(dataset)
    df, labels, sql_types = _load(filename, content)
    changes = compare(db, dataset, labels, len(df))
    if changes.removed and not allow_removed:
        raise VersionError(f"The new file has no {', '.join(changes.removed)} column"
                           f"{'s' if len(changes.removed) > 1 else ''}. Confirm to replace the data anyway.", 409)
    _archive_current(db, dataset)
    dataset.columns = _write_table(db.connection(), dataset.organization_id, dataset.table_name, df, sql_types, labels)
    dataset.row_count = len(df)
    version = _new_version(db, membership, dataset, Path(filename).name or "upload.csv")
    db.commit()
    return version, changes


def restore(db: Session, membership: Membership, dataset: Dataset, version_id: uuid.UUID) -> DatasetVersion:
    """Brings an earlier version's rows back as a new version (the history only grows)."""
    _ensure_file_dataset(dataset)
    old = db.scalar(select(DatasetVersion).where(DatasetVersion.id == version_id,
                                                 DatasetVersion.dataset_id == dataset.id))
    if old is None:
        raise VersionError("Version not found", 404)
    if old.version == dataset.version:
        raise VersionError("This is already the current data")
    if not old.archive_table:
        raise VersionError(f"The data of version {old.version} is no longer kept "
                           f"(only the last {MAX_KEPT_VERSIONS} versions are).", 410)
    history = assert_identifier(org_history_schema_name(dataset.organization_id))
    source = f'"{history}"."{assert_identifier(old.archive_table)}"'
    _archive_current(db, dataset)
    conn = db.connection()
    schema, table = assert_identifier(dataset.schema_name), assert_identifier(dataset.table_name)
    conn.execute(text(f'CREATE TABLE "{schema}"."{table}" AS TABLE {source}'))  # keeps the column types
    ensure_reader_role(conn, dataset.organization_id)
    labels = [{k: c[k] for k in ("name", "type", "original_name") if k in c} for c in old.columns]
    dataset.columns = profile_columns(conn, schema, table, labels)
    dataset.row_count = old.row_count
    version = _new_version(db, membership, dataset, old.source_filename, restored_from=old.version)
    db.commit()
    return version


def list_versions(db: Session, dataset: Dataset) -> list[DatasetVersion]:
    _current(db, dataset)
    db.flush()
    return list(db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id)
                           .order_by(DatasetVersion.version.desc())))


def preview(db: Session, dataset: Dataset, version_id: uuid.UUID) -> tuple[DatasetVersion, list[dict]]:
    """The first rows of an earlier version (owners and admins only: it has every column)."""
    old = db.scalar(select(DatasetVersion).where(DatasetVersion.id == version_id,
                                                 DatasetVersion.dataset_id == dataset.id))
    if old is None:
        raise VersionError("Version not found", 404)
    if old.version == dataset.version:
        table = f'"{assert_identifier(dataset.schema_name)}"."{assert_identifier(dataset.table_name)}"'
    elif old.archive_table:
        history = assert_identifier(org_history_schema_name(dataset.organization_id))
        table = f'"{history}"."{assert_identifier(old.archive_table)}"'
    else:
        raise VersionError(f"The data of version {old.version} is no longer kept.", 410)
    rows = db.execute(text(f"SELECT * FROM {table} LIMIT :n"), {"n": PREVIEW_ROWS})
    return old, [dict(r._mapping) for r in rows]
