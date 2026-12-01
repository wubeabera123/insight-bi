"""Prompt templates. Kept in one place so they are easy to review and evaluate."""

import json
from datetime import date
from typing import Any

CANNOT_ANSWER = "CANNOT_ANSWER"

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
10. If the question cannot be answered from these tables, reply exactly:
   {cannot}: <short reason>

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


def sql_messages(schema_context: str, question: str, today: date) -> list[dict[str, str]]:
    system = SQL_SYSTEM_PROMPT.format(
        today=today.isoformat(), cannot=CANNOT_ANSWER, schema=schema_context
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": question},
    ]


def explain_messages(
    question: str, columns: list[str], rows: list[list[Any]], total_rows: int
) -> list[dict[str, str]]:
    sample = [dict(zip(columns, r)) for r in rows[:20]]
    content = (
        f"Question: {question}\n"
        f"Result ({total_rows} rows, first {len(sample)} shown):\n"
        f"{json.dumps(sample, default=str, ensure_ascii=False)}"
    )
    return [
        {"role": "system", "content": EXPLAIN_SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]
