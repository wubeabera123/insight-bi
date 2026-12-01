from datetime import date

import uuid

from app.services.insights import (
    ChangeAnalysis,
    Dimension,
    Period,
    build_segments,
    change_spread,
    pick_top_drivers,
)


def analysis_with(dimensions: list[Dimension], change: float) -> ChangeAnalysis:
    return ChangeAnalysis(
        dataset_id=uuid.uuid4(), dataset_name="d", metric="m", metric_label="M", date_column="d",
        period_a={}, period_b={}, total_a=100, total_b=100 + change, change=change, change_pct=None,
        dimensions=dimensions,
    )


def test_spread_is_broad_when_almost_everything_fell():
    segs = build_segments([("A", 10, 5), ("B", 10, 6), ("C", 10, 7), ("D", 10, 8)], total_change=-14)
    assert change_spread(analysis_with([Dimension("x", "X", segs)], -14)).startswith("broad-based (4 of 4")


def test_spread_is_concentrated_when_one_segment_drives_it():
    segs = build_segments([("A", 50, 10), ("B", 10, 12), ("C", 10, 13), ("D", 10, 11)], total_change=-34)
    assert change_spread(analysis_with([Dimension("x", "X", segs)], -34)).startswith("concentrated")


def test_period_label_for_whole_month_and_custom_range():
    assert Period(date(2026, 10, 1), date(2026, 11, 1)).label == "October 2026"
    assert Period(date(2026, 10, 5), date(2026, 10, 12)).label == "2026-10-05 to 2026-10-11"


def test_segments_shares_add_up_to_100_percent():
    # total: 300 -> 200 (change -100)
    rows = [("Bole", 100, 90), ("Hawassa", 150, 70), ("Adama", 50, 40)]
    segments = build_segments(rows, total_change=-100)
    assert [s.value for s in segments] == ["Hawassa", "Bole", "Adama"]  # biggest change first
    assert segments[0].change == -80
    assert segments[0].change_pct == -53.3
    assert segments[0].share_of_change == 80.0
    assert round(sum(s.share_of_change for s in segments), 1) == 100.0


def test_new_segment_has_no_percentage_change():
    [segment] = build_segments([("New branch", 0, 50)], total_change=50)
    assert segment.change_pct is None
    assert segment.share_of_change == 100.0


def test_null_segment_is_labelled_blank():
    [segment] = build_segments([(None, 10, 5)], total_change=-5)
    assert segment.value == "(blank)"


def test_no_total_change_means_no_share_and_no_drivers():
    segments = build_segments([("A", 10, 5), ("B", 5, 10)], total_change=0)
    assert all(s.share_of_change is None for s in segments)
    assert pick_top_drivers([Dimension("branch", "Branch", segments)], total_change=0) == []


def test_drivers_follow_direction_and_skip_duplicate_slices():
    total_change = -100
    branch = Dimension("branch", "Branch", build_segments([("Hawassa", 150, 70), ("Bole", 100, 120)], total_change))
    city = Dimension("city", "City", build_segments([("Hawassa", 150, 70)], total_change))  # same slice
    category = Dimension("category", "Category", build_segments([("Electronics", 200, 150)], total_change))

    drivers = pick_top_drivers([branch, city, category], total_change)
    labels = [(d.dimension, d.segment.value) for d in drivers]
    assert labels == [("branch", "Hawassa"), ("category", "Electronics")]  # city dup + growing Bole skipped
