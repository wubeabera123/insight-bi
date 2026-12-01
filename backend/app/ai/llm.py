"""One small client for every OpenAI-compatible chat API (Ollama, Groq, Gemini...)."""

import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

RETRY_STATUSES = {429, 500, 502, 503, 504}  # rate limited or temporarily unavailable
MAX_BACKOFF_SECONDS = 30.0


class LLMError(RuntimeError):
    """The model could not be reached or returned an unusable response."""


@dataclass
class LLMResponse:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


def _retry_delay(response: httpx.Response | None, attempt: int) -> float:
    """Honor the provider's Retry-After header, else back off exponentially (1s, 2s, 4s...)."""
    if response is not None:
        header = response.headers.get("retry-after")
        if header:
            try:
                return min(float(header), MAX_BACKOFF_SECONDS)
            except ValueError:
                pass
    return min(2.0 ** attempt, MAX_BACKOFF_SECONDS)


class LLMClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        timeout: float,
        max_retries: int = 3,
        reasoning_effort: str = "",
        transport: httpx.BaseTransport | None = None,  # tests inject a fake transport
        sleep=time.sleep,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.reasoning_effort = reasoning_effort
        self._http = httpx.Client(transport=transport, timeout=timeout)
        self._sleep = sleep

    @classmethod
    def from_settings(cls) -> "LLMClient":
        s = get_settings()
        return cls(
            s.llm_base_url,
            s.llm_model,
            s.llm_api_key,
            s.llm_timeout_seconds,
            max_retries=s.llm_max_retries,
            reasoning_effort=s.llm_reasoning_effort,
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 800,
    ) -> LLMResponse:
        """Send chat messages, return the model's reply.

        temperature=0 -> the most likely answer every time (repeatable, testable).
        Rate limits (429) and temporary errors are retried with backoff.
        """
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if self.reasoning_effort:  # reasoning models (e.g. gpt-oss): keep the "thinking" short
            body["reasoning_effort"] = self.reasoning_effort

        for attempt in range(self.max_retries + 1):
            response = None
            try:
                response = self._http.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                )
                if response.status_code in RETRY_STATUSES and attempt < self.max_retries:
                    self._sleep(_retry_delay(response, attempt))
                    continue
                response.raise_for_status()
                return self._parse(response.json())
            except httpx.TimeoutException as exc:
                raise LLMError("The AI model took too long to respond") from exc
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status == 429:
                    raise LLMError("The AI provider's rate limit was reached; try again in a minute") from exc
                if status in (401, 403):
                    raise LLMError("The AI provider rejected the API key (check LLM_API_KEY)") from exc
                raise LLMError(f"The AI model returned HTTP {status}: {exc.response.text[:200]}") from exc
            except httpx.TransportError as exc:
                if attempt < self.max_retries:
                    self._sleep(_retry_delay(None, attempt))
                    continue
                raise LLMError(f"Could not reach the AI model: {exc}") from exc
        raise LLMError("The AI model kept failing after retries")  # pragma: no cover

    def _parse(self, data: dict) -> LLMResponse:
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("The AI model returned an unexpected response") from exc
        if not text.strip():
            reason = choice.get("finish_reason")
            hint = " (it ran out of tokens while reasoning)" if reason == "length" else ""
            raise LLMError(f"The AI model returned no text{hint}")
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            model=data.get("model", self.model),
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )
