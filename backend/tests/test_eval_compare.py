from datetime import date, datetime, timezone
from decimal import Decimal

from evals.compare import compare_results, normalize


def test_normalize_unifies_types():
    assert normalize(Decimal("12.50")) == 12.5
    assert normalize(7) == 7.0
    assert normalize("1,234.5") == 1234.5
    assert normalize(" Bole ") == "bole"
    assert normalize(date(2026, 4, 20)) == "2026-04-20"
    assert normalize(datetime(2026, 4, 1, tzinfo=timezone.utc)) == "2026-04-01"
    # API results are JSON-encoded: ISO strings must compare equal to real dates
    assert normalize("2026-04-01T00:00:00+00:00") == "2026-04-01"
    assert normalize("2026-04-20") == "2026-04-20"


def test_same_answer_with_different_column_names_matches():
    ok, _ = compare_results(["revenue"], [[Decimal("100.00")]], ["total_sales_etb"], [[100.0]])
    assert ok


def test_rounding_difference_is_tolerated():
    ok, _ = compare_results(["pct"], [[Decimal("58.08")]], ["share"], [[58.1]])
    assert ok


def test_clearly_different_number_fails():
    ok, reason = compare_results(["pct"], [[58.08]], ["share"], [[0.5808]])
    assert not ok and "no column matches" in reason


def test_extra_columns_are_allowed():
    ok, _ = compare_results(["product"], [["Smartphone A15"]], ["product", "price"], [["Smartphone A15", 18500]])
    assert ok


def test_unordered_rows_match_in_any_order():
    gold = [["Bole", 10.0], ["Piassa", 5.0]]
    pred = [["Piassa", 5.0], ["Bole", 10.0]]
    assert compare_results(["branch", "rev"], gold, ["b", "r"], pred)[0]


def test_ordered_rows_must_keep_order():
    gold = [["Teff"], ["Soap"]]
    pred = [["Soap"], ["Teff"]]
    ok, reason = compare_results(["product"], gold, ["product"], pred, ordered=True)
    assert not ok and "in this order" in reason


def test_row_count_mismatch_fails():
    ok, reason = compare_results(["branch"], [["Bole"]], ["branch"], [["Bole"], ["Piassa"]])
    assert not ok and "rows" in reason


def test_key_columns_ignore_label_format():
    # Month labels differ ("2026-01-01" vs 1), but revenue per month is identical.
    gold = [[datetime(2026, 1, 1), 10.0], [datetime(2026, 2, 1), 20.0]]
    pred = [[1, 10.0], [2, 20.0]]
    assert compare_results(["month", "revenue"], gold, ["m", "r"], pred, ordered=True, key_columns=["revenue"])[0]


def test_numbers_mode_accepts_any_layout():
    gold = [[350007.85, 81954.10]]  # one row, two columns
    pred = [["September", 350007.85], ["October", 81954.1]]  # two rows
    assert compare_results(["sept", "oct"], gold, ["month", "rev"], pred, match="numbers")[0]


def test_numbers_mode_detects_missing_value():
    ok, reason = compare_results(["sept", "oct"], [[350007.85, 81954.10]], ["rev"], [[350007.85]], match="numbers")
    assert not ok and "81,954.10" in reason
