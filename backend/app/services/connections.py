"""Company database connections: list tables, import them as datasets, keep them in sync.

Tables are COPIED into the organization's own schema (an "extract"), not queried in
place: every InsightBI feature then works on them unchanged, and AI-written SQL never
runs on the company's production database. Only plain `SELECT * ... LIMIT` reads do.

The source session is forced read-only with a statement timeout, and we connect to
the IP we checked against the SSRF guard (see app.core.network).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import pandas as pd
import psycopg
from psycopg import sql
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import DecryptionError, decrypt, encrypt
from app.core.network import BlockedHostError, resolve_public_host
from app.models import DataConnection, Dataset, Membership
from app.services.ingestion import MAX_ROWS, IngestionError, ingest_dataframe, replace_dataset_data

SSL_MODES = ("disable", "prefer", "require", "verify-ca", "verify-full")
MAX_TABLES_LISTED = 500
MAX_TABLES_PER_IMPORT = 10
MAX_CONNECTIONS_PER_ORG = 10
SOURCE_STATEMENT_TIMEOUT_MS = 60_000


class ConnectionError_(Exception):
    """A user-facing problem: bad credentials, unreachable host, blocked address, unknown table."""


@dataclass
class ConnectionParams:
    host: str
    port: int
    database: str
    username: str
    password: str
    ssl_mode: str = "require"


@dataclass
class SourceTable:
    schema: str
    name: str
    rows_estimate: int | None

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}"


# ---------- talking to the source database ----------

def _connect(params: ConnectionParams) -> psycopg.Connection:
    if params.ssl_mode not in SSL_MODES:
        raise ConnectionError_(f"SSL mode must be one of: {', '.join(SSL_MODES)}")
    try:
        ip = resolve_public_host(params.host, params.port)
    except BlockedHostError as exc:
        raise ConnectionError_(str(exc)) from exc
    try:
        return psycopg.connect(
            host=params.host,  # kept for TLS certificate checks
            hostaddr=ip,  # ...but we connect to the address we just checked
            port=params.port,
            dbname=params.database,
            user=params.username,
            password=params.password,
            sslmode=params.ssl_mode,
            connect_timeout=10,
            application_name="insightbi-import",
            options=f"-c default_transaction_read_only=on -c statement_timeout={SOURCE_STATEMENT_TIMEOUT_MS}",
        )
    except psycopg.OperationalError as exc:
        raise ConnectionError_(_friendly(exc)) from exc


def _friendly(exc: Exception) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else "connection failed"
    lowered = text.lower()
    if "password authentication failed" in lowered:
        return "Wrong username or password"
    if "timeout" in lowered or "timed out" in lowered:
        return "The database did not answer in time (check host, port and firewall)"
    if "does not exist" in lowered and "database" in lowered:
        return "That database does not exist on the server"
    if "ssl" in lowered:
        return f"SSL problem: {text}"
    return f"Could not connect: {text}"


def list_tables(params: ConnectionParams) -> list[SourceTable]:
    # The query takes a parameter, so psycopg reads every % as a placeholder: a literal % is %%.
    query = """
        SELECT t.table_schema, t.table_name, GREATEST(c.reltuples, 0)::bigint
        FROM information_schema.tables t
        LEFT JOIN pg_namespace n ON n.nspname = t.table_schema
        LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = t.table_name
        WHERE t.table_type IN ('BASE TABLE', 'VIEW')
          AND t.table_schema NOT IN ('pg_catalog', 'information_schema')
          AND t.table_schema NOT LIKE 'pg_toast%%'
        ORDER BY t.table_schema, t.table_name
        LIMIT %s
    """
    with _connect(params) as conn, conn.cursor() as cur:
        cur.execute(query, (MAX_TABLES_LISTED,))
        return [SourceTable(schema, name, rows or None) for schema, name, rows in cur.fetchall()]


def read_table(params: ConnectionParams, qualified: str) -> pd.DataFrame:
    """Reads a whole table (up to MAX_ROWS). The name must be one list_tables returned:
    never interpolated from user input, always quoted as identifiers."""
    available = {t.qualified: t for t in list_tables(params)}
    table = available.get(qualified)
    if table is None:
        raise ConnectionError_(f"Table '{qualified}' was not found in this database")
    statement = sql.SQL("SELECT * FROM {}.{} LIMIT %s").format(sql.Identifier(table.schema), sql.Identifier(table.name))
    with _connect(params) as conn, conn.cursor() as cur:
        try:
            cur.execute(statement, (MAX_ROWS + 1,))
            rows = cur.fetchall()
        except psycopg.Error as exc:
            raise ConnectionError_(f"Could not read {qualified}: {_friendly(exc)}") from exc
        columns = [d.name for d in cur.description or []]
    if len(rows) > MAX_ROWS:
        raise ConnectionError_(f"{qualified} has more than {MAX_ROWS:,} rows; that's above the import limit")
    return pd.DataFrame(rows, columns=columns)


# ---------- stored connections ----------

def params_of(connection: DataConnection) -> ConnectionParams:
    try:
        password = decrypt(connection.password_encrypted)
    except DecryptionError as exc:
        raise ConnectionError_(str(exc)) from exc
    return ConnectionParams(connection.host, connection.port, connection.database,
                            connection.username, password, connection.ssl_mode)


def get_connection(db: Session, membership: Membership, connection_id: uuid.UUID) -> DataConnection:
    connection = db.scalar(
        select(DataConnection).where(
            DataConnection.id == connection_id, DataConnection.organization_id == membership.organization_id
        )
    )
    if connection is None:
        raise ConnectionError_("Connection not found")
    return connection


def list_connections(db: Session, membership: Membership) -> list[DataConnection]:
    return list(db.scalars(
        select(DataConnection)
        .where(DataConnection.organization_id == membership.organization_id)
        .order_by(DataConnection.created_at)
    ))


def create_connection(db: Session, membership: Membership, name: str, params: ConnectionParams) -> DataConnection:
    if len(list_connections(db, membership)) >= MAX_CONNECTIONS_PER_ORG:
        raise ConnectionError_(f"At most {MAX_CONNECTIONS_PER_ORG} database connections per organization")
    list_tables(params)  # only save credentials that actually work
    connection = DataConnection(
        organization_id=membership.organization_id,
        created_by_id=membership.user_id,
        name=name.strip()[:200] or params.database,
        kind="postgresql",
        host=params.host.strip(),
        port=params.port,
        database=params.database,
        username=params.username,
        password_encrypted=encrypt(params.password),
        ssl_mode=params.ssl_mode,
    )
    db.add(connection)
    db.commit()
    db.refresh(connection)
    return connection


def import_tables(
    db: Session, membership: Membership, connection: DataConnection, tables: list[str]
) -> tuple[list[Dataset], list[str]]:
    """Imports each table as a new dataset. Returns (datasets, per-table error messages)."""
    if not tables:
        raise ConnectionError_("Choose at least one table")
    if len(tables) > MAX_TABLES_PER_IMPORT:
        raise ConnectionError_(f"Import at most {MAX_TABLES_PER_IMPORT} tables at a time")
    params = params_of(connection)
    datasets, errors = [], []
    for qualified in dict.fromkeys(tables):  # de-duplicate, keep order
        try:
            df = read_table(params, qualified)
            name = qualified.split(".", 1)[1] if qualified.startswith("public.") else qualified.replace(".", " ")
            datasets.append(ingest_dataframe(
                db, membership, df, name, f"{connection.name}: {qualified}",
                connection_id=connection.id, source_table=qualified,
            ))
        except (ConnectionError_, IngestionError) as exc:
            db.rollback()
            errors.append(f"{qualified}: {exc}")
    connection.last_synced_at = datetime.now(UTC) if datasets else connection.last_synced_at
    connection.last_error = "; ".join(errors) or None
    db.commit()
    return datasets, errors


def sync_connection(db: Session, membership: Membership, connection: DataConnection) -> tuple[int, list[str]]:
    """Re-reads every dataset imported from this connection; keeps dataset ids (tiles keep working)."""
    params = params_of(connection)
    datasets = list(db.scalars(
        select(Dataset).where(Dataset.connection_id == connection.id,
                              Dataset.organization_id == membership.organization_id)
    ))
    synced, errors = 0, []
    for dataset in datasets:
        try:
            replace_dataset_data(db, dataset, read_table(params, dataset.source_table or ""))
            synced += 1
        except (ConnectionError_, IngestionError) as exc:
            db.rollback()
            errors.append(f"{dataset.source_table}: {exc}")
    connection.last_synced_at = datetime.now(UTC)
    connection.last_error = "; ".join(errors) or None
    db.commit()
    return synced, errors


def delete_connection(db: Session, connection: DataConnection) -> None:
    """Forgets the credentials. Imported datasets stay (as static copies) until deleted."""
    db.delete(connection)
    db.commit()
