import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500, examples=["Which branch had the highest revenue last month?"])
    dataset_id: uuid.UUID | None = Field(default=None, description="Answer only from this dataset (default: all of them)")
    explain: bool = Field(default=True, description="Also ask the AI for a plain-language summary")
    language: Literal["auto", "en", "am"] = Field(
        default="auto", description="Answer language: 'am' (Amharic), 'en', or 'auto' = the question's own")
    follow_up_of: uuid.UUID | None = Field(
        default=None, description="Id of an earlier answer this question follows up on (e.g. 'now only for Hawassa')")


class AskResponse(BaseModel):
    id: uuid.UUID | None
    question: str
    status: Literal["success", "failed", "cannot_answer", "about_data", "off_topic"]
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    explanation: str | None
    error: str | None
    attempts: int
    duration_ms: int
    model: str
    examples_used: int = 0  # verified (thumbs-up) answers the AI learned from for this question
    glossary_terms: list[str] = []  # company definitions (glossary) the AI followed
    follow_up_of: uuid.UUID | None = None  # the earlier answer this follow-up built on
    context: str | None = None  # the earlier questions of the conversation
    language: Literal["en", "am"] = "en"  # language of the explanation and messages


class QueryLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    question: str
    sql: str | None
    status: str
    error: str | None
    explanation: str | None
    row_count: int | None
    attempts: int
    duration_ms: int
    model: str
    dataset_ids: list[str] = []
    created_at: datetime
    feedback: Literal["up", "down"] | None = None
    feedback_note: str | None = None
    follow_up_of_id: uuid.UUID | None = None
    context: str | None = None  # earlier questions when this was a follow-up
    language: str | None = None  # answer language


class FeedbackIn(BaseModel):
    rating: Literal["up", "down"] | None = Field(description="'up' = correct, 'down' = wrong, null = clear")
    note: str | None = Field(default=None, max_length=500, description="What was wrong (thumbs-down only)")


class FeedbackOut(BaseModel):
    id: uuid.UUID
    feedback: Literal["up", "down"] | None
    feedback_note: str | None


class ExplainResponse(BaseModel):
    explanation: str | None


class SuggestionOut(BaseModel):
    question: str
    dataset: str
    dataset_id: uuid.UUID
