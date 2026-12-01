import json

import httpx
import pytest

from app.ai.llm import LLMClient, LLMError


def ok_reply(text="SELECT 1", finish_reason="stop"):
    return httpx.Response(200, json={
        "model": "test-model",
        "choices": [{"message": {"content": text}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    })


def client_with(responses, **kwargs):
    """A client whose HTTP calls return `responses` in order; records requests and sleeps."""
    calls, sleeps = [], []

    def handler(request: httpx.Request):
        calls.append(json.loads(request.content))
        result = responses[len(calls) - 1]
        if isinstance(result, Exception):
            raise result
        return result

    client = LLMClient("https://llm.test/v1", "m", "key", 10, transport=httpx.MockTransport(handler),
                       sleep=sleeps.append, **kwargs)
    return client, calls, sleeps


MESSAGES = [{"role": "user", "content": "hi"}]


def test_returns_text_and_usage():
    client, _, _ = client_with([ok_reply()])
    reply = client.chat(MESSAGES)
    assert reply.text == "SELECT 1" and reply.prompt_tokens == 10


def test_rate_limit_is_retried_using_retry_after():
    client, calls, sleeps = client_with([httpx.Response(429, headers={"retry-after": "2"}), ok_reply()])
    assert client.chat(MESSAGES).text == "SELECT 1"
    assert len(calls) == 2 and sleeps == [2.0]


def test_server_errors_back_off_exponentially():
    client, _, sleeps = client_with([httpx.Response(503), httpx.Response(502), ok_reply()])
    client.chat(MESSAGES)
    assert sleeps == [1.0, 2.0]


def test_gives_up_after_max_retries_with_clear_message():
    client, calls, _ = client_with([httpx.Response(429)] * 3, max_retries=2)
    with pytest.raises(LLMError, match="rate limit"):
        client.chat(MESSAGES)
    assert len(calls) == 3


def test_bad_api_key_is_not_retried():
    client, calls, _ = client_with([httpx.Response(401)])
    with pytest.raises(LLMError, match="API key"):
        client.chat(MESSAGES)
    assert len(calls) == 1


def test_reasoning_effort_is_sent_only_when_configured():
    client, calls, _ = client_with([ok_reply(), ok_reply()])
    client.chat(MESSAGES)
    assert "reasoning_effort" not in calls[0]
    client.reasoning_effort = "low"
    client.chat(MESSAGES)
    assert calls[1]["reasoning_effort"] == "low"


def test_empty_answer_from_reasoning_model_is_explained():
    client, _, _ = client_with([ok_reply(text="", finish_reason="length")])
    with pytest.raises(LLMError, match="ran out of tokens"):
        client.chat(MESSAGES)
