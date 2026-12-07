"""Text embeddings through any OpenAI-compatible /embeddings API (Ollama, Gemini...).

Optional: with EMBEDDING_MODEL unset, `EmbeddingClient.from_settings()` returns None and
callers fall back to word matching. Every failure raises EmbeddingError so callers can
fall back too: a glossary must never make Ask fail.
"""

import httpx

from app.core.config import get_settings

DIMENSIONS = 768  # the glossary's vector column size (nomic-embed-text, text-embedding-004)


class EmbeddingError(RuntimeError):
    pass


class EmbeddingClient:
    def __init__(self, base_url: str, model: str, api_key: str, timeout: float = 20.0,
                 transport: httpx.BaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self._http = httpx.Client(transport=transport, timeout=timeout)

    @classmethod
    def from_settings(cls) -> "EmbeddingClient | None":
        settings = get_settings()
        if not settings.embedding_model.strip():
            return None
        return cls(settings.embedding_base_url, settings.embedding_model.strip(), settings.embedding_api_key)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = self._http.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": texts, "dimensions": DIMENSIONS},
            )
            response.raise_for_status()
            data = sorted(response.json()["data"], key=lambda d: d["index"])
            vectors = [d["embedding"] for d in data]
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise EmbeddingError(f"Embedding request failed: {exc}") from exc
        if len(vectors) != len(texts) or any(len(v) != DIMENSIONS for v in vectors):
            raise EmbeddingError(f"Expected {len(texts)} vectors of {DIMENSIONS} numbers from {self.model}")
        return vectors
