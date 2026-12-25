"""LangChain chat providers; fake/real transport mode is separate from the real provider choice."""

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr

from app.config import Settings
from app.errors import ApiError
from app.providers.fake_llm import FakeLLM

TIMEOUT_S = 120


def is_fake(settings: Settings) -> bool:
    return (settings.provider_llm or settings.provider_mode) == "fake"


def get_chat_model(
    model_id: str,
    max_tokens: int,
    timeout: int = TIMEOUT_S,
    *,
    settings: Settings,
    task: str = "",
    structured: bool = False,
    example: dict[str, Any] | None = None,
) -> BaseChatModel:
    if is_fake(settings):
        return FakeLLM(task=task, model_id=model_id, max_tokens=max_tokens, structured=structured, example=example)
    if settings.ai_llm_provider == "groq":
        if not settings.groq_api_key:
            raise ApiError("ai_unavailable", "The AI model is not configured.", 503)
        from langchain_groq import ChatGroq

        # Preserve optional/open-ended fields in our schemas; validate the full schema in Gateway.structured.
        kwargs: dict[str, Any] = {"max_completion_tokens": max_tokens, "include_reasoning": False}
        if structured:
            kwargs["response_format"] = {"type": "json_object"}
        return ChatGroq(
            model=model_id,
            api_key=SecretStr(settings.groq_api_key),
            timeout=timeout,
            max_retries=0,
            temperature=0,
            reasoning_effort=settings.groq_reasoning_effort,
            model_kwargs=kwargs,
        )
    if settings.ai_llm_provider == "openai":
        if not settings.openai_api_key:
            raise ApiError("ai_unavailable", "The AI model is not configured.", 503)
        from langchain_openai import ChatOpenAI

        # Reasoning models reject a non-default temperature; max_completion_tokens includes reasoning tokens.
        # stream_usage makes streamed chunks report token usage for budget metering.
        openai_kwargs: dict[str, Any] = {}
        if structured:
            openai_kwargs["response_format"] = {"type": "json_object"}
        return ChatOpenAI(
            model=model_id,
            api_key=SecretStr(settings.openai_api_key),
            timeout=timeout,
            max_retries=0,
            max_completion_tokens=max_tokens,
            reasoning_effort=settings.openai_reasoning_effort,
            stream_usage=True,
            model_kwargs=openai_kwargs,
        )
    if not settings.anthropic_api_key:
        raise ApiError("ai_unavailable", "The AI model is not configured.", 503)
    from langchain_anthropic import ChatAnthropic

    options: dict[str, Any] = {
        "model": model_id,
        "max_tokens": max_tokens,
        "timeout": timeout,
        "api_key": settings.anthropic_api_key,
    }
    return ChatAnthropic(**options)
