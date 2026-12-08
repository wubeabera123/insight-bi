"""Prompt templates. Kept in one place so they are easy to review and evaluate."""

import json
from datetime import date
from typing import Any

CANNOT_ANSWER = "CANNOT_ANSWER"
ABOUT_DATA = "ABOUT_DATA"  # question about the dataset itself -> described, not queried
OFF_TOPIC = "OFF_TOPIC"  # unrelated to the data -> politely declined

SQL_SYSTEM_PROMPT = """You are an expert PostgreSQL data analyst.
Translate the user's business question into ONE PostgreSQL SELECT query.

Rules:
1. Use ONLY the tables and columns listed below. Never invent tables or columns.
2. Write a single read-only SELECT (WITH/CTEs are fine). Never modify data.
3. Do not prefix table names with a schema.
4. Text values are case-sensitive: use the exact values listed below, or ILIKE for partial matches.
5. For date ranges use: column >= start AND column < start_of_next_period.
6. Use clear column aliases (e.g. total_revenue). Round money to 2 decimals with ROUND(x::numeric, 2).
7. Today is {today}. Interpret "this month", "last month", "this year" relative to today.
8. Integer division truncates in PostgreSQL (3 / 4 = 0). For ratios and percentages write
   100.0 * part / total so the result is a decimal.
9. Never invent a business metric the tables cannot measure. For example, there is no cost,
   profit, customer or employee data unless a column for it is listed below; do not approximate it.
10. If the question is about the data itself rather than asking for values (what this data is,
   what columns or fields it has, what it covers, what questions could be asked), reply exactly:
   {about}
11. If the question has nothing to do with this data or business analysis (general knowledge,
   writing, coding, chit-chat), reply exactly:
   {off_topic}
12. If it is a question about values but these tables cannot answer it, reply exactly:
   {cannot}: <short reason, in the language of the question>
13. The question may be in Amharic or another language. Understand it in that language, but in
   the SQL always use the exact values listed below (e.g. ቦሌ or "bole" -> 'Bole').

Return ONLY the SQL inside a ```sql code block. No explanation.

Database tables:
{schema}"""

FIX_PROMPT = """That query failed with this error:
{error}

Fix the query. Return ONLY the corrected SQL inside a ```sql code block."""

EXPLAIN_SYSTEM_PROMPT = """You are a business analyst talking to a business owner.
Explain the query result in 1-3 short sentences using the actual numbers.
Format money with thousands separators and the currency (e.g. ETB 1,234,567).
Do not mention SQL, tables or columns. Do not invent numbers that are not in the result."""


EXAMPLES_PROMPT = """

Verified examples: questions from this company whose answers users marked correct.
Reuse their conventions (which columns mean what, how periods are defined) when they fit
the new question; ignore them when they don't.
{examples}"""


CALENDAR_PROMPT = """

Dates in the question (already converted from the Ethiopian calendar, use these exact ranges):
{notes}"""


ANSWER_LANGUAGE = {
    "am": (
        "Write your answer in Amharic (አማርኛ), in a natural, professional tone. "
        "Write money as ብር 1,234,567 and keep numbers in Western digits. "
        "Keep names from the data (branches, products, cities) exactly as they are."
    ),
}


def in_language(system: str, language: str | None) -> str:
    """Adds the answer-language instruction ('en' needs none)."""
    note = ANSWER_LANGUAGE.get(language or "en")
    return f"{system}\n\n{note}" if note else system


FOLLOW_UP_PROMPT = """

This is a conversation. The user may ask a follow-up that refers to their earlier questions
("now only for Hawassa", "what about last year?", "split it by month", "and the top 5?").
Treat a follow-up as a change to the previous query: keep its metrics, filters and periods,
and change only what the follow-up asks for. Always return the complete new query.
If the new question is unrelated to the earlier ones, answer it on its own."""


DEFINITIONS_PROMPT = """

Company definitions: this company's meaning of these terms. When the question uses one,
follow the definition exactly (it overrides any general meaning of the word).
{definitions}"""


def definitions_text(definitions: list[tuple[str, str, str | None]]) -> str:
    """(term, definition, calculation) -> one bullet per term."""
    lines = []
    for term, definition, calculation in definitions:
        line = f"- {term}: {definition.rstrip('. ')}."
        if calculation:
            line += f" Calculation: {calculation}"
        lines.append(line)
    return "\n".join(lines)


def sql_messages(
    schema_context: str,
    question: str,
    today: date,
    examples: list[tuple[str, str]] | None = None,
    definitions: list[tuple[str, str, str | None]] | None = None,
    history: list[tuple[str, str]] | None = None,
    calendar: list[str] | None = None,
) -> list[dict[str, str]]:
    """`examples` are (question, sql) pairs users marked correct (see services/feedback.py);
    `definitions` are glossary terms relevant to the question (see services/glossary.py);
    `history` is the conversation so far, oldest first: (question, sql) of earlier answers."""
    system = SQL_SYSTEM_PROMPT.format(
        today=today.isoformat(),
        cannot=CANNOT_ANSWER,
        about=ABOUT_DATA,
        off_topic=OFF_TOPIC,
        schema=schema_context,
    )
    if definitions:
        system += DEFINITIONS_PROMPT.format(definitions=definitions_text(definitions))
    if examples:
        shown = "\n\n".join(f"Question: {q}\n```sql\n{sql}\n```" for q, sql in examples)
        system += EXAMPLES_PROMPT.format(examples=shown)
    if calendar:  # Ethiopian-calendar dates in the question, converted exactly (see ai/language.py)
        system += CALENDAR_PROMPT.format(notes="\n".join(f"- {n}" for n in calendar))
    if history:
        system += FOLLOW_UP_PROMPT
    turns = []
    for earlier, sql in history or []:  # earlier answers as real chat turns
        turns += [{"role": "user", "content": earlier}, {"role": "assistant", "content": f"```sql\n{sql}\n```"}]
    return [{"role": "system", "content": system}, *turns, {"role": "user", "content": question}]


def explain_messages(
    question: str, columns: list[str], rows: list[list[Any]], total_rows: int, context: str | None = None,
    language: str | None = None,
) -> list[dict[str, str]]:
    """`context`: the earlier questions when this one is a follow-up."""
    sample = [dict(zip(columns, r)) for r in rows[:20]]
    asked = f"Earlier questions: {context}\nFollow-up question: {question}" if context else f"Question: {question}"
    content = (
        f"{asked}\n"
        f"Result ({total_rows} rows, first {len(sample)} shown):\n"
        f"{json.dumps(sample, default=str, ensure_ascii=False)}"
    )
    return [
        {"role": "system", "content": in_language(EXPLAIN_SYSTEM_PROMPT, language)},
        {"role": "user", "content": content},
    ]


ABOUT_DATA_SYSTEM_PROMPT = """You describe a business dataset to its owner, who is not technical.
Use ONLY the table descriptions below: table names, row counts, column names and types, listed
values and ranges. Never state any other number: you have not run a query, so do not give totals,
averages, counts per group or trends.

Answer the user's question in plain language, in at most 6 short lines. When it fits, end with
2 or 3 example questions they could ask, as a short list starting with "You could ask:".
No SQL, no table or column code names in snake_case: use the readable names.

Tables:
{schema}"""

OFF_TOPIC_MESSAGE = (
    "I can only answer questions about your data. Try one of the suggested questions, "
    "or ask what this data contains."
)
OFF_TOPIC_MESSAGES = {
    "en": OFF_TOPIC_MESSAGE,
    "am": "ስለ እርስዎ መረጃ ብቻ ነው መመለስ የምችለው። ከተጠቆሙት ጥያቄዎች አንዱን ይሞክሩ፣ ወይም መረጃው ምን እንደያዘ ይጠይቁ።",
}


def about_data_messages(
    schema_context: str, question: str, definitions: list[tuple[str, str, str | None]] | None = None,
    language: str | None = None,
) -> list[dict[str, str]]:
    system = ABOUT_DATA_SYSTEM_PROMPT.format(schema=schema_context)
    if language == "am":
        system = system.replace('starting with "You could ask:"', 'starting with "ሊጠይቁ የሚችሉት:"')
    system = in_language(system, language)
    if definitions:  # "what does active customer mean here?"
        system += DEFINITIONS_PROMPT.format(definitions=definitions_text(definitions))
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": question},
    ]
