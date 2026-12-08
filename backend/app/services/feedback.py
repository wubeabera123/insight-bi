"""Answer feedback (thumbs up / down) and learning from it.

Answers a user marked correct become *verified examples*: when a similar question is asked
later, the most similar ones are shown to the AI with their SQL, so it follows the company's
own conventions ("revenue" means total_etb, "last quarter" means...). No model training:
just a few examples in the prompt (few-shot), so it works with any LLM, and a wrong
thumbs-up is undone by changing the rating.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.sql_guard import referenced_tables
from app.models import Membership, QueryLog

RATINGS = ("up", "down")
MAX_EXAMPLES = 3
CANDIDATES = 200  # newest liked answers considered per question
MIN_SIMILARITY = 0.2

# Words that say nothing about WHAT is asked; ignored when comparing questions.
_STOPWORDS = {
    "a", "an", "and", "are", "by", "did", "do", "does", "for", "from", "give", "how", "in", "is",
    "it", "list", "me", "much", "many", "of", "on", "or", "per", "show", "tell", "the", "to", "was",
    "were", "what", "which", "who", "with", "our", "we", "my", "each", "all", "there",
}


class LogNotFound(Exception):
    pass


@dataclass
class Example:
    question: str
    sql: str
    similarity: float


def set_feedback(
    db: Session, membership: Membership, log_id: uuid.UUID, rating: str | None, note: str | None
) -> QueryLog:
    """Rates an answer of the user's organization; rating None clears it. Last rating wins."""
    if rating is not None and rating not in RATINGS:
        raise ValueError("rating must be 'up', 'down' or null")
    log = db.scalar(
        select(QueryLog).where(QueryLog.id == log_id, QueryLog.organization_id == membership.organization_id)
    )
    if log is None:
        raise LogNotFound()
    log.feedback = rating
    # A note explains a thumbs-down; it's meaningless on a thumbs-up or a cleared rating.
    log.feedback_note = ((note or "").strip()[:500] or None) if rating == "down" else None
    log.feedback_by_id = membership.user_id if rating else None
    log.feedback_at = datetime.now(UTC) if rating else None
    db.commit()
    db.refresh(log)
    return log


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS and len(w) > 1}


def similarity(a: str, b: str) -> float:
    """Jaccard overlap of the meaningful words of two questions (0..1)."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def verified_examples(
    db: Session,
    organization_id: uuid.UUID,
    question: str,
    allowed_tables: set[str],
    restrictions=None,  # access.Restrictions: skip answers that read columns the asker can't see
    limit: int = MAX_EXAMPLES,
) -> list[Example]:
    """The organization's liked answers most similar to `question`, whose SQL only reads
    tables that are still allowed (a deleted dataset or another scope drops the example)."""
    logs = db.scalars(
        select(QueryLog)
        .where(
            QueryLog.organization_id == organization_id,
            QueryLog.feedback == "up",
            QueryLog.status == "success",
            QueryLog.sql.is_not(None),
        )
        .order_by(QueryLog.feedback_at.desc())
        .limit(CANDIDATES)
    )
    best: dict[str, Example] = {}  # one example per distinct question
    for log in logs:
        tables = referenced_tables(log.sql)
        if not tables or not tables <= allowed_tables:
            continue
        if restrictions and restrictions.blocks(log.sql):
            continue
        asked = log.full_question  # a follow-up's SQL is complete; its question needs the conversation
        score = similarity(question, asked)
        key = " ".join(sorted(_words(asked)))
        if score >= MIN_SIMILARITY and (key not in best or score > best[key].similarity):
            best[key] = Example(asked, log.sql, score)
    return sorted(best.values(), key=lambda e: e.similarity, reverse=True)[:limit]
