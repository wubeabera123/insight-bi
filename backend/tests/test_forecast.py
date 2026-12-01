from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.services.forecast import build_forecast, mape, to_daily


def synthetic_daily(days: int = 300, start: date = date(2025, 1, 1), noise: float = 5.0) -> pd.Series:
    """Upward trend + busy Saturdays + noise: the patterns ETS should learn."""
    rng = np.random.default_rng(0)
    rows = []
    for i in range(days):
        d = start + timedelta(days=i)
        value = 100 + 0.5 * i + (40 if d.weekday() == 5 else 0) + rng.normal(0, noise)
        rows.append((d, value))
    return to_daily(rows)


def test_to_daily_fills_missing_days_with_zero():
    s = to_daily([(date(2026, 1, 1), 10), (date(2026, 1, 4), 5)])
    assert list(s.values) == [10, 0, 0, 5]


def test_mape_ignores_zero_actuals():
    assert mape([100, 200, 0], [110, 180, 50]) == 10.0


def test_forecast_follows_trend_and_has_sensible_range():
    daily = synthetic_daily()
    history, forecast, test = build_forecast(daily, horizon_months=3)
    # Last day is 2025-10-27: October is partial, so history ends with September and the
    # forecast covers October (actual so far + rest) PLUS 3 full months after it.
    assert history[-1].month == "2025-09"
    assert [p.month for p in forecast] == ["2025-10", "2025-11", "2025-12", "2026-01"]
    assert forecast[0].actual_days == 27
    last = forecast[-1]
    for p in forecast:
        assert p.low <= p.value <= p.high
    assert last.value > history[-1].value  # trend continues upward


def test_partial_month_includes_actuals():
    daily = synthetic_daily(days=310)  # ends 2025-11-06: November is partial
    _, forecast, _ = build_forecast(daily, horizon_months=2)
    nov = forecast[0]
    assert nov.month == "2025-11"
    assert nov.actual_days == 6
    assert nov.actual_part == pytest.approx(daily["2025-11"].sum(), abs=0.01)  # rounded to cents
    assert nov.value > nov.actual_part  # actual so far + forecast for the rest


def test_backtest_beats_naive_on_trending_data():
    _, _, test = build_forecast(synthetic_daily(), horizon_months=3)
    assert test is not None and len(test.months) == 3
    assert test.model_mape < test.naive_mape  # a rising series: "same as last month" lags behind
    assert test.beats_naive
