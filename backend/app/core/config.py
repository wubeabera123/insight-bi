import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or .env)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "InsightBI"
    environment: str = "development"  # "production" on the deployed server
    database_url: str = "postgresql+psycopg://insight:insight@localhost:5433/insight"
    secret_key: str = "change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    max_upload_mb: int = 10

    # Google sign-in (OAuth client of type "Web application"). Empty = disabled.
    google_client_id: str = ""

    # Email (verification links). Backends: "console" (dev: print to the log),
    # "brevo" (HTTPS API, works on hosts that block SMTP), "smtp" (e.g. Gmail app password).
    email_backend: str = "console"
    email_from: str = "InsightBI <no-reply@insightbi.app>"
    brevo_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    # Where links in emails point (the frontend), e.g. https://insight-bi.vercel.app
    frontend_url: str = "http://localhost:3100"
    email_verification_hours: int = 24

    # LLM: any OpenAI-compatible API (Ollama, Groq, Gemini, OpenRouter...).
    llm_base_url: str = "http://host.docker.internal:11434/v1"  # Ollama on your machine
    llm_model: str = "qwen2.5-coder:7b"
    llm_api_key: str = "ollama"  # Ollama ignores it; hosted providers need a real key
    llm_timeout_seconds: float = 300.0  # local CPU models need minutes for long answers
    llm_max_retries: int = 3  # retries on rate limits (429) and temporary server errors
    llm_reasoning_effort: str = ""  # "low" for reasoning models such as Groq's openai/gpt-oss-*

    # Embeddings for the business glossary's meaning-based search (OpenAI-compatible
    # /embeddings, 768 dimensions). Empty model = off: glossary terms are then found by
    # their words and synonyms only. E.g. Ollama: EMBEDDING_MODEL=nomic-embed-text;
    # Gemini: EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai,
    # EMBEDDING_MODEL=text-embedding-004, EMBEDDING_API_KEY=<key>.
    embedding_base_url: str = "http://host.docker.internal:11434/v1"
    embedding_model: str = ""
    embedding_api_key: str = "ollama"

    # Text-to-SQL safety limits
    query_max_rows: int = 1000
    query_timeout_ms: int = 10_000

    # Database connections: may users connect to private/internal addresses (10.x, 192.168.x,
    # localhost...)? Unset = only in development. Never in production: that would let anyone
    # probe the server's own network (SSRF).
    allow_private_db_hosts: bool | None = None

    # Scheduled email reports. A scheduler calls POST /api/reports/run-due with the header
    # X-Cron-Secret: CRON_SECRET (e.g. the GitHub Actions workflow); unset = endpoint disabled.
    cron_secret: str = ""
    # Also check for due reports inside the API process every N seconds (0 = off). Handy
    # locally; on a free host that sleeps when idle, use the external cron instead.
    report_check_interval_seconds: int = 0

    # Public-demo protection (0 = unlimited). Each AI call costs the LLM provider's quota.
    ai_requests_per_minute: int = 0
    ai_requests_per_day: int = 0
    max_datasets_per_org: int = 0

    # Comma-separated or JSON list, e.g. "https://insightbi.vercel.app,http://localhost:3100"
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3100"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if value.startswith("["):
                return json.loads(value)
            return [v.strip().rstrip("/") for v in value.split(",") if v.strip()]
        return value

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: str) -> str:
        # Hosted Postgres (Neon, Render, Supabase) gives "postgres://" or "postgresql://";
        # SQLAlchemy needs the driver named explicitly.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @model_validator(mode="after")
    def _safe_in_production(self) -> "Settings":
        if self.environment == "production" and (self.secret_key == "change-me" or len(self.secret_key) < 32):
            raise ValueError("SECRET_KEY must be a random string of at least 32 characters in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def private_db_hosts_allowed(self) -> bool:
        if self.allow_private_db_hosts is not None:
            return self.allow_private_db_hosts
        return self.environment == "development"


@lru_cache
def get_settings() -> Settings:
    return Settings()
