"""Core's client for the AI service, exposed as the `llm` provider: `providers.get("llm").post(...)`."""

import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from django.conf import settings

from crowdraise.platform import providers, service_jwt
from crowdraise.platform.errors import DomainError
from crowdraise.platform.middleware import REQUEST_ID_HEADER, current_request_id
from crowdraise.platform.providers import ProviderError

PROVIDER_NAME = "llm"
TIMEOUT_S = 120.0
TOKEN_TTL_S = 120
SYSTEM_SUBJECT = "system"


class AIClient:
    """Interface of the `llm` provider."""

    def post(
        self, path: str, json: dict[str, Any], *, user_id: str | None = None, task: str | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def stream(
        self, path: str, json: dict[str, Any], *, user_id: str | None = None, task: str | None = None
    ) -> Iterator[dict[str, Any]]:
        raise NotImplementedError


def _raise_for_error(response: httpx.Response) -> None:
    """4xx answers become `DomainError`; 5xx and unreadable answers are provider failures (they feed the breaker)."""
    if response.status_code < 400:
        return
    error: Any = None
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        error = None
    # A model that answered twice with unusable output is not an outage: it must not trip the breaker or read as
    # "unavailable" (`ai_invalid_output`, 502, carries the tokens spent in `details.usage`).
    invalid_output = isinstance(error, dict) and error.get("code") == "ai_invalid_output"
    if (response.status_code >= 500 and not invalid_output) or not isinstance(error, dict) or "code" not in error:
        raise ProviderError(f"AI service answered {response.status_code}")
    details = error.get("details")
    raise DomainError(
        str(error["code"]),
        str(error.get("message", "")),
        response.status_code,
        details if isinstance(details, dict) else None,
    )


class HttpAIClient(AIClient):
    """Calls `AI_SERVICE_URL` with a fresh service JWT (iss core, aud ai, 120 s) and Core's request id on every call."""

    def __init__(self) -> None:
        self._http = providers.http_client(PROVIDER_NAME)

    def _request(self, user_id: str | None, task: str | None) -> tuple[str, dict[str, str]]:
        request_id = current_request_id() or ""
        token = service_jwt.mint("core", "ai", user_id or SYSTEM_SUBJECT, request_id or "no-request", task, TOKEN_TTL_S)
        headers = {"Authorization": f"Bearer {token}"}
        if request_id:
            headers[REQUEST_ID_HEADER] = request_id
        return str(settings.AI_SERVICE_URL).rstrip("/"), headers

    def post(
        self, path: str, json: dict[str, Any], *, user_id: str | None = None, task: str | None = None
    ) -> dict[str, Any]:
        base, headers = self._request(user_id, task)
        try:
            response = self._http.post(base + path, json=json, headers=headers)
        except httpx.HTTPError as exc:
            raise ProviderError("AI service is unreachable") from exc
        _raise_for_error(response)
        body = response.json()
        return body if isinstance(body, dict) else {"data": body}

    def stream(
        self, path: str, json: dict[str, Any], *, user_id: str | None = None, task: str | None = None
    ) -> Iterator[dict[str, Any]]:
        """Server-sent events parsed into dicts, in order; an `event:` line adds an `"event"` key."""
        base, headers = self._request(user_id, task)
        try:
            with self._http.stream("POST", base + path, json=json, headers=headers) as response:
                if response.status_code >= 400:
                    response.read()
                    _raise_for_error(response)
                event_name: str | None = None
                for line in response.iter_lines():
                    if line.startswith("event:"):
                        event_name = line.removeprefix("event:").strip()
                    elif line.startswith("data:"):
                        data = line.removeprefix("data:").strip()
                        if data and data != "[DONE]":
                            parsed = _loads(data)
                            yield {"event": event_name, **parsed} if event_name else parsed
                        event_name = None
        except httpx.HTTPError as exc:
            raise ProviderError("AI service is unreachable") from exc


def _loads(data: str) -> dict[str, Any]:
    try:
        value = json.loads(data)
    except ValueError:
        raise ProviderError("AI service sent an unreadable event") from None
    return value if isinstance(value, dict) else {"data": value}


# Dev helpers: a module may register `task -> fn(request_json) -> output | None` to make unscripted fake structured
# calls answer with something richer than `{}` (for example PITCH_DEMO_FAKE_COMPLETE). Returning None keeps `{}`.
FAKE_STRUCTURED_DEFAULTS: dict[str, Callable[[dict[str, Any]], dict[str, Any] | None]] = {}


class FakeAIClient(AIClient):
    """Scripted answers per path: `script(path, response_or_exception)`. For `post`, a list is played one item per call;
    for `stream`, the scripted list is the event sequence."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._scripts: dict[str, Any] = {}

    def script(self, path: str, response: Any) -> None:
        self._scripts[path] = response

    def _default(self, path: str, json: dict[str, Any]) -> Any:
        """Unscripted `/v1/llm/*` calls answer with the gateway's response shape so callers work out of the box."""
        task = str(json.get("task", ""))
        response = {
            "model": "claude-sonnet-5-5",
            "prompt_id": json.get("prompt_id", ""),
            "prompt_version": json.get("prompt_version", ""),
            "usage": {"input_tokens": 0, "output_tokens": 0},
            "ai_generated": True,
            "advisory_scope": None,
        }
        if path == "/v1/llm/complete":
            return {"output": f"FAKE:{task}", **response}
        if path == "/v1/llm/structured":
            fn = FAKE_STRUCTURED_DEFAULTS.get(task)
            return {"output": (fn(json) if fn else None) or {}, **response}
        if path == "/v1/deals/agent":
            fn = FAKE_STRUCTURED_DEFAULTS.get("deal_agent")
            return {
                "output": (fn(json) if fn else None) or {"analysis": "", "flags": [], "suggestion": None},
                **{**response, "advisory_scope": "information_only", "prompt_id": "deal_agent", "prompt_version": "v1"},
            }
        if path == "/v1/rag/index":  # ADVS: publishing events index in the background of almost any test
            return {"chunk_count": 1, "replaced_chunks": 0, "embedding_provider": "fake", "dim": 1024}
        if path == "/v1/rag/delete":
            return {"deleted_chunks": 0}
        if path == "/v1/rag/answer":
            meta = {
                "route": "kb",
                "confidence": 0.9,
                "citations": [],
                "advisory_scope": "information_only",
                "mode": json.get("mode", ""),
                "retrieved": 0,
                "web_results": 0,
            }
            done = {
                "model": "fake",
                "prompt_id": "advisory_answer",
                "prompt_version": "v1",
                "usage": {"input_tokens": 10, "output_tokens": 3},
                "ai_generated": True,
                "advisory_scope": "information_only",
            }
            return [
                {"event": "token", "text": "FAKE answer"},
                {"event": "meta", **meta},
                {"event": "done", **done},
            ]
        if path == "/v1/mentor/answer":
            due = bool(json.get("followup_refs"))
            return {
                "answer": "FAKE answer",
                "steps": [
                    {
                        "text": "Interview 10 customers this week",
                        "measurable_outcome": "10 interviews logged by Friday",
                        "ref": None,
                    }
                ],
                "follow_up": "FAKE follow-up?" if due else None,
                "route": "kb",
                "confidence": 0.9,
                "citations": [],
                **{**response, "advisory_scope": "information_only", "prompt_id": "mentor_answer"},
            }
        if path == "/v1/graphs/marketplace-agent":  # a value of the right type for every output field
            samples = {"string": "FAKE text", "number": 1.5, "integer": 1, "boolean": True}
            fields = json.get("definition", {}).get("outputs_schema", {}).get("properties", {})
            output = {k: (v.get("enum") or [samples.get(v.get("type", "string"))])[0] for k, v in fields.items()}
            return {
                **response,
                "output": output,
                "error": None,
                "tool_calls": [],
                "prompt_id": "marketplace_agent",
                "prompt_version": "v1",
            }
        if path == "/v1/mentor/memory":
            return {
                "summary": "FAKE summary",
                **{**response, "prompt_id": "mentor_memory", "prompt_version": "v1"},
            }
        if path == "/v1/llm/stream":
            return [{"event": "token", "text": f"FAKE:{task}"}, {"event": "done", **response}]
        return None

    def _next(self, path: str, *, sequence: bool, json: dict[str, Any] | None = None) -> Any:
        """The scripted value. For `post` a list is played one item per call; for `stream` it is the events."""
        if path not in self._scripts:
            default = self._default(path, json or {})
            if default is None:
                raise ProviderError(f"FakeAIClient has no script for {path}")
            return default
        value = self._scripts[path]
        if sequence and isinstance(value, list):
            if not value:
                raise ProviderError(f"FakeAIClient script for {path} is exhausted")
            value = value.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def post(
        self, path: str, json: dict[str, Any], *, user_id: str | None = None, task: str | None = None
    ) -> dict[str, Any]:
        self.calls.append(("post", {"path": path, "json": json, "user_id": user_id, "task": task}))
        result: dict[str, Any] = self._next(path, sequence=True, json=json)
        return result

    def stream(
        self, path: str, json: dict[str, Any], *, user_id: str | None = None, task: str | None = None
    ) -> Iterator[dict[str, Any]]:
        self.calls.append(("stream", {"path": path, "json": json, "user_id": user_id, "task": task}))
        events = self._next(path, sequence=False, json=json)
        yield from events


def register_provider() -> None:
    providers.register(PROVIDER_NAME, interface=AIClient, real=HttpAIClient, fake=FakeAIClient, timeout_s=TIMEOUT_S)
