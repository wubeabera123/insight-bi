import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    alerts, ask, audit, auth, connections, dashboard, datasets, exports, glossary, health, insights, reports, team,
)
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.alerts import run_due_alerts
from app.services.reports import run_due_reports

settings = get_settings()


def _report_loop(stop: threading.Event, interval: int) -> None:
    """Sends due reports and checks due alerts every `interval` seconds while the API runs."""
    while not stop.wait(interval):
        for job in (run_due_reports, run_due_alerts):
            try:
                with SessionLocal() as db:
                    job(db)
            except Exception:  # keep the loop alive; the next tick tries again
                logging.getLogger("insightbi.scheduler").exception("%s failed", job.__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    stop = threading.Event()
    if settings.report_check_interval_seconds > 0:
        threading.Thread(
            target=_report_loop, args=(stop, settings.report_check_interval_seconds), daemon=True
        ).start()
    yield
    stop.set()


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

if settings.is_production and settings.email_backend == "console":
    logging.getLogger("insightbi").warning(
        "EMAIL_BACKEND=console in production: verification emails are only printed to this log, "
        "so new email/password users can't confirm their address. Set EMAIL_BACKEND=brevo or smtp."
    )

# Allow the Next.js frontend to call this API from the browser. In development any
# localhost port is allowed (Next.js moves to 3001, 3002... when 3000 is busy);
# in production only the exact CORS_ORIGINS are.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+" if settings.environment == "development" else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],  # lets the app name downloaded files (audit log CSV)
)

app.include_router(health.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(datasets.router, prefix="/api")
app.include_router(ask.router, prefix="/api")
app.include_router(insights.router, prefix="/api")
app.include_router(dashboard.router, prefix="/api")
app.include_router(connections.router, prefix="/api")
app.include_router(reports.router, prefix="/api")
app.include_router(alerts.router, prefix="/api")
app.include_router(team.router, prefix="/api")
app.include_router(glossary.router, prefix="/api")
app.include_router(audit.router, prefix="/api")
app.include_router(exports.router, prefix="/api")
