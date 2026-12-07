import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import ask, auth, connections, dashboard, datasets, health, insights
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title=settings.app_name, version="0.1.0")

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
)

app.include_router(health.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(datasets.router, prefix="/api")
app.include_router(ask.router, prefix="/api")
app.include_router(insights.router, prefix="/api")
app.include_router(dashboard.router, prefix="/api")
app.include_router(connections.router, prefix="/api")
