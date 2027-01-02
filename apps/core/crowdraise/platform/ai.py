"""The way Core modules call the AI gateway: quota checks, usage charging, error mapping and AI labels (LI-7)."""

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from crowdraise.platform import ai_quota, providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

AI_UNAVAILABLE_MESSAGE = "The AI assistant is temporarily unavailable. Please try again shortly."


class _User(Protocol):
    id: Any


@dataclass(frozen=True)
class AIResult:
    output: Any
    model: str
    prompt_id: str
    prompt_version: str
    usage: dict[str, int]
    ai_generated: bool = True
    advisory_scope: str | None = None


@dataclass(frozen=True)
class AIStreamEvent:
    event: str
    data: dict[str, Any] = field(default_factory=dict)
    result: AIResult | None = None  # set on the `done` event


PreCall = Callable[[str, Any], dict[str, Any] | None]
PostCall = Callable[[str, Any, AIResult], None]
_pre_call: list[PreCall] = []
_post_call: list[PostCall] = []


def register_pre_call(fn: PreCall) -> None:
    """`fn(task, user)` may return extra request fields (for example `model_override`) merged into the request."""
    _pre_call.append(fn)


def register_post_call(fn: PostCall) -> None:
    """`fn(task, user, result)` runs after every successful call (cost metering)."""
    _post_call.append(fn)


def clear_hooks() -> None:
    _pre_call.clear()
    _post_call.clear()


def _unavailable() -> DomainError:
    return DomainError("ai_unavailable", AI_UNAVAILABLE_MESSAGE, 503)


def _body(
    task: str,
    prompt_id: str,
    prompt_version: str,
    user: Any,
    input: dict[str, Any],  # noqa: A002 - field name fixed by the gateway contract
    data_blocks: Sequence[dict[str, str]],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "task": task,
        "prompt_id": prompt_id,
        "prompt_version": prompt_version,
        "input": input,
        "data_blocks": [dict(block) for block in data_blocks],
    }
    for hook in _pre_call:
        body.update(hook(task, user) or {})
    body.update(extra or {})
    return body


def _result(answer: dict[str, Any]) -> AIResult:
    usage = answer.get("usage") or {}
    return AIResult(
        output=answer.get("output"),
        model=str(answer.get("model") or ""),  # null when no model ran (advisory "none" route)
        prompt_id=str(answer.get("prompt_id", "")),
        prompt_version=str(answer.get("prompt_version", "")),
        usage={"input_tokens": int(usage.get("input_tokens", 0)), "output_tokens": int(usage.get("output_tokens", 0))},
        ai_generated=True,
        advisory_scope=answer.get("advisory_scope"),
    )


def _finish(task: str, user: Any, result: AIResult) -> AIResult:
    if user is not None:
        ai_quota.charge(user.id, result.usage["input_tokens"] + result.usage["output_tokens"])
    for hook in _post_call:
        hook(task, user, result)
    return result


def _call(path: str, body: dict[str, Any], user: Any, task: str) -> dict[str, Any]:
    try:
        answer: dict[str, Any] = providers.get("llm").post(
            path, body, user_id=str(user.id) if user is not None else None, task=task
        )
    except (ProviderUnavailable, ProviderError):  # before DomainError: an open breaker is a DomainError subclass
        raise _unavailable() from None
    except DomainError as exc:
        _charge_spent_tokens(user, exc)
        raise
    return answer


def _charge_spent_tokens(user: Any, error: DomainError) -> None:
    """An invalid structured answer still cost tokens (both attempts): charge them, then let the error through."""
    usage = (error.details or {}).get("usage")
    if user is None or error.code != "ai_invalid_output" or not isinstance(usage, dict):
        return
    ai_quota.charge(user.id, int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0)))


def complete(
    task: str,
    prompt_id: str,
    prompt_version: str,
    *,
    user: Any,
    input: dict[str, Any],  # noqa: A002
    data_blocks: Sequence[dict[str, str]] = (),
    model_override: str | None = None,
    token_budget: int | None = None,
) -> AIResult:
    if user is not None:
        ai_quota.check(user.id)
    extra: dict[str, Any] = {}
    if model_override:
        extra["model_override"] = model_override
    if token_budget is not None:
        extra["token_budget"] = token_budget
    body = _body(task, prompt_id, prompt_version, user, input, data_blocks, extra or None)
    return _finish(task, user, _result(_call("/v1/llm/complete", body, user, task)))


def structured(
    task: str,
    prompt_id: str,
    prompt_version: str,
    schema_id: str,
    *,
    user: Any,
    input: dict[str, Any],  # noqa: A002
    data_blocks: Sequence[dict[str, str]] = (),
    token_budget: int | None = None,
) -> AIResult:
    if user is not None:
        ai_quota.check(user.id)
    extra: dict[str, Any] = {"schema_id": schema_id}
    if token_budget is not None:
        extra["token_budget"] = token_budget
    body = _body(task, prompt_id, prompt_version, user, input, data_blocks, extra)
    return _finish(task, user, _result(_call("/v1/llm/structured", body, user, task)))


def graph(path: str, task: str, *, user: Any, body: dict[str, Any]) -> AIResult:
    """Call an AI-service graph endpoint (for example `/v1/deals/agent`) with the same quota, budget hooks and
    metering as `structured`. `body` is the endpoint's own request."""
    if user is not None:
        ai_quota.check(user.id)
    for hook in _pre_call:  # the budget hook raises here when the task is paused
        hook(task, user)
    return _finish(task, user, _result(_call(path, body, user, task)))


def stream(
    task: str,
    prompt_id: str,
    prompt_version: str,
    *,
    user: Any,
    input: dict[str, Any],  # noqa: A002
    data_blocks: Sequence[dict[str, str]] = (),
) -> Iterator[AIStreamEvent]:
    """Yields `token`, then `done` (with `.result`, after the quota is charged); an `error` event ends the stream."""
    if user is not None:
        ai_quota.check(user.id)
    body = _body(task, prompt_id, prompt_version, user, input, data_blocks)
    try:
        for raw in providers.get("llm").stream(
            "/v1/llm/stream", body, user_id=str(user.id) if user is not None else None, task=task
        ):
            name = str(raw.get("event") or "message")
            data = {key: value for key, value in raw.items() if key != "event"}
            if name == "done":
                yield AIStreamEvent("done", data, _finish(task, user, _result(data)))
            else:
                yield AIStreamEvent(name, data)
    except DomainError:
        raise
    except (ProviderUnavailable, ProviderError):
        raise _unavailable() from None


def call(task: str, path: str, payload: dict[str, Any], *, user: Any) -> dict[str, Any]:
    """Post to any AI-service endpoint with the same quota, budget hooks and metering as `structured`."""
    if user is not None:
        ai_quota.check(user.id)
    body = dict(payload)
    for hook in _pre_call:
        body.update(hook(task, user) or {})
    answer = _call(path, body, user, task)
    if answer.get("usage"):
        _finish(task, user, _result(answer))
    return answer


def call_stream(task: str, path: str, payload: dict[str, Any], *, user: Any) -> Iterator[dict[str, Any]]:
    """Like `call` for a streaming endpoint. The checks run now; the events come as `AIClient.stream` yields them,
    and `done` charges the quota."""
    if user is not None:
        ai_quota.check(user.id)
    body = dict(payload)
    for hook in _pre_call:
        body.update(hook(task, user) or {})
    return _events(task, path, body, user)


def _events(task: str, path: str, body: dict[str, Any], user: Any) -> Iterator[dict[str, Any]]:
    stream: Iterator[dict[str, Any]] = iter(())
    try:
        stream = providers.get("llm").stream(path, body, user_id=str(user.id) if user is not None else None, task=task)
        for event in stream:
            if event.get("event") == "done":
                _finish(task, user, _result(event))
            yield event
    except (ProviderUnavailable, ProviderError):  # before DomainError: an open breaker is a DomainError subclass
        raise _unavailable() from None
    finally:
        close_stream(stream)


def close_stream(stream: Iterator[Any]) -> None:
    """End a stream now. `for` does not close what it reads, so without this an abandoned answer runs on until Python
    happens to clean it up."""
    close = getattr(stream, "close", None)
    if close is not None:
        close()


def label_fields(result: AIResult) -> dict[str, Any]:
    """The three fields every record that stores AI output must keep (module rule 8, LI-7)."""
    return {
        "ai_generated": True,
        "ai_model": result.model,
        "ai_prompt_version": f"{result.prompt_id}@{result.prompt_version}",
    }
