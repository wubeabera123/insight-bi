"""Validates LLM-generated SQL before it is executed.

The LLM is treated as untrusted: it can be wrong, or a user can try to trick it
("ignore your rules and delete everything"). This guard parses the SQL into a
syntax tree (sqlglot) and only lets through ONE read-only SELECT that touches
ONLY the organization's own tables. Execution then adds a second layer: a
read-only transaction, a read-only database role and a timeout.
"""

import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


class UnsafeSQLError(ValueError):
    """The SQL is invalid or not allowed to run."""


_FENCE_RE = re.compile(r"```(?:sql|postgresql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

# Statement/clause types that write data, change the schema, or control sessions.
_FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter",
        "TruncateTable", "Command", "Into", "Set", "Transaction", "Commit",
        "Rollback", "Copy", "Grant", "Lock", "Use",
    )
    if hasattr(exp, name)
)

# System/admin functions (file access, sleeping, settings, other databases...).
_FORBIDDEN_FUNCTION_PREFIXES = (
    "pg_", "lo_", "dblink", "set_config", "current_setting", "query_to_xml",
    "table_to_xml", "cursor_to_xml", "txid_", "inet_", "version",
)


def extract_sql(llm_text: str) -> str:
    """Pulls the SQL out of a ```sql ... ``` block (or uses the whole text)."""
    match = _FENCE_RE.search(llm_text)
    sql = match.group(1) if match else llm_text
    return sql.strip().rstrip(";").strip()


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


def validate_sql(sql: str, allowed_tables: set[str], max_rows: int) -> str:
    """Returns safe, normalized SQL or raises UnsafeSQLError explaining why not."""
    if not sql:
        raise UnsafeSQLError("The AI did not return any SQL")

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except SqlglotError as exc:
        raise UnsafeSQLError(f"SQL syntax error: {exc}") from exc

    if len(statements) != 1:
        raise UnsafeSQLError("Exactly one SQL statement is allowed")
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise UnsafeSQLError("Only SELECT queries are allowed")

    forbidden = tree.find(*_FORBIDDEN_NODES)
    if forbidden is not None:
        raise UnsafeSQLError(f"Forbidden SQL operation: {forbidden.key.upper()}")

    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if name.startswith(_FORBIDDEN_FUNCTION_PREFIXES):
            raise UnsafeSQLError(f"Function not allowed: {name}")

    allowed = {t.lower() for t in allowed_tables}
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if table.args.get("db") or table.args.get("catalog"):
            raise UnsafeSQLError("Schema-qualified table names are not allowed")
        name = table.name.lower()
        if name in cte_names:
            continue
        if name not in allowed:
            raise UnsafeSQLError(f"Unknown table: {name or table.sql()}")

    # Cap result size on simple SELECTs (execution also caps every query).
    if isinstance(tree, exp.Select):
        limit = tree.args.get("limit")
        if limit is None:
            tree = tree.limit(max_rows)
        else:
            try:
                if int(limit.expression.this) > max_rows:
                    tree = tree.limit(max_rows)
            except (AttributeError, TypeError, ValueError):
                tree = tree.limit(max_rows)  # non-numeric LIMIT -> replace it

    return tree.sql(dialect="postgres")


def referenced_tables(sql: str | None) -> set[str]:
    """Names of the real tables a query reads (CTE names excluded). Empty if it can't be parsed."""
    if not sql:
        return set()
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except SqlglotError:
        return set()
    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    return {t.name.lower() for t in tree.find_all(exp.Table) if t.name and t.name.lower() not in ctes}
