from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.ai.llm import LLMError
from app.api.deps import CurrentMembership, DbSession
from app.models import QueryLog
from app.schemas.ask import AskRequest, AskResponse, QueryLogOut
from app.services.ask import NoDatasetsError, ask_question

router = APIRouter(prefix="/ask", tags=["ask"])


@router.post("", response_model=AskResponse)
def ask(data: AskRequest, db: DbSession, membership: CurrentMembership) -> AskResponse:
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
