"""The runner for hosted marketplace agents (MKT-F07): a short loop of structured steps.

A seller's agent is a prompt and a list of tools from a fixed catalogue, never code. The prompt is data here: it shapes
the result, while tools, steps, tokens and time are limited by this module. A run that breaks a limit ends with an
`error` in a normal answer, so Core still meters the tokens it used.
"""

import json
import time
from collections.abc import Callable
from typing import Any, Literal

import jsonschema
import structlog
from pydantic import BaseModel, Field

from app.auth import RequestContext
from app.errors import ApiError
from app.gateway.schemas import DataBlock, LLMRequest, StructuredRequest
from app.gateway.service import Gateway
from app.providers.web_search import WebSearchProvider, get_web_search

logger = structlog.get_logger(__name__)

TASK = "marketplace_agent_run"
PROMPT_ID, TOOL_PROMPT_ID, PROMPT_VERSION = "marketplace_agent", "marketplace_tool", "v1"
SCHEMA_ID = "ai/marketplace_agent_step.v1"

MAX_STEPS = 6
MAX_TOOL_CALLS = 4
TIME_LIMIT_S = 90.0
MAX_SEARCH_RESULTS = 5
MAX_ARGS = 4_000  # characters of one call's arguments
MAX_TOOL_TOKENS = 1_500
LEAK_LENGTH = 100  # a run of this many characters of the seller's prompt in the output blocks it

CATALOGUE = {
    "web_search": 'searches the web. args: {"query": "..."}. Returns titles, URLs and short excerpts.',
    "content_generation": 'writes a text. args: {"instructions": "..."}.',
    "social_post_draft": 'drafts a social media post. args: {"platform": "...", "brief": "..."}.',
    "email_draft": 'drafts an email. args: {"recipient": "...", "brief": "..."}.',
}


class Definition(BaseModel):
    system_prompt: str = Field(max_length=8_000)
    tools: list[str] = Field(default_factory=list, max_length=10)
    model: Literal["standard", "fast"] = "standard"
    max_tokens_per_run: int = Field(gt=0, le=8_000)
    outputs_schema: dict[str, Any]


class AgentRunRequest(BaseModel):
    definition: Definition
    inputs: dict[str, Any]
    token_budget: int | None = Field(default=None, gt=0)
    model_override: str | None = None


class _Stop(Exception):  # noqa: N818 - ends the loop with a code for the buyer
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def _texts(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [text for item in value.values() for text in _texts(item)]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return [str(value)]


def leaks(prompt: str, output: dict[str, Any]) -> bool:
    """Whether the output repeats at least `LEAK_LENGTH` characters of the seller's prompt in a row."""
    secret, shown = _squash(prompt), _squash(" ".join(_texts(output)))
    pieces = {secret[i : i + LEAK_LENGTH] for i in range(len(secret) - LEAK_LENGTH + 1)}
    return bool(pieces) and any(shown[i : i + LEAK_LENGTH] in pieces for i in range(len(shown) - LEAK_LENGTH + 1))


def _strict(schema: dict[str, Any]) -> dict[str, Any]:
    return {**schema, "additionalProperties": False}


class Runner:
    def __init__(
        self,
        gateway: Gateway,
        request: AgentRunRequest,
        ctx: RequestContext,
        *,
        search: Callable[[], WebSearchProvider],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.gateway, self.request, self.ctx = gateway, request, ctx
        self.search, self.clock = search, clock
        self.deadline = clock() + TIME_LIMIT_S
        self.tools = [name for name in request.definition.tools if name in CATALOGUE]
        self.results: list[dict[str, Any]] = []
        self.errors: list[str] = []
        self.tokens_in = self.tokens_out = 0
        self.model = ""
        override = request.model_override  # Core's budget rule wins over the seller's choice
        if override is None and request.definition.model == "fast":
            override = gateway.settings.ai_model_tier_classify
        self.override = override

    # --- limits ---

    def _remaining(self) -> int:
        """Output tokens left for this run. Called before every model call."""
        if self.clock() >= self.deadline:
            raise _Stop("time_limit")
        left = self.request.definition.max_tokens_per_run - self.tokens_out
        if left <= 0:
            raise _Stop("token_limit")
        return left

    def _spent(self, usage: dict[str, Any], model: str = "") -> None:
        self.tokens_in += int(usage.get("input_tokens", 0))
        self.tokens_out += int(usage.get("output_tokens", 0))
        self.model = model or self.model

    # --- steps ---

    def _blocks(self) -> list[DataBlock]:
        definition = self.request.definition
        blocks = [
            DataBlock(source="agent_definition", content=definition.system_prompt),
            DataBlock(source="output_schema", content=json.dumps(definition.outputs_schema, ensure_ascii=False)),
            DataBlock(source="buyer_input", content=json.dumps(self.request.inputs, ensure_ascii=False)),
        ]
        blocks += [DataBlock(source="tool", content=json.dumps(r, ensure_ascii=False)) for r in self.results]
        if self.errors:
            blocks.append(DataBlock(source="validation_errors", content="\n".join(self.errors)))
        return blocks

    def _step(self, number: int) -> dict[str, Any]:
        request = StructuredRequest(
            task=TASK,
            prompt_id=PROMPT_ID,
            prompt_version=PROMPT_VERSION,
            schema_id=SCHEMA_ID,
            input={
                "tools": [{"name": name, "description": CATALOGUE[name]} for name in self.tools],
                "steps_left": MAX_STEPS - number,
                "calls_left": MAX_TOOL_CALLS - len(self.results),
            },
            data_blocks=self._blocks(),
            model_override=self.override,
            max_output_tokens=self._remaining(),
        )
        try:
            response = self.gateway.structured(request, self.ctx)
        except ApiError as exc:
            if exc.code != "ai_invalid_output":
                raise
            self._spent((exc.details or {}).get("usage") or {})
            raise _Stop("output_invalid") from exc
        self._spent(response["usage"], response["model"])
        step: dict[str, Any] = response["output"]
        return step

    def _call_tool(self, name: str, args: dict[str, Any]) -> None:
        if len(self.results) >= MAX_TOOL_CALLS:
            raise _Stop("tool_limit")
        text = json.dumps(args, ensure_ascii=False)
        if name not in self.tools:
            result: Any = "Refused: this agent can't use that tool."
        elif len(text) > MAX_ARGS:
            result = "Refused: the arguments are too long."
        elif name == "web_search":
            result = self._web_search(str(args.get("query") or ""))
        else:
            result = self._write(name, text)
        self.results.append({"tool": name, "args": args if len(text) <= MAX_ARGS else {}, "result": result})

    def _web_search(self, query: str) -> Any:
        if not query.strip():
            return "Refused: the query is empty."
        self._remaining()
        try:
            found = self.search().search(query, MAX_SEARCH_RESULTS)
        except Exception as exc:  # the search is optional: the agent can still answer without it
            logger.warning("marketplace_agent.search_failed", error=type(exc).__name__)
            return "The search is unavailable right now."
        return [{"title": r.title, "url": r.url, "excerpt": r.content} for r in found]

    def _write(self, name: str, text: str) -> str:
        response = self.gateway.complete(
            LLMRequest(
                task=TASK,
                prompt_id=TOOL_PROMPT_ID,
                prompt_version=PROMPT_VERSION,
                input={"tool": name},
                data_blocks=[DataBlock(source="request", content=text)],
                model_override=self.override,
                max_output_tokens=min(MAX_TOOL_TOKENS, self._remaining()),
            ),
            self.ctx,
        )
        self._spent(response["usage"], response["model"])
        return str(response["output"])

    def _check(self, output: dict[str, Any]) -> bool:
        """True when the output is good. The first bad one gets another step, the second ends the run."""
        if leaks(self.request.definition.system_prompt, output):
            raise _Stop("output_blocked")
        validator = jsonschema.Draft202012Validator(_strict(self.request.definition.outputs_schema))
        errors = [
            f"{'/'.join(map(str, e.absolute_path)) or 'output'}: {e.message}"[:300]
            for e in validator.iter_errors(output)
        ]
        if not errors:
            return True
        if self.errors:
            raise _Stop("output_invalid")
        self.errors = errors[:5]
        return False

    def _loop(self) -> dict[str, Any]:
        for number in range(MAX_STEPS):
            step = self._step(number)
            if step["action"] == "tool":
                self._call_tool(str(step["tool"]), step["args"])
            elif self._check(step["output"]):
                output: dict[str, Any] = step["output"]
                return output
        raise _Stop("output_invalid" if self.errors else "step_limit")

    def run(self) -> dict[str, Any]:
        output, error = None, None
        try:
            output = self._loop()
            if self.clock() >= self.deadline:
                raise _Stop("time_limit")
        except _Stop as stop:
            output, error = None, stop.code
        logger.info("marketplace_agent.finished", error=error, tool_calls=len(self.results))
        return {
            "output": output,
            "error": error,
            "tool_calls": [r["tool"] for r in self.results],
            "model": self.model,
            "prompt_id": PROMPT_ID,
            "prompt_version": PROMPT_VERSION,
            "usage": {"input_tokens": self.tokens_in, "output_tokens": self.tokens_out},
            "ai_generated": True,
            "advisory_scope": None,
        }


def run(gateway: Gateway, request: AgentRunRequest, ctx: RequestContext) -> dict[str, Any]:
    return Runner(gateway, request, ctx, search=lambda: get_web_search(gateway.settings)).run()
