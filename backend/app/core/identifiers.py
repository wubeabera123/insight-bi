"""Names of the per-organization database objects, and a guard for raw SQL names."""

import re
import uuid

# Every table/schema/column/role name we put into raw SQL must match this.
IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def assert_identifier(name: str) -> str:
    if not IDENTIFIER_RE.match(name):
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
    return name


def org_schema_name(organization_id: uuid.UUID) -> str:
    """Schema holding an organization's uploaded tables."""
    return assert_identifier(f"org_{organization_id.hex}")


def org_history_schema_name(organization_id: uuid.UUID) -> str:
    """Schema holding earlier versions of an organization's datasets (no access for the AI role)."""
    return assert_identifier(f"org_{organization_id.hex}_history")


def org_reader_role(organization_id: uuid.UUID) -> str:
    """Read-only Postgres role that AI-generated SQL runs as."""
    return assert_identifier(f"org_{organization_id.hex}_reader")
