from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status

from app.ai.executor import QueryExecutionError
from app.ai.llm import LLMError
from app.api.deps import AIMembership, CurrentMembership, DbSession
from app.schemas.insights import (
    ChangeAnalysisOut,
    ChangeRequest,
    ChangeSummaryOut,
    ForecastOut,
    ForecastRequest,
)
from app.services.forecast import forecast_metric
from app.services.insights import (
    ChangeAnalysis,
    DatasetNotFound,
    InsightError,
    Period,
    analyze_change,
    summarize_change,
)

router = APIRouter(prefix="/insights", tags=["insights"])


def _analyze(data: ChangeRequest, db: DbSession, membership: CurrentMembership) -> ChangeAnalysis:
    try:
        return analyze_change(
            db,
            membership,
            data.dataset_id,
            data.metric,
            data.date_column,
            Period(data.period_a.start, data.period_a.end),
            Period(data.period_b.start, data.period_b.end),
        )
    except DatasetNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found")
    except InsightError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except QueryExecutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Could not compute the analysis: {exc}")


@router.post("/change", response_model=ChangeAnalysisOut)
def explain_change(data: ChangeRequest, db: DbSession, membership: CurrentMembership) -> dict:
    """Where did a metric change between two periods? Exact numbers, no AI (fast)."""
    return asdict(_analyze(data, db, membership))


@router.post("/change/summary", response_model=ChangeSummaryOut)
def explain_change_summary(data: ChangeRequest, db: DbSession, membership: AIMembership) -> ChangeSummaryOut:
    """Plain-language summary of the same analysis, written by the AI from verified numbers (slow on CPU)."""
    analysis = _analyze(data, db, membership)
    try:
        return ChangeSummaryOut(summary=summarize_change(analysis))
    except LLMError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))


@router.post("/forecast", response_model=ForecastOut)
def forecast(data: ForecastRequest, db: DbSession, membership: CurrentMembership) -> dict:
    """Monthly forecast with an 80% range, plus a backtest against a naive guess. Statistics, no LLM."""
    try:
        result = forecast_metric(db, membership, data.dataset_id, data.metric, data.date_column, data.horizon_months)
    except DatasetNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dataset not found")
    except InsightError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except QueryExecutionError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Could not load the data: {exc}")
    return asdict(result)
