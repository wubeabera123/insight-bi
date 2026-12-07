import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class AuditEventOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    actor_id: uuid.UUID | None
    actor_name: str
    action: str  # e.g. "dataset.deleted"
    description: str  # e.g. "Deleted a dataset: Sales 2025"
    target_type: str | None
    target_id: uuid.UUID | None
    target_label: str | None
    details: dict[str, Any]
    ip_address: str | None


class AuditCategoryOut(BaseModel):
    category: str  # "dataset", "member", ...
    actions: dict[str, str]  # action -> description
