"""Exercise the real LangChain/OpenAI adapter and gateway with only HTTP replaced."""

import json
from typing import Any

import httpx2 as httpx  # the OpenAI SDK's transport
import pytest

from app.auth import RequestContext
from app.config import Settings
from app.errors import ApiError
from app.gateway.schemas import LLMRequest
from app.gateway.service import Gateway
from app.providers.llm import get_chat_model

CTX = RequestContext(None, "req-openai-test", None, 8000)


def settings(**over: Any) -> Settings:
    return Settings(provider_llm="real", ai_llm_provider="openai", openai_api_key="test-only-key", **over)


def completion(text: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-6.1-terra",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop", "logprobs": None}
        ],
        "usage": {"prompt_tokens": 31, "completion_tokens": 19, "total_tokens": 50},
    }


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict[str, Any]], list[Any]]:
    sent: list[dict[str, Any]] = []
    responses: list[Any] = []

    def send(client: httpx.Client, req: httpx.Request, **kwargs: Any) -> httpx.Response:
        assert str(req.url) == "https://api.openai.com/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer test-only-key"
        sent.append(json.loads(req.content))
        return httpx.Response(200, json=responses.pop(0), request=req)

    monkeypatch.setattr(httpx.Client, "send", send)
    return sent, responses


def test_openai_defaults() -> None:
    s = settings()
    assert (s.ai_model_tier_long, s.ai_model_tier_chat, s.ai_model_tier_classify, s.ai_model_degraded_chat) == (
        "gpt-6.3-astra",
        "gpt-6.1-terra",
        "gpt-6-luna",
        "gpt-6-luna",
    )


def test_openai_completion_uses_actual_usage_and_no_temperature(wire: Any) -> None:
    sent, responses = wire
    responses.append(completion("Hello"))
    request = LLMRequest(task="platform_echo", prompt_id="platform_echo", prompt_version="v1", input={"topic": "demo"})
    result = Gateway(settings()).complete(request, CTX)
    assert result["output"] == "Hello"
    assert result["usage"] == {"input_tokens": 31, "output_tokens": 19}
    body = sent[0]
    assert body["reasoning_effort"] == "low"
    assert "temperature" not in body
    assert "response_format" not in body


def test_openai_structured_uses_json_object_mode() -> None:
    model = get_chat_model("gpt-6-luna", 100, settings=settings(), structured=True)
    assert model.model_kwargs["response_format"] == {"type": "json_object"}  # type: ignore[attr-defined]
    assert model.stream_usage is True  # type: ignore[attr-defined]


def test_openai_missing_key_fails_closed() -> None:
    with pytest.raises(ApiError) as err:
        get_chat_model("gpt-6-luna", 100, settings=Settings(provider_llm="real", ai_llm_provider="openai"))
    assert err.value.status == 503
