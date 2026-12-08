"""The text-to-SQL pipeline: question -> SQL -> validate -> run read-only -> explain."""

import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import language as lang
from app.ai import prompts
from app.ai.executor import QueryExecutionError, ensure_reader_role, execute_readonly
from app.ai.llm import LLMClient, LLMError
from app.ai.schema_context import build_schema_context, profile_columns
from app.ai.sql_guard import UnsafeSQLError, extract_sql, referenced_tables, validate_sql
from app.core.config import get_settings
from app.models import Dataset, Membership, QueryLog
from app.services.access import org_restrictions, restrictions_for, view_of
from app.services.feedback import verified_examples
from app.services.glossary import relevant_terms

MAX_ATTEMPTS = 2  # first try + one self-correction
MAX_FOLLOW_UP_TURNS = 3  # earlier answers the AI sees for a follow-up question
MAX_CONTEXT_CHARS = 600  # earlier questions kept as text (History, dashboards, exports)


class NoDatasetsError(Exception):
    pass


class QueryLogNotFound(Exception):
    pass


class PreviousAnswerNotFound(Exception):
    """The answer a follow-up builds on doesn't exist here, or reads columns this person can't see."""


@dataclass
class Conversation:
    """What a follow-up question builds on."""

    parent_id: uuid.UUID
    context: str  # earlier questions as text: "Revenue by branch last month"
    turns: list[tuple[str, str]]  # (question, sql) of earlier answers, oldest first


@dataclass
class AskResult:
    question: str
    # success | failed | cannot_answer | about_data (described, not queried) | off_topic
    status: str
    id: uuid.UUID | None = None  # query log id; use it to fetch the explanation later
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    explanation: str | None = None
    error: str | None = None
    attempts: int = 0
    duration_ms: int = 0
    model: str = ""
    dataset_ids: list[str] = field(default_factory=list)  # what the question was about
    examples_used: int = 0  # verified (thumbs-up) answers shown to the AI as examples
    glossary_terms: list[str] = field(default_factory=list)  # company definitions the AI was given
    follow_up_of: uuid.UUID | None = None  # the answer this follow-up builds on
    context: str | None = None  # its earlier questions, as text
    language: str = "en"  # language of the answer text: "en" or "am" (Amharic)


def _load_datasets(db: Session, membership: Membership, dataset_id: uuid.UUID | None = None) -> list[Dataset]:
    query = select(Dataset).where(Dataset.organization_id == membership.organization_id)
    if dataset_id is not None:  # scoped question: only this table is described AND allowed
        query = query.where(Dataset.id == dataset_id)
    datasets = list(db.scalars(query.order_by(Dataset.created_at)))
    if not datasets:
        raise NoDatasetsError()

    # Datasets uploaded before step 4 have no column profile / reader role yet.
    stale = [d for d in datasets if not all(c.get("profiled") for c in d.columns)]
    if stale:
        conn = db.connection()
        ensure_reader_role(conn, membership.organization_id)
        for d in stale:
            d.columns = profile_columns(conn, d.schema_name, d.table_name, d.columns)
        db.commit()
    return datasets


def load_conversation(db: Session, membership: Membership, log_id: uuid.UUID) -> Conversation:
    """The earlier answers a follow-up builds on (up to MAX_FOLLOW_UP_TURNS, oldest first).
    Answers that read columns this person can't see are never shown to the AI on their behalf."""
    restrictions = org_restrictions(db, membership)

    def get(id_: uuid.UUID | None) -> QueryLog | None:
        if id_ is None:
            return None
        return db.scalar(select(QueryLog).where(QueryLog.id == id_,
                                                QueryLog.organization_id == membership.organization_id))

    parent = get(log_id)
    if parent is None or (parent.sql and restrictions.blocks(parent.sql)):
        raise PreviousAnswerNotFound()
    turns, node, seen = [], parent, set()
    while node is not None and len(turns) < MAX_FOLLOW_UP_TURNS and node.id not in seen:
        seen.add(node.id)
        if node.status == "success" and node.sql and not restrictions.blocks(node.sql):
            turns.append((node.question, node.sql))
        node = get(node.follow_up_of_id)
    context = parent.full_question
    if len(context) > MAX_CONTEXT_CHARS:  # long conversations keep their latest questions
        context = "… " + context[-MAX_CONTEXT_CHARS:].split(" → ", 1)[-1]
    return Conversation(parent.id, context, turns[::-1])


def ask_question(
    db: Session,
    membership: Membership,
    question: str,
    explain: bool = True,
    llm: LLMClient | None = None,
    today: date | None = None,  # evaluations pin this so "last month" is reproducible
    log: bool = True,  # evaluations don't write to the organization's history
    dataset_id: uuid.UUID | None = None,  # answer only from this dataset
    learn: bool = True,  # use the organization's knowledge: thumbs-up examples and glossary (evals turn it off)
    follow_up_of: uuid.UUID | None = None,  # a follow-up ("now only for Hawassa") to this earlier answer
    language: str | None = None,  # answer language: "en", "am", or None = the question's own
) -> AskResult:
    settings = get_settings()
    llm = llm or LLMClient.from_settings()
    started = time.perf_counter()
    answer_language = lang.resolve(language, question)
    today = today or date.today()

    conversation = load_conversation(db, membership, follow_up_of) if follow_up_of else None
    datasets = _load_datasets(db, membership, dataset_id)
    allowed_tables = {d.table_name for d in datasets}
    # Column-level permissions: the AI only learns about the columns this person may see.
    restrictions = restrictions_for(membership, datasets)
    schema_context = build_schema_context([view_of(membership, d) for d in datasets])
    # A follow-up alone ("now only for Hawassa") says little: search with the whole conversation.
    search = f"{conversation.context} → {question}" if conversation else question
    examples = (verified_examples(db, membership.organization_id, search, allowed_tables, restrictions)
                if learn else [])
    glossary = [m.term for m in relevant_terms(db, membership.organization_id, search)] if learn else []
    definitions = [(t.term, t.definition, None if _mentions(t.calculation, restrictions) else t.calculation)
                   for t in glossary]
    messages = prompts.sql_messages(
        schema_context, question, today, [(e.question, e.sql) for e in examples], definitions,
        history=conversation.turns if conversation else None,
        calendar=[n.text() for n in lang.calendar_notes(question, today)],
    )
    result = AskResult(question=question, status="failed", model=llm.model, examples_used=len(examples),
                       glossary_terms=[t.term for t in glossary],
                       follow_up_of=conversation.parent_id if conversation else None,
                       context=conversation.context if conversation else None, language=answer_language)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        result.attempts = attempt
        reply = llm.chat(messages).text  # LLMError propagates -> 503
        lane = _lane(reply)

        if lane == "about_data":
            # Lane 2: a question ABOUT the data -> described from the stored profile, no query.
            result.status = "about_data"
            result.explanation = llm.chat(
                prompts.about_data_messages(schema_context, search, definitions, answer_language), temperature=0.2, max_tokens=400
            ).text.replace("**", "").strip()
            break
        if lane == "off_topic":
            result.status = "off_topic"
            result.error = prompts.OFF_TOPIC_MESSAGES.get(answer_language, prompts.OFF_TOPIC_MESSAGE)
            break
        if prompts.CANNOT_ANSWER in reply:
            result.status = "cannot_answer"
            result.error = reply.split(prompts.CANNOT_ANSWER, 1)[1].strip(" :`\n") or None
            result.sql = None
            break

        candidate = extract_sql(reply)
        result.sql = candidate
        try:
            safe_sql = validate_sql(candidate, allowed_tables, settings.query_max_rows)
            result.sql = safe_sql
            data = execute_readonly(
                membership.organization_id,
                restrictions.apply(safe_sql),  # hidden columns don't exist for this person
                settings.query_max_rows,
                settings.query_timeout_ms,
            )
        except (UnsafeSQLError, QueryExecutionError) as exc:
            result.error = str(exc)
            # Self-correction: show the model its own SQL and the error, try once more.
            messages += [
                {"role": "assistant", "content": reply},
                {"role": "user", "content": prompts.FIX_PROMPT.format(error=exc)},
            ]
            continue

        result.status = "success"
        result.error = None
        result.columns = data.columns
        result.rows = jsonable_encoder(data.rows)
        result.row_count = len(data.rows)
        result.truncated = data.truncated
        break

    if result.status == "success" and explain and result.rows:
        result.explanation = _explain(llm, question, result.columns, result.rows, result.context, answer_language)

    result.duration_ms = int((time.perf_counter() - started) * 1000)
    result.dataset_ids = _datasets_used(result, datasets, dataset_id)
    if not log:
        return result
    entry = QueryLog(
        organization_id=membership.organization_id,
        user_id=membership.user_id,
        question=question,
        sql=result.sql,
        status=result.status,
        error=result.error,
        explanation=result.explanation,
        row_count=result.row_count if result.status == "success" else None,
        attempts=result.attempts,
        duration_ms=result.duration_ms,
        model=result.model,
        dataset_ids=result.dataset_ids,
        follow_up_of_id=result.follow_up_of,
        context=result.context,
        language=answer_language,
    )
    db.add(entry)
    db.commit()
    result.id = entry.id
    return result


def _mentions(text: str | None, restrictions) -> bool:
    """Does a glossary calculation name a column hidden from this person? (then it is left out)"""
    if not text or not restrictions:
        return False
    words = set(re.findall(r"\w+", text.lower()))
    return any(words & {c.lower() for c in cols} for cols in restrictions.hidden.values())


def _datasets_used(result: AskResult, datasets: list[Dataset], chosen: uuid.UUID | None) -> list[str]:
    """For filtering History: the chosen dataset, else the tables the SQL read
    (a sales+products join belongs to both), else every dataset an about-data answer described."""
    if chosen is not None:
        return [str(chosen)]
    if result.sql:
        tables = referenced_tables(result.sql)
        return [str(d.id) for d in datasets if d.table_name in tables]
    if result.status == "about_data":
        return [str(d.id) for d in datasets]
    return []


def _lane(reply: str) -> str:
    """Which lane the model chose: 'about_data', 'off_topic', or 'sql' (incl. CANNOT_ANSWER)."""
    head = reply.strip().strip("`").strip().upper()
    if head.startswith(prompts.ABOUT_DATA):
        return "about_data"
    if head.startswith(prompts.OFF_TOPIC):
        return "off_topic"
    return "sql"


def _explain(llm: LLMClient, question: str, columns: list[str], rows: list[list[Any]],
             context: str | None = None, language: str | None = None) -> str | None:
    try:
        text = llm.chat(
            prompts.explain_messages(question, columns, rows, len(rows), context, language),
            temperature=0.2,
            max_tokens=400 if language == "am" else 200,  # Ge'ez script takes more tokens
        ).text
        return text.replace("**", "").strip()  # hosted models like Markdown bold; the UI shows plain text
    except LLMError:
        return None  # the answer is still useful without it


def explain_logged_query(
    db: Session, membership: Membership, log_id: uuid.UUID, llm: LLMClient | None = None
) -> str | None:
    """Explains a previous successful answer (re-runs its SQL read-only, then asks the LLM).

    Lets the UI show the table immediately and load the explanation afterwards.
    """
    log = db.scalar(
        select(QueryLog).where(
            QueryLog.id == log_id, QueryLog.organization_id == membership.organization_id
        )
    )
    if log is None or log.status != "success" or not log.sql:
        raise QueryLogNotFound()
    restrictions = org_restrictions(db, membership)
    if restrictions.blocks(log.sql):
        raise QueryLogNotFound()  # it read columns this person can't see
    if log.explanation:
        return log.explanation

    settings = get_settings()
    try:
        sql = restrictions.apply(log.sql)
    except UnsafeSQLError as exc:
        raise QueryExecutionError(str(exc)) from exc
    data = execute_readonly(
        membership.organization_id, sql, settings.query_max_rows, settings.query_timeout_ms
    )
    if not data.rows:
        return None
    log.explanation = _explain(
        llm or LLMClient.from_settings(), log.question, data.columns, jsonable_encoder(data.rows), log.context,
        log.language or lang.detect(log.question),
    )
    db.commit()
    return log.explanation
