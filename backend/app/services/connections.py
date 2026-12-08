"""Company database connections: list tables, import them as datasets, keep them in sync.

Tables are COPIED into the organization's own schema (an "extract"), not queried in
place: every InsightBI feature then works on them unchanged, and AI-written SQL never
runs on the company's database. Only plain `SELECT * ... LIMIT` reads do, built here
from table names the database itself listed (quoted as identifiers, never user text).

Supported: PostgreSQL (psycopg), MySQL / MariaDB (PyMySQL) and SQL Server (pymssql).
Every source is reached at the IP we checked against the SSRF guard (app.core.network),
with a statement timeout; PostgreSQL and MySQL sessions are also set read-only. SQL Server
has no read-only session switch, so use a login with read access only (db_datareader).
"""

import ssl
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Iterator

import pandas as pd
import psycopg
from psycopg import sql
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import DecryptionError, decrypt, encrypt
from app.core.network import BlockedHostError, resolve_public_host
from app.models import DataConnection, Dataset, Membership
from app.services.ingestion import MAX_ROWS, IngestionError, ingest_dataframe, replace_dataset_data

KINDS = {"postgresql": "PostgreSQL", "mysql": "MySQL / MariaDB", "sqlserver": "SQL Server"}
DEFAULT_PORTS = {"postgresql": 5432, "mysql": 3306, "sqlserver": 1433}
# We connect to the checked IP, so the certificate's host name can't be verified (verify-full)
# except by PostgreSQL, which takes the host name and the IP separately.
SSL_MODES = {
    "postgresql": ("disable", "prefer", "require", "verify-ca", "verify-full"),
    "mysql": ("disable", "prefer", "require", "verify-ca"),
    "sqlserver": ("disable", "prefer", "require"),
}
DEFAULT_SCHEMAS = {"postgresql": "public", "sqlserver": "dbo"}  # MySQL: the database itself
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
    kind: str = "postgresql"


@dataclass
class SourceTable:
    schema: str
    name: str
    rows_estimate: int | None

    @property
    def qualified(self) -> str:
        return f"{self.schema}.{self.name}"


# ---------- talking to the source database ----------

def _checked_ip(params: ConnectionParams) -> str:
    if params.kind not in KINDS:
        raise ConnectionError_(f"Database type must be one of: {', '.join(KINDS)}")
    if params.ssl_mode not in SSL_MODES[params.kind]:
        raise ConnectionError_(f"SSL mode for {KINDS[params.kind]} must be one of: {', '.join(SSL_MODES[params.kind])}")
    try:
        return resolve_public_host(params.host, params.port)
    except BlockedHostError as exc:
        raise ConnectionError_(str(exc)) from exc


def _connect(params: ConnectionParams):
    """A DB-API connection to the source (use it with `with`)."""
    ip = _checked_ip(params)
    try:
        if params.kind == "mysql":
            return _connect_mysql(params, ip)
        if params.kind == "sqlserver":
            return _connect_sqlserver(params, ip)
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
    except ConnectionError_:
        raise
    except Exception as exc:  # each driver has its own error classes
        raise ConnectionError_(_friendly(exc)) from exc


def _connect_mysql(params: ConnectionParams, ip: str):
    import pymysql

    def connect(tls: ssl.SSLContext | None):
        return pymysql.connect(host=ip, port=params.port, user=params.username, password=params.password,
                               database=params.database, connect_timeout=10,
                               read_timeout=SOURCE_STATEMENT_TIMEOUT_MS // 1000 + 5, charset="utf8mb4",
                               ssl=tls, program_name="insightbi-import")

    tls = None
    if params.ssl_mode != "disable":
        tls = ssl.create_default_context()
        tls.check_hostname = False  # we connect to the IP (see SSL_MODES)
        if params.ssl_mode != "verify-ca":
            tls.verify_mode = ssl.CERT_NONE  # encrypted, certificate not checked
    try:
        conn = connect(tls)
    except pymysql.err.OperationalError:
        if params.ssl_mode != "prefer":
            raise
        conn = connect(None)  # prefer: plain connection when the server has no TLS
    with conn.cursor() as cur:
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        try:  # MySQL 5.7+ (milliseconds); MariaDB has max_statement_time (seconds) instead
            cur.execute(f"SET SESSION MAX_EXECUTION_TIME = {SOURCE_STATEMENT_TIMEOUT_MS}")
        except pymysql.err.MySQLError:
            cur.execute(f"SET SESSION max_statement_time = {SOURCE_STATEMENT_TIMEOUT_MS // 1000}")
    return conn


def _connect_sqlserver(params: ConnectionParams, ip: str):
    import pymssql

    return pymssql.connect(server=ip, port=str(params.port), user=params.username, password=params.password,
                           database=params.database, login_timeout=10, timeout=SOURCE_STATEMENT_TIMEOUT_MS // 1000,
                           appname="insightbi-import", tds_version="7.4", read_only=True, use_datetime2=True,
                           encryption={"disable": "off", "prefer": "request", "require": "require"}[params.ssl_mode])


def _friendly(exc: Exception) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else "connection failed"
    lowered = str(exc).lower()
    if any(s in lowered for s in ("password authentication failed", "access denied for user", "login failed for user")):
        return "Wrong username or password"
    if any(s in lowered for s in ("timeout", "timed out", "can't connect", "unavailable or does not exist",
                                  "connection refused")):
        return "The database did not answer in time (check host, port and firewall)"
    if ("does not exist" in lowered and "database" in lowered) or "unknown database" in lowered \
            or "cannot open database" in lowered:
        return "That database does not exist on the server (or this login can't open it)"
    if "ssl" in lowered or "tls" in lowered:
        return f"SSL problem: {text}"
    return f"Could not connect: {text}"


@contextmanager
def _cursor(params: ConnectionParams) -> Iterator[Any]:
    conn = _connect(params)
    try:
        cur = conn.cursor()
        try:
            yield cur
        finally:
            cur.close()
            conn.rollback()  # nothing is ever written; end the read transaction
    finally:
        conn.close()


_LIST_TABLES = {
    # The query takes a parameter, so psycopg reads every % as a placeholder: a literal % is %%.
    "postgresql": """
        SELECT t.table_schema, t.table_name, GREATEST(c.reltuples, 0)::bigint
        FROM information_schema.tables t
        LEFT JOIN pg_namespace n ON n.nspname = t.table_schema
        LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relname = t.table_name
        WHERE t.table_type IN ('BASE TABLE', 'VIEW')
          AND t.table_schema NOT IN ('pg_catalog', 'information_schema')
          AND t.table_schema NOT LIKE 'pg_toast%%'
        ORDER BY t.table_schema, t.table_name
        LIMIT %s
    """,
    "mysql": """
        SELECT table_schema, table_name, table_rows
        FROM information_schema.tables
        WHERE table_schema = DATABASE() AND table_type IN ('BASE TABLE', 'VIEW')
        ORDER BY table_name
        LIMIT %s
    """,
    "sqlserver": """
        SELECT TOP (%d) s.name, o.name,
               (SELECT SUM(p.rows) FROM sys.partitions p WHERE p.object_id = o.object_id AND p.index_id IN (0, 1))
        FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
        WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0
        ORDER BY s.name, o.name
    """,
}


def list_tables(params: ConnectionParams) -> list[SourceTable]:
    with _cursor(params) as cur:
        try:
            cur.execute(_LIST_TABLES[params.kind], (MAX_TABLES_LISTED,))
            rows = cur.fetchall()
        except ConnectionError_:
            raise
        except Exception as exc:
            raise ConnectionError_(f"Could not list the tables: {_friendly(exc)}") from exc
    return [SourceTable(str(schema), str(name), int(n) if n else None) for schema, name, n in rows]


def select_all(kind: str, table: SourceTable):
    """`SELECT * FROM <schema>.<table>` with the row limit as a parameter, identifiers quoted
    the way each database quotes them (a quote inside a name is doubled)."""
    if kind == "mysql":
        quote = lambda name: "`" + name.replace("`", "``") + "`"  # noqa: E731
        return f"SELECT * FROM {quote(table.schema)}.{quote(table.name)} LIMIT %s"
    if kind == "sqlserver":
        quote = lambda name: "[" + name.replace("]", "]]") + "]"  # noqa: E731
        return f"SELECT TOP (%d) * FROM {quote(table.schema)}.{quote(table.name)}"
    return sql.SQL("SELECT * FROM {}.{} LIMIT %s").format(sql.Identifier(table.schema), sql.Identifier(table.name))


def read_table(params: ConnectionParams, qualified: str) -> pd.DataFrame:
    """Reads a whole table (up to MAX_ROWS). The name must be one list_tables returned:
    never interpolated from user input, always quoted as identifiers."""
    available = {t.qualified: t for t in list_tables(params)}
    table = available.get(qualified)
    if table is None:
        raise ConnectionError_(f"Table '{qualified}' was not found in this database")
    with _cursor(params) as cur:
        try:
            cur.execute(select_all(params.kind, table), (MAX_ROWS + 1,))
            rows = cur.fetchall()
        except Exception as exc:
            raise ConnectionError_(f"Could not read {qualified}: {_friendly(exc)}") from exc
        columns = [d[0] for d in cur.description or []]
    if len(rows) > MAX_ROWS:
        raise ConnectionError_(f"{qualified} has more than {MAX_ROWS:,} rows; that's above the import limit")
    return pd.DataFrame([tuple(r) for r in rows], columns=columns)


def dataset_name(kind: str, database: str, qualified: str) -> str:
    """'public.orders' -> 'orders' (the default schema needs no mention); 'sales.orders' -> 'sales orders'."""
    schema, _, table = qualified.partition(".")
    default = database if kind == "mysql" else DEFAULT_SCHEMAS.get(kind)
    return table if schema == default else f"{schema} {table}"


# ---------- stored connections ----------

def params_of(connection: DataConnection) -> ConnectionParams:
    try:
        password = decrypt(connection.password_encrypted)
    except DecryptionError as exc:
        raise ConnectionError_(str(exc)) from exc
    return ConnectionParams(connection.host, connection.port, connection.database,
                            connection.username, password, connection.ssl_mode, connection.kind or "postgresql")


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
        kind=params.kind,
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
            name = dataset_name(connection.kind, connection.database, qualified)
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
