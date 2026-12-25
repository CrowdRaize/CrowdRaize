"""Exercise the real LangChain/Groq adapter and gateway with only HTTP replaced."""

import json
from typing import Any

import httpx
import pytest
from langchain_anthropic import ChatAnthropic
from pydantic import ValidationError

from app.auth import RequestContext
from app.config import Settings
from app.errors import ApiError
from app.gateway.schemas import LLMRequest, StructuredRequest
from app.gateway.service import Gateway
from app.providers.fake_llm import FakeLLM
from app.providers.llm import get_chat_model
from tests.groq_workflows import check_facts, workflows

CTX = RequestContext(None, "req-groq-test", None, 8000)


def settings(**over: Any) -> Settings:
    return Settings(provider_llm="real", ai_llm_provider="groq", groq_api_key="test-only-key", **over)


def request(**over: Any) -> LLMRequest:
    return LLMRequest(
        task="platform_echo", prompt_id="platform_echo", prompt_version="v1", input={"topic": "demo"}, **over
    )


def completion(text: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": "openai/gpt-oss-120b",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text, "reasoning": "private"},
                "finish_reason": "stop",
                "logprobs": None,
            }
        ],
        "usage": {
            "prompt_tokens": 31,
            "completion_tokens": 19,
            "total_tokens": 50,
            "completion_tokens_details": {"reasoning_tokens": 7},
        },
    }


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict[str, Any]], list[Any]]:
    sent: list[dict[str, Any]] = []
    responses: list[Any] = []

    def send(client: httpx.Client, req: httpx.Request, **kwargs: Any) -> httpx.Response:
        assert str(req.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer test-only-key"
        sent.append(json.loads(req.content))
        response = responses.pop(0)
        if isinstance(response, tuple):
            status, body = response
            return httpx.Response(status, json=body, request=req)
        if isinstance(response, str):
            return httpx.Response(200, text=response, headers={"content-type": "text/event-stream"}, request=req)
        return httpx.Response(200, json=response, request=req)

    monkeypatch.setattr(httpx.Client, "send", send)
    return sent, responses


def test_groq_completion_uses_provider_defaults_and_actual_usage(wire: Any) -> None:
    sent, responses = wire
    responses.append(completion("Hello"))
    result = Gateway(settings()).complete(request(), CTX)
    assert result["model"] == "openai/gpt-oss-120b"
    assert result["output"] == "Hello" and "private" not in json.dumps(result)
    assert result["usage"] == {"input_tokens": 31, "output_tokens": 19}
    assert sent[0]["model"] == "openai/gpt-oss-120b"
    assert sent[0]["include_reasoning"] is False
    assert sent[0]["max_completion_tokens"] == 1024
    assert "response_format" not in sent[0]


def test_groq_structured_retries_invalid_schema_and_accounts_for_both_calls(wire: Any) -> None:
    sent, responses = wire
    responses.extend([completion('{"wrong": true}'), completion('{"echo": "ok"}')])
    req = StructuredRequest(**request().model_dump(), schema_id="ai/platform_echo.v1")
    result = Gateway(settings()).structured(req, CTX)
    assert result["output"] == {"echo": "ok"}
    assert result["usage"] == {"input_tokens": 62, "output_tokens": 38}
    assert len(sent) == 2
    assert all(p["response_format"] == {"type": "json_object"} and not p["stream"] for p in sent)
    assert "Return only valid JSON" in sent[1]["messages"][-1]["content"]


def test_groq_invalid_output_preserves_spent_tokens(wire: Any) -> None:
    _, responses = wire
    responses.extend([completion("{}"), completion("{}")])
    req = StructuredRequest(**request().model_dump(), schema_id="ai/platform_echo.v1")
    with pytest.raises(ApiError) as caught:
        Gateway(settings()).structured(req, CTX)
    assert caught.value.code == "ai_invalid_output"
    assert caught.value.details["usage"] == {"input_tokens": 62, "output_tokens": 38}


def test_groq_stream_keeps_reasoning_private_and_counts_usage(wire: Any) -> None:
    sent, responses = wire
    chunks: list[dict[str, Any]] = [
        {"choices": [{"index": 0, "delta": {"role": "assistant", "reasoning": "private"}}]},
        {"choices": [{"index": 0, "delta": {"content": "Hello"}}]},
        {
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "x_groq": {"usage": {"prompt_tokens": 31, "completion_tokens": 19, "total_tokens": 50}},
        },
    ]
    envelope = {"id": "chatcmpl-test", "object": "chat.completion.chunk", "created": 1, "model": "openai/gpt-oss-120b"}
    responses.append("".join(f"data: {json.dumps({**envelope, **c})}\n\n" for c in chunks) + "data: [DONE]\n\n")
    frames = list(Gateway(settings()).stream(request(), CTX))
    assert len(frames) == 2 and '"text": "Hello"' in frames[0]
    assert "event: done" in frames[1] and '"output_tokens": 19' in frames[1]
    assert '"input_tokens": 31' in frames[1] and "private" not in "".join(frames)
    assert sent[0]["stream"] is True and "response_format" not in sent[0]


@pytest.mark.parametrize("streaming", [False, True])
def test_groq_rate_limit_is_mapped_without_leaking_credentials(wire: Any, streaming: bool) -> None:
    sent, responses = wire
    responses.append((429, {"error": {"message": "test-only-key", "type": "rate_limit_error"}}))
    gateway = Gateway(settings())
    if streaming:
        output = "".join(gateway.stream(request(), CTX))
        assert "event: error" in output and "ai_unavailable" in output and "test-only-key" not in output
    else:
        with pytest.raises(ApiError) as caught:
            gateway.complete(request(), CTX)
        assert caught.value.code == "ai_unavailable" and "test-only-key" not in caught.value.message
    assert len(sent) == 1  # SDK retries must not multiply the gateway's retry/budget policy


def test_groq_missing_key_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ApiError) as caught:
        Gateway(Settings(provider_llm="real", ai_llm_provider="groq")).complete(request(), CTX)
    assert caught.value.code == "ai_unavailable"


def test_provider_selection_preserves_anthropic_and_fake() -> None:
    anthropic = get_chat_model(
        "claude-sonnet-5-5", 100, settings=Settings(provider_llm="real", anthropic_api_key="test-only-key")
    )
    assert isinstance(anthropic, ChatAnthropic)
    fake = get_chat_model("openai/gpt-oss-120b", 100, settings=Settings(provider_llm="fake", ai_llm_provider="groq"))
    assert isinstance(fake, FakeLLM)


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({"ai_llm_provider": "typo"})


def test_groq_model_overrides_and_degradation_model_are_allowed(wire: Any) -> None:
    sent, responses = wire
    responses.append(completion("Hello"))
    result = Gateway(settings()).complete(request(model_override="openai/gpt-oss-20b"), CTX)
    assert result["model"] == "openai/gpt-oss-20b" and sent[0]["model"] == "openai/gpt-oss-20b"


@pytest.mark.parametrize("case", workflows(), ids=lambda case: case.name)
def test_groq_main_workflow_transport_and_schema_contracts(wire: Any, case: Any) -> None:
    sent, responses = wire
    responses.append(completion(json.dumps(case.sample)))
    result = Gateway(settings()).structured(case.request, RequestContext(None, "req-workflow-test", None, 120000))
    assert result["output"] == case.sample
    assert result["model"] == "openai/gpt-oss-120b" and result["ai_generated"] is True
    assert sent[0]["response_format"] == {"type": "json_object"}
    assert "<data source=" in sent[0]["messages"][1]["content"]
    if not case.name.startswith("artifact_"):
        check_facts(case.name, result["output"])
