"""A scripted stand-in for the chat model. Tests never call a real model."""

import json
from collections.abc import Iterator
from typing import Any, ClassVar

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, SystemMessage
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult

from app.gateway.prompting import estimate_tokens


def _text(message: BaseMessage) -> str:
    return message.content if isinstance(message.content, str) else json.dumps(message.content)


class FakeLLM(BaseChatModel):
    """Responses are scripted per task with `FakeLLM.script(task, [response, ...])`: a string, a dict (sent as JSON) or
    an exception to raise. Without a script the answer is `FAKE:<task>`, or for a structured call the first `examples`
    entry of the schema (else `{}`). Every call is appended to `FakeLLM.calls`."""

    task: str = ""
    model_id: str = ""
    max_tokens: int = 1024
    structured: bool = False
    example: dict[str, Any] | None = None

    queues: ClassVar[dict[str, list[Any]]] = {}
    calls: ClassVar[list[dict[str, Any]]] = []

    @classmethod
    def script(cls, task: str, responses: list[Any]) -> None:
        cls.queues[task] = list(responses)

    @classmethod
    def reset(cls) -> None:
        cls.queues.clear()
        cls.calls.clear()

    @property
    def _llm_type(self) -> str:
        return "crowdraise-fake"

    def _next_text(self) -> str:
        queue = self.queues.get(self.task)
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item if isinstance(item, str) else json.dumps(item)
        if self.structured:
            return json.dumps(self.example if self.example is not None else {})
        return f"FAKE:{self.task}"

    def _record(self, messages: list[BaseMessage]) -> int:
        system = "\n".join(_text(m) for m in messages if isinstance(m, SystemMessage))
        rest = [{"role": m.type, "content": _text(m)} for m in messages if not isinstance(m, SystemMessage)]
        self.calls.append(
            {
                "task": self.task,
                "model": self.model_id,
                "system": system,
                "messages": rest,
                "max_tokens": self.max_tokens,
            }
        )
        return estimate_tokens("\n".join(_text(m) for m in messages))

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        input_tokens = self._record(messages)
        text = self._next_text()
        output_tokens = estimate_tokens(text)
        usage: UsageMetadata = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text, usage_metadata=usage))])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        input_tokens = self._record(messages)
        text = self._next_text()
        size = max(1, -(-len(text) // 3))
        parts = [text[i : i + size] for i in range(0, len(text), size)] or [""]
        output_tokens = estimate_tokens(text)
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            usage: UsageMetadata | None = (
                {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens,
                }
                if last
                else None
            )
            yield ChatGenerationChunk(message=AIMessageChunk(content=part, usage_metadata=usage))
