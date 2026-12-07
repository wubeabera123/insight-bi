"""Business glossary: the company's definitions, and finding the ones a question needs (RAG).

Retrieval has two parts:
1. Words (always on): the term or one of its synonyms appears in the question.
   Exact, free, and explains itself ("you said 'NR', which means Net revenue").
2. Meaning (when embeddings are configured): pgvector cosine distance between the question
   and each term's embedded text finds "income after discounts" -> "Net revenue".
Any embedding failure falls back to words only: the glossary must never break Ask.
"""

import logging
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.embeddings import EmbeddingClient, EmbeddingError
from app.models import GlossaryTerm, Membership

log = logging.getLogger("insightbi.glossary")

MAX_TERMS_PER_ORG = 200
MAX_SYNONYMS = 10
MAX_IN_PROMPT = 6  # keeps the prompt short and focused
MAX_BY_MEANING = 3
MAX_DISTANCE = 0.45  # cosine distance (0 = same meaning); above this a term is unrelated
BACKFILL_BATCH = 50


class GlossaryError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Match:
    term: GlossaryTerm
    reason: str  # "words" | "meaning"


# ---------- managing terms ----------

def _embedding_text(term: GlossaryTerm) -> str:
    parts = [term.term, *term.synonyms, term.definition]
    return ". ".join(p.strip() for p in parts if p and p.strip())


def _embed_terms(terms: list[GlossaryTerm], client: EmbeddingClient | None) -> None:
    """Computes embeddings in place; on failure leaves them empty (retried at the next question)."""
    if client is None or not terms:
        return
    try:
        vectors = client.embed([_embedding_text(t) for t in terms])
    except EmbeddingError as exc:
        log.warning("Glossary embeddings unavailable: %s", exc)
        return
    for term, vector in zip(terms, vectors):
        term.embedding = vector


def _clean_synonyms(synonyms: list[str], term: str) -> list[str]:
    seen, cleaned = {term.strip().lower()}, []
    for s in synonyms:
        s = s.strip()[:100]
        if s and s.lower() not in seen:
            seen.add(s.lower())
            cleaned.append(s)
    if len(cleaned) > MAX_SYNONYMS:
        raise GlossaryError(f"At most {MAX_SYNONYMS} synonyms per term")
    return cleaned


def list_terms(db: Session, organization_id: uuid.UUID) -> list[GlossaryTerm]:
    return list(db.scalars(
        select(GlossaryTerm).where(GlossaryTerm.organization_id == organization_id)
        .order_by(func.lower(GlossaryTerm.term))
    ))


def get_term(db: Session, membership: Membership, term_id: uuid.UUID) -> GlossaryTerm:
    term = db.scalar(select(GlossaryTerm).where(
        GlossaryTerm.id == term_id, GlossaryTerm.organization_id == membership.organization_id
    ))
    if term is None:
        raise GlossaryError("Term not found", 404)
    return term


def save_term(
    db: Session,
    membership: Membership,
    *,
    term: str,
    definition: str,
    calculation: str | None,
    synonyms: list[str],
    existing: GlossaryTerm | None = None,
    embedder: EmbeddingClient | None = None,
) -> GlossaryTerm:
    name = " ".join(term.split())[:100]
    if not name or not definition.strip():
        raise GlossaryError("A term needs a name and a definition")
    if existing is None:
        count = db.scalar(select(func.count()).select_from(GlossaryTerm)
                          .where(GlossaryTerm.organization_id == membership.organization_id))
        if count >= MAX_TERMS_PER_ORG:
            raise GlossaryError(f"At most {MAX_TERMS_PER_ORG} glossary terms per organization", 403)
        existing = GlossaryTerm(organization_id=membership.organization_id, created_by_id=membership.user_id)
        db.add(existing)
    existing.term = name
    existing.definition = definition.strip()[:1000]
    existing.calculation = (calculation or "").strip()[:1000] or None
    existing.synonyms = _clean_synonyms(synonyms, name)
    existing.embedding = None
    _embed_terms([existing], embedder if embedder is not None else EmbeddingClient.from_settings())
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise GlossaryError(f'"{name}" is already in the glossary', 409)
    db.refresh(existing)
    return existing


def delete_term(db: Session, term: GlossaryTerm) -> None:
    db.delete(term)
    db.commit()


# ---------- finding the terms a question needs ----------

def _pattern(phrase: str) -> re.Pattern:
    """Whole words, any case, optional plural: 'active customer' matches 'Active customers'."""
    words = [re.escape(w) for w in phrase.split()]
    return re.compile(r"(?<![\w])" + r"\s+".join(words) + r"(?:s|es)?(?![\w])", re.IGNORECASE)


def mentioned(term: GlossaryTerm, question: str) -> bool:
    return any(_pattern(p).search(question) for p in [term.term, *term.synonyms] if p.strip())


def relevant_terms(
    db: Session, organization_id: uuid.UUID, question: str, embedder: EmbeddingClient | None = None
) -> list[Match]:
    """The glossary terms to show the AI for this question (words first, then meaning)."""
    terms = list_terms(db, organization_id)
    if not terms:
        return []
    matches = [Match(t, "words") for t in terms if mentioned(t, question)]

    embedder = embedder if embedder is not None else EmbeddingClient.from_settings()
    if embedder is not None and len(matches) < MAX_IN_PROMPT:
        missing = [t for t in terms if t.embedding is None][:BACKFILL_BATCH]
        if missing:  # e.g. embeddings were just turned on, or were down when the term was saved
            _embed_terms(missing, embedder)
            db.commit()
        try:
            [vector] = embedder.embed([question])
        except EmbeddingError as exc:
            log.warning("Question embedding failed, using words only: %s", exc)
        else:
            distance = GlossaryTerm.embedding.cosine_distance(vector)
            found = {m.term.id for m in matches}
            nearest = db.execute(
                select(GlossaryTerm, distance)
                .where(GlossaryTerm.organization_id == organization_id, GlossaryTerm.embedding.is_not(None))
                .order_by(distance)
                .limit(MAX_BY_MEANING + len(found))
            ).all()
            for term, d in nearest:
                if d <= MAX_DISTANCE and term.id not in found:
                    matches.append(Match(term, "meaning"))
                    found.add(term.id)
    return matches[:MAX_IN_PROMPT]
