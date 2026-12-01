import uuid
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.ai.executor import QueryExecutionError
from app.ai.llm import LLMError
from app.api.deps import AIMembership, CurrentMembership, DbSession
from app.models import QueryLog
from app.schemas.ask import AskRequest, AskResponse, ExplainResponse, QueryLogOut
from app.services.ask import (
    NoDatasetsError,
    QueryLogNotFound,
    ask_question,
    explain_logged_query,
)

router = APIRouter(prefix="/ask", tags=["ask"])


@router.post("", response_model=AskResponse)
def ask(data: AskRequest, db: DbSession, membership: AIMembership) -> AskResponse:
    """Ask a business question in plain English; get SQL, results and an explanation."""
    try:
        result = ask_question(db, membership, data.question.strip(), explain=data.explain)
    except NoDatasetsError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Upload a dataset before asking questions")
    except LLMError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    return AskResponse(**asdict(result))


@router.get("/history", response_model=list[QueryLogOut])
def history(
    db: DbSession,
    membership: CurrentMembership,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[QueryLog]:
    """Recent questions asked in your organization."""
    return list(
        db.scalars(
            select(QueryLog)
            .where(QueryLog.organization_id == membership.organization_id)
            .order_by(QueryLog.created_at.desc())
            .limit(limit)
        )
    )


@router.post("/{log_id}/explain", response_model=ExplainResponse)
def explain(log_id: uuid.UUID, db: DbSession, membership: AIMembership) -> ExplainResponse:
    """Plain-language explanation of a previous successful answer (slow on CPU: call it async)."""
    try:
        return ExplainResponse(explanation=explain_logged_query(db, membership, log_id))
    except QueryLogNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    except QueryExecutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Could not re-run the query: {exc}")
