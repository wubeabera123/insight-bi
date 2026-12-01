"""Decides whether the AI's query result is the same answer as the gold result.

Lenient on PRESENTATION, strict on VALUES:
  - column names and column order don't matter; extra columns are allowed
  - numbers match within a small tolerance (58.08 == 58.1, Decimal == float)
  - row order matters only when the question implies it (`ordered`)
  - but the row count must match and every expected column's values must be present
"""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

REL_TOL = 0.005  # 0.5%: tolerates rounding (58.08 vs 58.1), not a different answer
ABS_TOL = 0.01


def normalize(value: Any) -> Any:
    """Puts every value in one comparable form: float, ISO date string, or lowercase text."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    if isinstance(value, datetime):
        value = value.replace(tzinfo=None)
        return value.date().isoformat() if value.time() == time(0) else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    try:
        return float(text.replace(",", ""))  # "1,234.5" -> 1234.5
    except ValueError:
        pass
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:  # JSON-encoded dates/datetimes: "2026-04-01T00:00:00+00:00" -> "2026-04-01"
            return normalize(datetime.fromisoformat(text))
        except ValueError:
            pass
    return text.lower()


def values_equal(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= max(ABS_TOL, REL_TOL * abs(b))
    return a == b


def _sort_key(value: Any) -> tuple:
    # Mixed types can't be compared directly: sort by (type rank, value).
    if value is None:
        return (0, 0)
    if isinstance(value, (bool, float)):
        return (1, float(value))
    return (2, str(value))


def _column(rows: list[list[Any]], index: int) -> list[Any]:
    return [normalize(row[index]) for row in rows]


def _columns_match(gold: list[Any], pred: list[Any], ordered: bool) -> bool:
    if len(gold) != len(pred):
        return False
    if not ordered:
        gold, pred = sorted(gold, key=_sort_key), sorted(pred, key=_sort_key)
    return all(values_equal(p, g) for g, p in zip(gold, pred))


def _numbers(rows: list[list[Any]]) -> list[float]:
    return [v for row in rows for v in map(normalize, row) if isinstance(v, float)]


def compare_results(
    gold_columns: list[str],
    gold_rows: list[list[Any]],
    pred_columns: list[str],
    pred_rows: list[list[Any]],
    ordered: bool = False,
    key_columns: list[str] | None = None,
    match: str = "columns",
) -> tuple[bool, str]:
    """Returns (is_correct, short reason)."""
    if match == "numbers":
        # Layout-free: every gold number must appear somewhere in the prediction.
        remaining = _numbers(pred_rows)
        for expected in _numbers(gold_rows):
            hit = next((i for i, got in enumerate(remaining) if values_equal(got, expected)), None)
            if hit is None:
                return False, f"expected value {expected:,.2f} not found in result"
            remaining.pop(hit)
        return True, "all expected numbers present"

    if len(pred_rows) != len(gold_rows):
        return False, f"returned {len(pred_rows)} rows, expected {len(gold_rows)}"

    wanted = key_columns or gold_columns
    used: set[int] = set()
    for name in wanted:
        gold_col = _column(gold_rows, gold_columns.index(name))
        found = next(
            (
                i
                for i in range(len(pred_columns))
                if i not in used and _columns_match(gold_col, _column(pred_rows, i), ordered)
            ),
            None,
        )
        if found is None:
            return False, f"no column matches expected '{name}'" + (" (in this order)" if ordered else "")
        used.add(found)
    return True, "match"
