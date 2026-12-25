"""Runs a chat model behind a circuit breaker and maps every failure to `503 ai_unavailable`."""

import math
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pybreaker
import structlog
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage

from app.errors import ApiError

logger = structlog.get_logger(__name__)
FAIL_MAX = 5
RESET_TIMEOUT_S = 30
UNAVAILABLE_MESSAGE = "The AI assistant is temporarily unavailable. Please try again shortly."


def _unavailable(retry_after: int | None = None) -> ApiError:
    details = {"retry_after": retry_after} if retry_after is not None else None
    return ApiError("ai_unavailable", UNAVAILABLE_MESSAGE, 503, details)


def _raise(exc: BaseException) -> None:
    raise exc


class ModelRunner:
    def __init__(self) -> None:
        self.breaker = pybreaker.CircuitBreaker(fail_max=FAIL_MAX, reset_timeout=RESET_TIMEOUT_S, name="llm")

    def _retry_after(self) -> int:
        opened_at = self.breaker._state_storage.opened_at
        if opened_at is None:
            return RESET_TIMEOUT_S
        remaining = (opened_at + timedelta(seconds=RESET_TIMEOUT_S) - datetime.now(UTC)).total_seconds()
        return max(1, min(RESET_TIMEOUT_S, math.ceil(remaining)))

    def invoke(self, model: BaseChatModel, messages: list[BaseMessage]) -> AIMessage:
        try:
            result = self.breaker.call(model.invoke, messages)
        except pybreaker.CircuitBreakerError as exc:
            if exc.__context__ is not None:  # this very call tripped the breaker
                logger.warning("llm.failed", error=type(exc.__context__).__name__)
                raise _unavailable() from None
            raise _unavailable(self._retry_after()) from None
        except ApiError:
            raise
        except Exception as exc:
            logger.warning("llm.failed", error=type(exc).__name__)
            raise _unavailable() from None
        if not isinstance(result, AIMessage):
            raise _unavailable()
        return result

    def stream(self, model: BaseChatModel, messages: list[BaseMessage]) -> Iterator[AIMessageChunk]:
        if self.breaker.current_state == "open":
            raise _unavailable(self._retry_after())
        try:
            for chunk in model.stream(messages):
                if isinstance(chunk, AIMessageChunk):
                    yield chunk
        except Exception as exc:
            logger.warning("llm.failed", error=type(exc).__name__)
            try:
                self.breaker.call(_raise, exc)
            except Exception:  # noqa: S110 - the breaker re-raises what it was given; only its bookkeeping matters
                pass
            raise _unavailable() from None
        self.breaker.call(_noop)


def _noop() -> None:
    return None


def text_of(message: BaseMessage) -> str:
    content: Any = message.content
    if isinstance(content, str):
        return content
    return "".join(block.get("text", "") if isinstance(block, dict) else str(block) for block in content)
