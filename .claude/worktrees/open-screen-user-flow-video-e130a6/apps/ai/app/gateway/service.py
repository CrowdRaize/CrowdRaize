"""The gateway: task -> model, prompt rendering, system prompt, `<data>` fencing, validation and usage."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import jsonschema
import structlog
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from app.auth import RequestContext
from app.config import Settings
from app.errors import ApiError
from app.gateway import prompting
from app.gateway.registry import Registry, Task
from app.gateway.runner import ModelRunner, text_of
from app.gateway.schemas import LLMRequest, StructuredRequest
from app.providers.llm import TIMEOUT_S, get_chat_model

logger = structlog.get_logger(__name__)
MAX_ERROR_CHARS = 2000
RETRY_INSTRUCTION = "Return only valid JSON matching the schema."
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


@dataclass
class Prepared:
    task: Task
    model: str
    prompt_id: str
    prompt_version: str
    system: str
    user: str
    max_tokens: int
    input_tokens: int
    schema: dict[str, Any] | None = None
    messages: list[BaseMessage] = field(default_factory=list)


def _usage_of(message: BaseMessage, fallback_in: int, text: str) -> tuple[int, int]:
    usage = getattr(message, "usage_metadata", None)
    if usage:
        return int(usage.get("input_tokens", fallback_in)), int(
            usage.get("output_tokens", prompting.estimate_tokens(text))
        )
    return fallback_in, prompting.estimate_tokens(text)


class Gateway:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.registry = Registry(settings)
        self.runner = ModelRunner()

    # --- preparation ---

    def prepare(self, request: LLMRequest, ctx: RequestContext, *, streaming: bool = False) -> Prepared:
        task = self.registry.task(request.task)
        if streaming and not task.streaming:
            raise ApiError("streaming_not_supported", "This task does not support streaming.", 400, {"task": task.name})
        model = self.registry.model_for(task, request.model_override)
        schema = self.registry.schema(request.schema_id) if isinstance(request, StructuredRequest) else None
        rendered = prompting.render_prompt(self.registry, request.prompt_id, request.prompt_version, request.input)
        system = prompting.system_prompt(task, rendered, schema)
        user = prompting.user_message([(b.source, b.content) for b in request.data_blocks])
        input_tokens = prompting.estimate_tokens(system) + prompting.estimate_tokens(user)
        budget = ctx.token_budget
        if input_tokens > budget:
            raise ApiError(
                "token_budget_exceeded",
                "The request is larger than the token budget.",
                400,
                {"estimated_input_tokens": input_tokens, "token_budget": budget},
            )
        wanted = min(task.max_output_tokens, request.max_output_tokens or task.max_output_tokens)
        return Prepared(
            task=task,
            model=model,
            prompt_id=request.prompt_id,
            prompt_version=request.prompt_version,
            system=system,
            user=user,
            max_tokens=max(1, min(wanted, budget - input_tokens)),
            input_tokens=input_tokens,
            schema=schema,
            messages=[SystemMessage(content=system), HumanMessage(content=user)],
        )

    def _model(self, prepared: Prepared) -> Any:
        example = None
        if prepared.schema and isinstance(prepared.schema.get("examples"), list) and prepared.schema["examples"]:
            example = prepared.schema["examples"][0]
        return get_chat_model(
            prepared.model,
            prepared.max_tokens,
            TIMEOUT_S,
            settings=self.settings,
            task=prepared.task.name,
            structured=prepared.schema is not None,
            example=example,
        )

    def _response(self, prepared: Prepared, output: Any, tokens_in: int, tokens_out: int) -> dict[str, Any]:
        return {
            "output": output,
            "model": prepared.model,
            "prompt_id": prepared.prompt_id,
            "prompt_version": prepared.prompt_version,
            "usage": {"input_tokens": tokens_in, "output_tokens": tokens_out},
            "ai_generated": True,
            "advisory_scope": prepared.task.advisory_scope,
        }

    # --- endpoints ---

    def complete(self, request: LLMRequest, ctx: RequestContext) -> dict[str, Any]:
        prepared = self.prepare(request, ctx)
        message = self.runner.invoke(self._model(prepared), prepared.messages)
        text = text_of(message)
        tokens_in, tokens_out = _usage_of(message, prepared.input_tokens, text)
        return self._response(prepared, text, tokens_in, tokens_out)

    def structured(self, request: StructuredRequest, ctx: RequestContext) -> dict[str, Any]:
        prepared = self.prepare(request, ctx)
        assert prepared.schema is not None  # noqa: S101 - set by prepare for a StructuredRequest
        validator = jsonschema.Draft202012Validator(prepared.schema)
        model = self._model(prepared)
        total_in = total_out = 0
        messages = list(prepared.messages)
        errors: list[str] = []
        for attempt in range(2):
            message = self.runner.invoke(model, messages)
            text = text_of(message)
            tokens_in, tokens_out = _usage_of(message, prepared.input_tokens, text)
            total_in += tokens_in
            total_out += tokens_out
            parsed, errors = self._validate(validator, text)
            if not errors:
                return self._response(prepared, parsed, total_in, total_out)
            if attempt == 0:
                feedback = "\n".join(errors)[:MAX_ERROR_CHARS]
                messages = [
                    *messages,
                    AIMessage(content=text),
                    HumanMessage(content=f"{feedback}\n{RETRY_INSTRUCTION}"),
                ]
        logger.warning("llm.invalid_output", task=prepared.task.name, errors=errors[:5])
        # `usage` covers both attempts so Core can still charge the user's quota for tokens that were spent.
        usage = {"input_tokens": total_in, "output_tokens": total_out}
        details = {"errors": errors[:5], "usage": usage}
        raise ApiError("ai_invalid_output", "The AI returned an invalid answer.", 502, details)

    @staticmethod
    def _validate(validator: jsonschema.Draft202012Validator, text: str) -> tuple[Any, list[str]]:
        candidate = text.strip()
        fenced = _FENCE.match(candidate)
        if fenced:
            candidate = fenced.group(1)
        try:
            parsed = json.loads(candidate)
        except ValueError as exc:
            return None, [f"Output is not valid JSON: {exc}"]
        found = sorted(validator.iter_errors(parsed), key=lambda e: list(map(str, e.absolute_path)))
        errors = [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in found]
        return parsed, errors

    def stream(self, request: LLMRequest, ctx: RequestContext) -> Iterator[str]:
        """Prepared eagerly (bad requests are plain 400s); the returned iterator yields SSE frames."""
        prepared = self.prepare(request, ctx, streaming=True)
        model = self._model(prepared)
        return self._frames(prepared, model)

    def _frames(self, prepared: Prepared, model: Any) -> Iterator[str]:
        text_parts: list[str] = []
        usage_in = usage_out = 0
        try:
            for chunk in self.runner.stream(model, prepared.messages):
                text = text_of(chunk)
                text_parts.append(text)
                if chunk.usage_metadata:
                    usage_in += int(chunk.usage_metadata.get("input_tokens", 0))
                    usage_out += int(chunk.usage_metadata.get("output_tokens", 0))
                if text:
                    yield _frame("token", {"text": text})
        except ApiError as exc:
            yield _frame("error", {"code": exc.code, "message": exc.message})
            return
        joined = "".join(text_parts)
        done = self._response(
            prepared, None, usage_in or prepared.input_tokens, usage_out or prompting.estimate_tokens(joined)
        )
        done.pop("output")
        yield _frame("done", done)


def _frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
