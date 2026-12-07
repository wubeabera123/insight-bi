import uuid

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import Audit, CurrentMembership, DataManager, DbSession
from app.models import GlossaryTerm
from app.schemas.glossary import GlossaryMatchOut, GlossaryTermIn, GlossaryTermOut
from app.services import glossary as svc

router = APIRouter(prefix="/glossary", tags=["glossary"])


def _out(term: GlossaryTerm) -> GlossaryTermOut:
    return GlossaryTermOut(
        id=term.id, term=term.term, definition=term.definition, calculation=term.calculation,
        synonyms=term.synonyms, searchable_by_meaning=term.embedding is not None, updated_at=term.updated_at,
    )


@router.get("", response_model=list[GlossaryTermOut])
def list_terms(db: DbSession, membership: CurrentMembership) -> list[GlossaryTermOut]:
    """Your organization's definitions (everyone can read them)."""
    return [_out(t) for t in svc.list_terms(db, membership.organization_id)]


@router.get("/match", response_model=list[GlossaryMatchOut])
def match(db: DbSession, membership: CurrentMembership,
          question: str = Query(min_length=1, max_length=1000)) -> list[GlossaryMatchOut]:
    """Which definitions the AI would follow for this question (no AI call)."""
    return [GlossaryMatchOut(term=m.term.term, reason=m.reason)
            for m in svc.relevant_terms(db, membership.organization_id, question)]


@router.post("", response_model=GlossaryTermOut, status_code=status.HTTP_201_CREATED)
def create_term(data: GlossaryTermIn, db: DbSession, membership: DataManager, record: Audit) -> GlossaryTermOut:
    """Define a business term; Ask follows it whenever a question mentions it (owners and admins)."""
    try:
        term = svc.save_term(db, membership, **data.model_dump())
    except svc.GlossaryError as exc:
        raise HTTPException(exc.status, str(exc))
    record("glossary.added", term, term.term, definition=term.definition)
    return _out(term)


@router.put("/{term_id}", response_model=GlossaryTermOut)
def update_term(
    term_id: uuid.UUID, data: GlossaryTermIn, db: DbSession, membership: DataManager, record: Audit
) -> GlossaryTermOut:
    try:
        existing = svc.get_term(db, membership, term_id)
        before = existing.definition
        term = svc.save_term(db, membership, **data.model_dump(), existing=existing)
    except svc.GlossaryError as exc:
        raise HTTPException(exc.status, str(exc))
    changes = {"from": before, "to": term.definition} if term.definition != before else {}
    record("glossary.updated", term, term.term, **changes)
    return _out(term)


@router.delete("/{term_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_term(term_id: uuid.UUID, db: DbSession, membership: DataManager, record: Audit) -> None:
    try:
        term = svc.get_term(db, membership, term_id)
        svc.delete_term(db, term)
    except svc.GlossaryError as exc:
        raise HTTPException(exc.status, str(exc))
    record("glossary.deleted", term, term.term)
