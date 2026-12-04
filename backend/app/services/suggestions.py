"""Suggested questions built from the organization's own data (no LLM: instant and free).

Each upload is profiled (column types, the exact values of category columns, date
ranges), so suggestions only mention columns and values that exist, and use real
periods ("in October 2026"). That makes them answerable and shows users what their
data can do.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.models import Dataset

MAX_SUGGESTIONS = 6
PER_DATASET = 3  # when showing all datasets, so several of them get a turn

SUM_WORDS = re.compile(r"(total|revenue|amount|sales|income|cost|spend|profit|value)", re.I)
AVG_WORDS = re.compile(r"(salary|wage|price|rating|score|age|rate|duration|days)", re.I)
QTY_WORDS = re.compile(r"(quantity|qty|units|volume)", re.I)
ID_LIKE = re.compile(r"(^id$|_id$|^id_|code$|number$|^no$)", re.I)


@dataclass
class Suggestion:
    question: str
    dataset: str
    dataset_id: uuid.UUID  # clicking it asks about THIS table only (two sales files can share questions)


def _label(column: dict[str, Any]) -> str:
    """'Monthly Salary (ETB)' -> 'monthly salary'; keeps the user's own wording."""
    text = re.sub(r"\(.*?\)", "", column.get("original_name") or column["name"])
    text = re.sub(r"[_\s]+", " ", text).strip()
    return text.lower() or column["name"]


def _plural(word: str) -> str:
    if word.endswith("s"):
        return word
    if word.endswith("y") and not word.endswith(("ay", "ey", "oy", "uy")):
        return word[:-1] + "ies"
    return word + "s"


def _noun(dataset: Dataset) -> str:
    """What one row is: 'orders' from order_id, 'employees' from employee_id, else the
    dataset's own name ('products'). Never a vague 'records': the AI may read that as
    rows of ANOTHER table (it once joined sales to answer a product question)."""
    for col in dataset.columns:
        m = re.match(r"^([a-z]+)_id$", col["name"])
        if m and m.group(1) not in ("row", "record"):
            return _plural(m.group(1))
    name = re.sub(r"[^a-z ]", "", dataset.name.lower()).strip()
    return _plural(name) if name and " " not in name else "records"


def _last_full_month(max_date: Any) -> date | None:
    """Data ending 2026-11-27 -> October 2026 (the latest COMPLETE month)."""
    try:
        end = date.fromisoformat(str(max_date)[:10])
    except ValueError:
        return None
    next_day = end + timedelta(days=1)
    month_start = end.replace(day=1)
    if next_day.month != end.month:  # data runs to the month's last day
        return month_start
    return (month_start - timedelta(days=1)).replace(day=1)


def suggest_for_dataset(dataset: Dataset) -> list[str]:
    cols = dataset.columns
    numeric = [c for c in cols if c["type"] in ("integer", "number") and not ID_LIKE.search(c["name"])]
    dates = [c for c in cols if c["type"] in ("date", "datetime") and c.get("max")]
    dims = [c for c in cols if c["type"] == "text" and 2 <= len(c.get("values") or []) <= 20 and not ID_LIKE.search(c["name"])]

    sum_metric = next((c for c in numeric if SUM_WORDS.search(c["name"])), None)
    avg_metric = next((c for c in numeric if AVG_WORDS.search(c["name"]) and c is not sum_metric), None)
    qty_metric = next((c for c in numeric if QTY_WORDS.search(c["name"])), None)
    metric = sum_metric or avg_metric
    noun = _noun(dataset)
    # status-like column (2-4 values, e.g. Active/Resigned) vs grouping dimensions
    status = next((c for c in dims if len(c["values"]) <= 4 and re.search(r"(status|state|stage|type)", c["name"], re.I)), None)
    # Most useful groupings first: 3+ values (department, branch) before 2-value ones (gender).
    groupers = sorted((c for c in dims if c is not status), key=lambda c: len(c["values"]) < 3)
    month = _last_full_month(dates[0]["max"]) if dates else None
    # A month filter only makes sense for transaction amounts (revenue in October), not
    # for attributes like salary (that would filter employees by hire month).
    in_month = f" in {month:%B %Y}" if month and metric is sum_metric else ""

    def measure(c: dict[str, Any], per: dict[str, Any] | None = None) -> str:
        if c is sum_metric:
            return _label(c) if "total" in _label(c) else f"total {_label(c)}"
        # One row per value (a product catalog): "average price per product" is just "price".
        if per is not None and len(per["values"]) >= dataset.row_count:
            return _label(c)
        return f"average {_label(c)}"

    out: list[str] = []
    if metric and groupers:
        out.append(f"Which {_label(groupers[0])} had the highest {measure(metric, groupers[0])}{in_month}?")
    if sum_metric and dates and month:
        out.append(f"What was the {measure(sum_metric)} per month in {month.year}?")
    if status:
        values = status["values"]
        out.append(f"How many {noun} are {values[0]}?")
        if len(values) >= 2:
            out.append(f"What percentage of {noun} are {values[1]}?")
    big = max(groupers, key=lambda c: len(c["values"]), default=None)
    if big and (qty_metric or metric) and len(big["values"]) >= 6:
        by = qty_metric or metric
        out.append(f"What are the top 5 {_plural(_label(big))} by {measure(by, big) if by is not qty_metric else _label(by)}?")
    if metric and len(groupers) >= 2:
        out.append(f"Show the {measure(metric)} by {_label(groupers[1])}")
    if avg_metric and avg_metric is not metric and groupers:
        out.append(f"What is the average {_label(avg_metric)} by {_label(groupers[0])}?")
    if groupers and not metric:
        out.append(f"How many {noun} are there per {_label(groupers[0])}?")
    if sum_metric and groupers and month and len(groupers[0]["values"]) >= 1:
        prev = (month - timedelta(days=1)).replace(day=1)
        value = groupers[0]["values"][0]
        out.append(f"Compare the {measure(sum_metric)} for {value} in {prev:%B %Y} and {month:%B %Y}")
    if dates and not sum_metric:
        out.append(f"How many {noun} per year by {_label(dates[0])}?")
    # de-duplicate, keep order
    seen: set[str] = set()
    return [q for q in out if not (q in seen or seen.add(q))]


def suggest_questions(datasets: list[Dataset]) -> list[Suggestion]:
    """Up to 6 suggestions, newest upload first (that's usually what the user wants to explore).

    With one dataset, all 6 come from it. With several, each gets up to 3 in turn. The same
    question for two datasets (e.g. two sales files) is kept once per dataset, because each
    suggestion is answered from its own table.
    """
    ranked = sorted(datasets, key=lambda d: d.created_at.timestamp() if d.created_at else 0, reverse=True)
    per_dataset = [(d, suggest_for_dataset(d)) for d in ranked]
    first_pass = MAX_SUGGESTIONS if len(ranked) == 1 else PER_DATASET
    result: list[Suggestion] = []
    seen: set[tuple[uuid.UUID, str]] = set()
    for limit in (first_pass, MAX_SUGGESTIONS):  # second pass fills any free slots
        for d, questions in per_dataset:
            for q in questions[:limit]:
                if len(result) >= MAX_SUGGESTIONS:
                    return result
                if (d.id, q) not in seen:
                    seen.add((d.id, q))
                    result.append(Suggestion(q, d.name, d.id))
    return result
