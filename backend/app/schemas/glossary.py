import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class GlossaryTermIn(BaseModel):
    term: str = Field(min_length=1, max_length=100, examples=["Net revenue"])
    definition: str = Field(min_length=1, max_length=1000,
                            examples=["Revenue after discounts, excluding cancelled orders"])
    calculation: str | None = Field(default=None, max_length=1000,
                                    description="Optional hint for the AI, e.g. a column formula",
                                    examples=["sum(total_etb - discount_etb) where status <> 'cancelled'"])
    synonyms: list[str] = Field(default_factory=list, max_length=10, examples=[["NR", "net sales"]])


class GlossaryTermOut(BaseModel):
    id: uuid.UUID
    term: str
    definition: str
    calculation: str | None
    synonyms: list[str]
    searchable_by_meaning: bool  # has an embedding
    updated_at: datetime


class GlossaryMatchOut(BaseModel):
    term: str
    reason: str  # "words" | "meaning"
