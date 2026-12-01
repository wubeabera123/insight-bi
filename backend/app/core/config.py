from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or .env)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "InsightBI"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://insight:insight@localhost:5433/insight"
    secret_key: str = "change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    max_upload_mb: int = 10

    # Google sign-in (OAuth client of type "Web application"). Empty = disabled.
    google_client_id: str = ""

    # LLM: any OpenAI-compatible API (Ollama, Groq, Gemini, OpenRouter...).
    llm_base_url: str = "http://host.docker.internal:11434/v1"  # Ollama on your machine
    llm_model: str = "qwen2.5-coder:7b"
    llm_api_key: str = "ollama"  # Ollama ignores it; hosted providers need a real key
    llm_timeout_seconds: float = 300.0  # local CPU models need minutes for long answers
    llm_max_retries: int = 3  # retries on rate limits (429) and temporary server errors
    llm_reasoning_effort: str = ""  # "low" for reasoning models such as Groq's openai/gpt-oss-*

    # Text-to-SQL safety limits
    query_max_rows: int = 1000
    query_timeout_ms: int = 10_000
    cors_origins: list[str] = ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
