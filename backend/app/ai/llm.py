"""One small client for every OpenAI-compatible chat API (Ollama, Groq, Gemini...)."""

from dataclasses import dataclass

import httpx

from app.core.config import get_settings


class LLMError(RuntimeError):
    """The model could not be reached or returned an unusable response."""


@dataclass
class LLMResponse:
    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMClient:
    def __init__(self, base_url: str, model: str, api_key: str, timeout: float):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_settings(cls) -> "LLMClient":
        s = get_settings()
        return cls(s.llm_base_url, s.llm_model, s.llm_api_key, s.llm_timeout_seconds)

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 800,
    ) -> LLMResponse:
        """Send chat messages, return the model's reply.

        temperature=0 -> the most likely answer every time (repeatable, testable).
        """
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
            usage = data.get("usage") or {}
            return LLMResponse(
                text=data["choices"][0]["message"]["content"] or "",
                model=data.get("model", self.model),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
            )
        except httpx.TimeoutException as exc:
            raise LLMError("The AI model took too long to respond") from exc
        except httpx.HTTPStatusError as exc:
            raise LLMError(
                f"The AI model returned HTTP {exc.response.status_code}: {exc.response.text[:200]}"
            ) from exc
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            raise LLMError(f"Could not reach the AI model: {exc}") from exc
