"""Column-level permissions: some columns (salaries, costs, customer phone numbers...) are
visible only to owners, admins and the members they choose.

Enforcement happens where data leaves the database:
- the AI is only told about visible columns (it can't ask for what it doesn't know),
- every query a member runs is rewritten so restricted tables only offer visible columns
  (sql_guard.restrict_columns), whoever wrote the SQL: the AI, a saved tile or a report,
- saved text that may contain hidden values (history answers, few-shot examples) is filtered
  with sql_guard.uses_hidden.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.sql_guard import restrict_columns, uses_hidden
from app.models import Dataset, Membership, Role


class AccessError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Restrictions:
    """What one person can't see, across an organization's datasets (empty = sees everything)."""

    visible: dict[str, list[str]] = field(default_factory=dict)  # table -> columns they may see
    hidden: dict[str, set[str]] = field(default_factory=dict)  # table -> columns they may not

    def __bool__(self) -> bool:
        return bool(self.hidden)

    def apply(self, sql: str) -> str:
        """The SQL to actually run for this person."""
        return restrict_columns(sql, self.visible)

    def blocks(self, sql: str | None, star: bool = True) -> bool:
        return uses_hidden(sql, self.hidden, star)


def sees_everything(membership: Membership) -> bool:
    return membership.role in (Role.owner, Role.admin)


def hidden_columns(membership: Membership, dataset: Dataset) -> set[str]:
    if sees_everything(membership):
        return set()
    me = str(membership.user_id)
    existing = {c["name"] for c in dataset.columns}
    return {
        column for column, allowed in (dataset.restricted_columns or {}).items()
        if column in existing and me not in allowed
    }


def view_of(membership: Membership, dataset: Dataset) -> Dataset:
    """The dataset as this person may see it: a detached copy without hidden columns
    (never added to the session, so nothing is saved)."""
    hidden = hidden_columns(membership, dataset)
    if not hidden:
        return dataset
    return Dataset(
        id=dataset.id, organization_id=dataset.organization_id, created_by_id=dataset.created_by_id,
        name=dataset.name, schema_name=dataset.schema_name, table_name=dataset.table_name,
        source_filename=dataset.source_filename, row_count=dataset.row_count,
        columns=[c for c in dataset.columns if c["name"] not in hidden],
        connection_id=dataset.connection_id, source_table=dataset.source_table,
        created_at=dataset.created_at, updated_at=dataset.updated_at, restricted_columns={}, version=dataset.version,
    )


def restrictions_for(membership: Membership, datasets: list[Dataset]) -> Restrictions:
    result = Restrictions()
    for d in datasets:
        hidden = hidden_columns(membership, d)
        if hidden:
            result.hidden[d.table_name] = hidden
            result.visible[d.table_name] = [c["name"] for c in d.columns if c["name"] not in hidden]
    return result


def org_restrictions(db: Session, membership: Membership) -> Restrictions:
    """Restrictions across all of the organization's datasets."""
    if sees_everything(membership):
        return Restrictions()
    datasets = db.scalars(select(Dataset).where(Dataset.organization_id == membership.organization_id))
    return restrictions_for(membership, list(datasets))


def set_restricted_columns(
    db: Session, membership: Membership, dataset: Dataset, restricted: dict[str, list[uuid.UUID]]
) -> Dataset:
    """Replaces the dataset's restricted columns: column -> members who may still see it."""
    existing = {c["name"] for c in dataset.columns}
    unknown = sorted(set(restricted) - existing)
    if unknown:
        raise AccessError(f"Unknown column: {', '.join(unknown)}")
    if restricted and len(restricted) >= len(existing):
        raise AccessError("Leave at least one column visible to everyone")
    members = {
        m.user_id: m.role for m in db.scalars(
            select(Membership).where(Membership.organization_id == membership.organization_id)
        )
    }
    cleaned: dict[str, list[str]] = {}
    for column, people in sorted(restricted.items()):
        outsiders = [p for p in people if p not in members]
        if outsiders:
            raise AccessError("Access can only be given to members of this organization")
        # Owners and admins see everything anyway: only members are worth listing.
        cleaned[column] = sorted({str(p) for p in people if members[p] == Role.member})
    dataset.restricted_columns = cleaned
    db.commit()
    db.refresh(dataset)
    return dataset
