import uuid
from datetime import date
from typing import Any

from pydantic import BaseModel, Field, model_validator


class PeriodIn(BaseModel):
    start: date = Field(description="First day (inclusive)")
    end: date = Field(description="Day after the last day (exclusive)")

    @model_validator(mode="after")
    def check_range(self) -> "PeriodIn":
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if (self.end - self.start).days > 366:
            raise ValueError("a period can be at most one year")
        return self


class ChangeRequest(BaseModel):
    dataset_id: uuid.UUID
    metric: str | None = Field(default=None, description="Numeric column to sum; omit to count rows")
    date_column: str
    period_a: PeriodIn = Field(description="The earlier / comparison period")
    period_b: PeriodIn = Field(description="The period to explain")


class SegmentOut(BaseModel):
    value: str
    a: float
    b: float
    change: float
    change_pct: float | None
    share_of_change: float | None


class DimensionOut(BaseModel):
    column: str
    label: str
    segments: list[SegmentOut]


class DriverOut(BaseModel):
    dimension: str
    dimension_label: str
    segment: SegmentOut


class ChangeAnalysisOut(BaseModel):
    dataset_id: uuid.UUID
    dataset_name: str
    metric: str | None
    metric_label: str
    date_column: str
    period_a: dict[str, Any]
    period_b: dict[str, Any]
    total_a: float
    total_b: float
    change: float
    change_pct: float | None
    dimensions: list[DimensionOut]
    top_drivers: list[DriverOut]


class ChangeSummaryOut(BaseModel):
    summary: str | None


class ForecastRequest(BaseModel):
    dataset_id: uuid.UUID
    metric: str | None = Field(default=None, description="Numeric column to sum; omit to count rows")
    date_column: str
    horizon_months: int = Field(default=3, ge=1, le=6)


class MonthPointOut(BaseModel):
    month: str
    value: float
    low: float | None = None
    high: float | None = None
    actual_part: float | None = None
    actual_days: int | None = None


class BacktestOut(BaseModel):
    months: list[str]
    actual: list[float]
    model: list[float]
    naive: list[float]
    model_mape: float
    naive_mape: float
    beats_naive: bool


class ForecastOut(BaseModel):
    dataset_id: uuid.UUID
    dataset_name: str
    metric: str | None
    metric_label: str
    method: str
    history: list[MonthPointOut]
    forecast: list[MonthPointOut]
    backtest: BacktestOut | None
    notes: list[str]
