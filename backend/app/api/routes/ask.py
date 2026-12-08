import uuid
from dataclasses import asdict
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.ai.executor import QueryExecutionError
from app.ai.llm import LLMError
from app.api.deps import AIMembership, CurrentMembership, DbSession
from app.models import Dataset, QueryLog
from app.schemas.ask import (
    AskRequest,
    AskResponse,
    ExplainResponse,
    FeedbackIn,
    FeedbackOut,
    QueryLogOut,
    SuggestionOut,
)
from app.services.ask import (
    NoDatasetsError,
    PreviousAnswerNotFound,
    QueryLogNotFound,
    ask_question,
    explain_logged_query,
)
from app.services.access import org_restrictions, view_of
from app.services.feedback import LogNotFound, set_feedback
from app.services.suggestions import suggest_questions

router = APIRouter(prefix="/ask", tags=["ask"])


@router.post("", response_model=AskResponse)
def ask(data: AskRequest, db: DbSession, membership: AIMembership) -> AskResponse:
    """Ask a business question in plain English; get SQL, results and an explanation."""
    try:
        result = ask_question(
            db, membership, data.question.strip(), explain=data.explain, dataset_id=data.dataset_id,
            follow_up_of=data.follow_up_of, language=None if data.language == "auto" else data.language,
        )
    except PreviousAnswerNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The earlier answer was not found. Ask the full question.")
    except NoDatasetsError:
        detail = "Dataset not found" if data.dataset_id else "Upload a dataset before asking questions"
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail)
    except LLMError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    return AskResponse(**asdict(result))


@router.get("/suggestions", response_model=list[SuggestionOut])
def suggestions(
    db: DbSession, membership: CurrentMembership, dataset_id: uuid.UUID | None = None,
    language: Literal["en", "am"] = "en",
) -> list[SuggestionOut]:
    """Example questions built from your own datasets' columns and values (no AI call).
    Pass `dataset_id` for suggestions about one dataset only, `language=am` for Amharic."""
    query = select(Dataset).where(Dataset.organization_id == membership.organization_id)
    if dataset_id is not None:
        query = query.where(Dataset.id == dataset_id)
    return [
        SuggestionOut(question=s.question, dataset=s.dataset, dataset_id=s.dataset_id)
        for s in suggest_questions([view_of(membership, d) for d in db.scalars(query)], language)
    ]


@router.get("/history", response_model=list[QueryLogOut])
def history(
    db: DbSession,
    membership: CurrentMembership,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    dataset_id: uuid.UUID | None = None,
    feedback: Literal["up", "down"] | None = None,
) -> list[QueryLog]:
    """Recent questions asked in your organization; pass `dataset_id` for one dataset's questions
    and `feedback` for answers marked correct ('up') or wrong ('down')."""
    query = select(QueryLog).where(QueryLog.organization_id == membership.organization_id)
    if dataset_id is not None:
        query = query.where(QueryLog.dataset_ids.contains([str(dataset_id)]))  # uses the GIN index
    if feedback is not None:
        query = query.where(QueryLog.feedback == feedback)
    restrictions = org_restrictions(db, membership)
    if not restrictions:
        return list(db.scalars(query.order_by(QueryLog.created_at.desc()).limit(limit)))
    # Answers that read columns this person can't see are left out (their text may hold hidden values).
    logs = db.scalars(query.order_by(QueryLog.created_at.desc()).limit(limit * 5))
    return [log for log in logs if not (log.status == "success" and restrictions.blocks(log.sql))][:limit]


@router.post("/{log_id}/explain", response_model=ExplainResponse)
def explain(log_id: uuid.UUID, db: DbSession, membership: AIMembership) -> ExplainResponse:
    """Plain-language explanation of a previous successful answer (slow on CPU: call it async)."""
    try:
        return ExplainResponse(explanation=explain_logged_query(db, membership, log_id))
    except QueryLogNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    except QueryExecutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Could not re-run the query: {exc}")


@router.put("/{log_id}/feedback", response_model=FeedbackOut)
def feedback(log_id: uuid.UUID, data: FeedbackIn, db: DbSession, membership: CurrentMembership) -> FeedbackOut:
    """Mark an answer correct ('up') or wrong ('down', optionally saying why); null clears it.
    Answers marked correct are shown to the AI as examples for similar questions later."""
    try:
        log = set_feedback(db, membership, log_id, data.rating, data.note)
    except LogNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    return FeedbackOut(id=log.id, feedback=log.feedback, feedback_note=log.feedback_note)
