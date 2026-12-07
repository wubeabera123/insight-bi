"""'Why did X change?': splits a change between two periods into its drivers.

Deterministic math, no LLM: for every low-cardinality text column (branch, category,
payment method...) we compute each segment's value in both periods and its share of
the total change. Shares within one dimension add up to 100%. The LLM is only used
afterwards to put these verified numbers into words.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.executor import execute_readonly
from app.ai.llm import LLMClient
from app.core.config import get_settings
from app.core.identifiers import assert_identifier
from app.models import Dataset, Membership
from app.services.access import view_of

MAX_SEGMENTS_PER_DIMENSION = 12
TOP_DRIVERS = 6
NUMERIC_TYPES = {"integer", "number"}
DATE_TYPES = {"date", "datetime"}


class InsightError(ValueError):
    """The request doesn't fit the dataset (unknown column, wrong type...)."""


class DatasetNotFound(Exception):
    pass


@dataclass
class Period:
    start: date  # inclusive
    end: date  # exclusive

    @property
    def label(self) -> str:
        last_day = date.fromordinal(self.end.toordinal() - 1)
        if self.start.day == 1 and last_day.month == self.start.month and self.end.day == 1:
            return self.start.strftime("%B %Y")  # a whole calendar month
        return f"{self.start.isoformat()} to {last_day.isoformat()}"


@dataclass
class Segment:
    value: str
    a: float
    b: float
    change: float
    change_pct: float | None  # vs. period A; None when A is 0
    share_of_change: float | None  # % of the total change; None when the total didn't move


@dataclass
class Dimension:
    column: str
    label: str
    segments: list[Segment]


@dataclass
class Driver:
    dimension: str
    dimension_label: str
    segment: Segment


@dataclass
class ChangeAnalysis:
    dataset_id: uuid.UUID
    dataset_name: str
    metric: str | None  # None = number of rows
    metric_label: str
    date_column: str
    period_a: dict[str, Any]
    period_b: dict[str, Any]
    total_a: float
    total_b: float
    change: float
    change_pct: float | None
    dimensions: list[Dimension] = field(default_factory=list)
    top_drivers: list[Driver] = field(default_factory=list)


# ---------- pure math (unit-tested) ----------

def build_segments(rows: list[tuple[Any, Any, Any]], total_change: float) -> list[Segment]:
    """rows: (segment value, period A value, period B value). Sorted by size of change."""
    segments = []
    for value, a, b in rows:
        a, b = float(a or 0), float(b or 0)
        change = b - a
        segments.append(
            Segment(
                value="(blank)" if value is None else str(value),
                a=round(a, 2),
                b=round(b, 2),
                change=round(change, 2),
                change_pct=round(100 * change / a, 1) if a else None,
                share_of_change=round(100 * change / total_change, 1) if total_change else None,
            )
        )
    return sorted(segments, key=lambda s: abs(s.change), reverse=True)


def pick_top_drivers(dimensions: list[Dimension], total_change: float, limit: int = TOP_DRIVERS) -> list[Driver]:
    """Biggest segments moving in the same direction as the total.

    Overlapping dimensions describe the same slice (city 'Hawassa' == branch 'Hawassa'
    == region 'Sidama'), so a segment with identical A/B values to one already picked is skipped.
    """
    if not total_change:
        return []
    candidates = [
        Driver(d.column, d.label, s)
        for d in dimensions
        for s in d.segments
        if s.change and (s.change > 0) == (total_change > 0)
    ]
    candidates.sort(key=lambda drv: abs(drv.segment.change), reverse=True)
    picked: list[Driver] = []
    seen: set[tuple[float, float]] = set()
    for driver in candidates:
        key = (driver.segment.a, driver.segment.b)
        if key in seen:
            continue
        seen.add(key)
        picked.append(driver)
        if len(picked) == limit:
            break
    return picked


# ---------- database ----------

def _column(dataset: Dataset, name: str) -> dict[str, Any]:
    for c in dataset.columns:
        if c["name"] == name:
            return c
    raise InsightError(f"Column '{name}' is not in dataset '{dataset.name}'")


def analyze_change(
    db: Session,
    membership: Membership,
    dataset_id: uuid.UUID,
    metric: str | None,
    date_column: str,
    period_a: Period,
    period_b: Period,
) -> ChangeAnalysis:
    dataset = db.scalar(
        select(Dataset).where(
            Dataset.id == dataset_id, Dataset.organization_id == membership.organization_id
        )
    )
    if dataset is None:
        raise DatasetNotFound()
    dataset = view_of(membership, dataset)  # restricted columns can't be analysed by those who can't see them

    if metric is not None and _column(dataset, metric)["type"] not in NUMERIC_TYPES:
        raise InsightError(f"'{metric}' is not a numeric column")
    if _column(dataset, date_column)["type"] not in DATE_TYPES:
        raise InsightError(f"'{date_column}' is not a date column")
    for p in (period_a, period_b):
        if p.end <= p.start:
            raise InsightError("Each period must end after it starts")

    table = f'"{assert_identifier(dataset.table_name)}"'
    dcol = f'"{assert_identifier(date_column)}"'
    agg = f'SUM("{assert_identifier(metric)}")' if metric else "COUNT(*)"
    # Dates come from validated `date` objects, so their ISO form is safe to inline.
    in_a = f"{dcol} >= '{period_a.start.isoformat()}' AND {dcol} < '{period_a.end.isoformat()}'"
    in_b = f"{dcol} >= '{period_b.start.isoformat()}' AND {dcol} < '{period_b.end.isoformat()}'"
    a_expr = f"COALESCE({agg} FILTER (WHERE {in_a}), 0)"
    b_expr = f"COALESCE({agg} FILTER (WHERE {in_b}), 0)"
    where = f"WHERE ({in_a}) OR ({in_b})"

    settings = get_settings()

    def run(sql: str) -> list[list[Any]]:
        return execute_readonly(membership.organization_id, sql, 1000, settings.query_timeout_ms).rows

    total_a, total_b = (float(v) for v in run(f"SELECT {a_expr}, {b_expr} FROM {table} {where}")[0])
    total_change = total_b - total_a

    dimensions = []
    for col in dataset.columns:
        # Categorical columns only: listed values (<= 20 distinct) from the upload profile.
        if col["type"] != "text" or len(col.get("values") or []) < 2:
            continue
        name = f'"{assert_identifier(col["name"])}"'
        rows = run(f"SELECT {name}, {a_expr}, {b_expr} FROM {table} {where} GROUP BY 1")
        segments = build_segments([tuple(r) for r in rows], total_change)
        dimensions.append(
            Dimension(col["name"], col.get("original_name") or col["name"], segments[:MAX_SEGMENTS_PER_DIMENSION])
        )

    metric_label = (_column(dataset, metric).get("original_name") or metric) if metric else "Number of rows"
    return ChangeAnalysis(
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        metric=metric,
        metric_label=metric_label,
        date_column=date_column,
        period_a={"start": period_a.start, "end": period_a.end, "label": period_a.label},
        period_b={"start": period_b.start, "end": period_b.end, "label": period_b.label},
        total_a=round(total_a, 2),
        total_b=round(total_b, 2),
        change=round(total_change, 2),
        change_pct=round(100 * total_change / total_a, 1) if total_a else None,
        dimensions=dimensions,
        top_drivers=pick_top_drivers(dimensions, total_change),
    )


# ---------- plain-language summary (LLM only words, never math) ----------

SUMMARY_PROMPT = """You are a business analyst explaining a change in a metric to a business owner.
You get pre-computed, verified numbers. Use ONLY these numbers; never calculate new ones.

Reply with EXACTLY these 4 lines, each a single sentence of at most 40 words.
No bold, no sub-bullets, no extra lines, and do not copy the input lines verbatim:
Headline: <what changed, from what to what, by how much>
Drivers: <the top 2 or 3 drivers, each with its own change and its own share; never combine shares>
Spread: <broad-based or concentrated, exactly as the "Spread" fact says>
Next: <one concrete question worth checking next>

The data shows WHERE the change happened, not WHY. Do not state external causes
(weather, holidays, competitors, marketing) as facts. Several dimensions overlap
(e.g. a city and its branch), so don't count the same slice twice.
Format money with thousands separators. No headings, no SQL."""


def _segment_line(label: str, s: Segment) -> str:
    pct = "new" if s.change_pct is None else f"{s.change_pct:+.1f}%"
    share = "" if s.share_of_change is None else f", {s.share_of_change:.1f}% of the total change"
    return f"{label}: {s.a:,.0f} -> {s.b:,.0f} ({s.change:+,.0f}, {pct}{share})"


def change_spread(analysis: ChangeAnalysis) -> str:
    """'broad-based' if most segments moved with the total, else 'concentrated' (computed, not guessed)."""
    moving = [s for d in analysis.dimensions for s in d.segments if s.change]
    if not moving or not analysis.change:
        return "no change"
    same = sum(1 for s in moving if (s.change < 0) == (analysis.change < 0))
    share = same / len(moving)
    kind = "broad-based" if share >= 0.75 else "concentrated in a few segments"
    return f"{kind} ({same} of {len(moving)} segments across all dimensions moved the same way)"


def summary_facts(analysis: ChangeAnalysis) -> str:
    """Compact plain-text facts for the prompt (~4x fewer tokens than JSON: matters on a CPU)."""
    pct = "n/a" if analysis.change_pct is None else f"{analysis.change_pct:+.1f}%"
    lines = [
        f"Metric: {analysis.metric_label} (dataset: {analysis.dataset_name})",
        f"{analysis.period_a['label']}: {analysis.total_a:,.0f}",
        f"{analysis.period_b['label']}: {analysis.total_b:,.0f}",
        f"Change: {analysis.change:+,.0f} ({pct})",
        f"Spread: {change_spread(analysis)}",
        "",
        "Biggest drivers (same direction as the total). Each share below is that ONE segment's share;",
        "segments from different dimensions overlap (an order has a branch AND a category AND a payment method),",
        "so these shares must NEVER be added together or described as a combined total:",
        *(f"- {_segment_line(f'{d.dimension_label} {d.segment.value}', d.segment)}" for d in analysis.top_drivers),
        "",
        "Largest movers per dimension:",
    ]
    for dim in analysis.dimensions:
        movers = "; ".join(_segment_line(s.value, s) for s in dim.segments[:2])
        moved = sum(1 for s in dim.segments if (s.change < 0) == (analysis.change < 0) and s.change)
        lines.append(f"- {dim.label} ({moved} of {len(dim.segments)} moved the same way): {movers}")
    return "\n".join(lines)


def summarize_change(analysis: ChangeAnalysis, llm: LLMClient | None = None) -> str:
    """Raises LLMError when the model fails, so the UI can say why."""
    reply = (llm or LLMClient.from_settings()).chat(
        [
            {"role": "system", "content": SUMMARY_PROMPT},
            {"role": "user", "content": summary_facts(analysis)},
        ],
        temperature=0.2,
        max_tokens=320,
    )
    return reply.text.replace("**", "").strip()  # small models add bold despite instructions
