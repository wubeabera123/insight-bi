"""Monthly forecasts with an 80% range, plus an honest backtest.

Method: ETS (exponential smoothing: additive error, damped additive trend, weekly
seasonality) fitted on DAILY totals, so it learns the trend and the weekday pattern.
500 simulated futures are summed per month -> point forecast + 80% interval.

Before trusting it, `backtest` hides the last N complete months, forecasts them from
the data before, and compares the error with a naive "same as last month" guess.
"""

import uuid
import warnings
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.executor import execute_readonly
from app.core.config import get_settings
from app.core.identifiers import assert_identifier
from app.models import Dataset, Membership
from app.services.access import view_of
from app.services.insights import DATE_TYPES, NUMERIC_TYPES, DatasetNotFound, InsightError

MIN_HISTORY_DAYS = 8 * 7  # weekly seasonality needs several full weeks
SIMULATIONS = 500
INTERVAL = (0.10, 0.90)  # 80% range


@dataclass
class MonthPoint:
    month: str  # "YYYY-MM"
    value: float
    low: float | None = None
    high: float | None = None
    actual_part: float | None = None  # partial month: what already happened
    actual_days: int | None = None


@dataclass
class Backtest:
    months: list[str]
    actual: list[float]
    model: list[float]
    naive: list[float]
    model_mape: float  # mean absolute % error
    naive_mape: float
    beats_naive: bool


@dataclass
class ForecastResult:
    dataset_id: uuid.UUID
    dataset_name: str
    metric: str | None
    metric_label: str
    method: str
    history: list[MonthPoint]
    forecast: list[MonthPoint]
    backtest: Backtest | None
    notes: list[str] = field(default_factory=list)


# ---------- pure functions (unit-tested) ----------

def to_daily(rows: list[list[Any]]) -> pd.Series:
    """[(day, value), ...] -> continuous daily series; days without rows are 0."""
    s = pd.Series({pd.Timestamp(d): float(v or 0) for d, v in rows}).sort_index()
    return s.asfreq("D", fill_value=0.0)


def mape(actual: list[float], predicted: list[float]) -> float:
    pairs = [(a, p) for a, p in zip(actual, predicted) if a]
    if not pairs:
        return float("nan")
    return round(100 * float(np.mean([abs(p - a) / abs(a) for a, p in pairs])), 1)


def month_end(month: pd.Period) -> pd.Timestamp:
    return month.to_timestamp(how="end").normalize()


def simulate_monthly(daily: pd.Series, until: pd.Timestamp, seed: int = 42) -> tuple[pd.Series, pd.DataFrame]:
    """Fits ETS on `daily` and returns (point forecast per month, simulated totals per month)."""
    from statsmodels.tsa.exponential_smoothing.ets import ETSModel  # heavy import, only when used

    horizon = (until - daily.index[-1]).days
    if horizon <= 0:
        raise InsightError("Nothing to forecast: the horizon ends before the data does")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # convergence chatter on noisy business data
        fit = ETSModel(
            daily.astype(float),
            error="add",
            trend="add",
            damped_trend=True,
            seasonal="add",
            seasonal_periods=7,
        ).fit(disp=False)
        point = fit.forecast(horizon)
        sims = fit.simulate(nsimulations=horizon, repetitions=SIMULATIONS, anchor="end", random_state=seed)
    point = point.clip(lower=0)
    sims = sims.clip(lower=0)
    by_month = point.index.to_period("M")
    return point.groupby(by_month).sum(), sims.groupby(sims.index.to_period("M")).sum()


def backtest(daily: pd.Series, last_complete: pd.Period, months: int) -> Backtest | None:
    """Hide the last `months` complete months, forecast them, compare with 'same as last month'."""
    test_months = [last_complete - i for i in range(months - 1, -1, -1)]
    train = daily[daily.index < test_months[0].to_timestamp()]
    if len(train) < MIN_HISTORY_DAYS:
        return None
    point, _ = simulate_monthly(train, month_end(test_months[-1]))
    monthly = daily.groupby(daily.index.to_period("M")).sum()
    actual = [float(monthly.get(m, 0.0)) for m in test_months]
    model = [float(point.get(m, 0.0)) for m in test_months]
    naive_value = float(monthly.get(test_months[0] - 1, 0.0))
    naive = [naive_value] * len(test_months)
    m_err, n_err = mape(actual, model), mape(actual, naive)
    return Backtest(
        months=[str(m) for m in test_months],
        actual=[round(v, 2) for v in actual],
        model=[round(v, 2) for v in model],
        naive=[round(v, 2) for v in naive],
        model_mape=m_err,
        naive_mape=n_err,
        beats_naive=m_err < n_err,
    )


def build_forecast(daily: pd.Series, horizon_months: int) -> tuple[list[MonthPoint], list[MonthPoint], Backtest | None]:
    last_day = daily.index[-1]
    current = last_day.to_period("M")
    partial = last_day != month_end(current)
    last_complete = current - 1 if partial else current

    monthly = daily.groupby(daily.index.to_period("M")).sum()
    history = [MonthPoint(str(m), round(float(v), 2)) for m, v in monthly.items() if m <= last_complete]

    # `horizon_months` FULL months after the current one; a partial current month is extra.
    target = current + horizon_months if partial else last_complete + horizon_months
    point, sims = simulate_monthly(daily, month_end(target))
    low_q, high_q = sims.quantile(INTERVAL[0], axis=1), sims.quantile(INTERVAL[1], axis=1)

    forecast = []
    for month in pd.period_range(last_complete + 1, target, freq="M"):
        done = float(monthly.get(month, 0.0)) if month == current and partial else 0.0
        forecast.append(
            MonthPoint(
                month=str(month),
                value=round(done + float(point.get(month, 0.0)), 2),
                low=round(done + float(low_q.get(month, 0.0)), 2),
                high=round(done + float(high_q.get(month, 0.0)), 2),
                actual_part=round(done, 2) if done else None,
                actual_days=last_day.day if done else None,
            )
        )
    return history, forecast, backtest(daily, last_complete, horizon_months)


# ---------- database ----------

def forecast_metric(
    db: Session,
    membership: Membership,
    dataset_id: uuid.UUID,
    metric: str | None,
    date_column: str,
    horizon_months: int,
) -> ForecastResult:
    dataset = db.scalar(
        select(Dataset).where(Dataset.id == dataset_id, Dataset.organization_id == membership.organization_id)
    )
    if dataset is None:
        raise DatasetNotFound()
    dataset = view_of(membership, dataset)  # restricted columns can't be analysed by those who can't see them
    columns = {c["name"]: c for c in dataset.columns}
    if metric is not None and columns.get(metric, {}).get("type") not in NUMERIC_TYPES:
        raise InsightError(f"'{metric}' is not a numeric column")
    if columns.get(date_column, {}).get("type") not in DATE_TYPES:
        raise InsightError(f"'{date_column}' is not a date column")

    table = f'"{assert_identifier(dataset.table_name)}"'
    dcol = f'"{assert_identifier(date_column)}"'
    agg = f'SUM("{assert_identifier(metric)}")' if metric else "COUNT(*)"
    rows = execute_readonly(
        membership.organization_id,
        f"SELECT {dcol}::date, {agg} FROM {table} WHERE {dcol} IS NOT NULL GROUP BY 1 ORDER BY 1",
        5000,
        get_settings().query_timeout_ms,
    ).rows
    if len(rows) < 2:
        raise InsightError("Not enough dated rows to forecast")
    daily = to_daily(rows)
    if len(daily) < MIN_HISTORY_DAYS:
        raise InsightError(f"Forecasting needs at least {MIN_HISTORY_DAYS} days of history; this data has {len(daily)}")

    history, forecast, test = build_forecast(daily, horizon_months)
    notes = []
    history_months = len(history)
    if history_months < 24:
        notes.append(
            f"Only {history_months} complete months of history: yearly patterns (e.g. holiday seasons) "
            "can't be learned yet, so the forecast follows the trend and the weekly pattern only."
        )
    if test and not test.beats_naive:
        notes.append(
            "In the backtest this model did NOT beat a simple 'same as last month' guess: treat the forecast with caution."
        )
    label = (columns[metric].get("original_name") or metric) if metric else "Number of rows"
    return ForecastResult(
        dataset_id=dataset.id,
        dataset_name=dataset.name,
        metric=metric,
        metric_label=label,
        method="ETS (exponential smoothing) on daily totals: damped trend + weekly pattern; 80% range from 500 simulations",
        history=history,
        forecast=forecast,
        backtest=test,
        notes=notes,
    )
