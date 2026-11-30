"""Runs validated SQL with database-level restrictions (defense in depth).

Even if the SQL guard missed something, the database itself enforces:
  - READ ONLY transaction      -> no writes of any kind
  - per-organization role      -> can only SELECT from that org's schema
  - search_path = org schema   -> unqualified table names resolve to the org's tables
  - statement_timeout          -> no runaway queries
"""

import uuid
from dataclasses import dataclass
from typing import Any

import psycopg
from sqlalchemy import Connection, text

from app.core.identifiers import org_reader_role, org_schema_name
from app.db.session import engine


class QueryExecutionError(RuntimeError):
    """The database rejected or failed to run the query."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


def ensure_reader_role(conn: Connection, organization_id: uuid.UUID) -> None:
    """Creates the org's read-only role (once) and grants it SELECT on the org schema."""
    role = org_reader_role(organization_id)
    schema = org_schema_name(organization_id)
    conn.execute(
        text(
            f"""
            DO $$
            BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                CREATE ROLE "{role}" NOLOGIN;
              END IF;
            END $$;
            """
        )
    )
    conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    conn.execute(text(f'GRANT USAGE ON SCHEMA "{schema}" TO "{role}"'))
    conn.execute(text(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{schema}" TO "{role}"'))
    conn.execute(text(f'GRANT "{role}" TO CURRENT_USER'))  # lets the app SET ROLE to it


def execute_readonly(
    organization_id: uuid.UUID, sql: str, max_rows: int, timeout_ms: int
) -> QueryResult:
    role = org_reader_role(organization_id)
    schema = org_schema_name(organization_id)

    raw = engine.raw_connection()  # plain psycopg connection: SQL is sent as-is
    try:
        cur = raw.cursor()
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        cur.execute(f'SET LOCAL ROLE "{role}"')
        cur.execute(f'SET LOCAL search_path TO "{schema}"')
        cur.execute(sql)
        columns = [col.name for col in cur.description or []]
        rows = cur.fetchmany(max_rows + 1)
        return QueryResult(
            columns=columns,
            rows=[list(r) for r in rows[:max_rows]],
            truncated=len(rows) > max_rows,
        )
    except psycopg.errors.QueryCanceled as exc:
        raise QueryExecutionError(
            f"Query took longer than {timeout_ms / 1000:.0f}s and was stopped"
        ) from exc
    except psycopg.Error as exc:
        message = getattr(exc.diag, "message_primary", None) or str(exc)
        raise QueryExecutionError(message) from exc
    finally:
        raw.rollback()  # never keep anything; also resets ROLE / search_path
        raw.close()
