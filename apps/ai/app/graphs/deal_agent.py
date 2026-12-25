"""The private deal agent (NEGO-F08): a small LangGraph state machine `prepare -> generate -> guard -> finish`.

The guard enforces LI-11 (information only): a recommendation in the output sends the graph back to `generate` once,
and a second hit replaces the output with a fixed safe answer. The service holds no database: it sees only what Core
put in `deal_context`, which Core builds from the calling party's own data.
"""

import json
import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.auth import RequestContext
from app.gateway.prompting import estimate_tokens
from app.gateway.schemas import DataBlock, StructuredRequest
from app.gateway.service import Gateway

TASK = "deal_agent"
PROMPT_ID = "deal_agent"
PROMPT_VERSION = "v1"
SCHEMA_ID = "ai/deal_agent_output.v1"
MAX_INPUT_TOKENS = 24_000
REMINDER = "Remove investment advice; give information only."
SAFE_ANALYSIS = "I can explain the terms, market data and risks, but I can't tell you whether or how much to invest."
RECOMMENDATION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\byou should (invest|back|fund|accept the deal)\b",
        r"\bI (recommend|advise)\b",
        r"\bworth investing\b",
        r"\bdo not invest\b",
        r"\binvest (more|less)\b",
    )
]


class DealContext(BaseModel):
    startup: dict[str, Any] = Field(default_factory=dict)
    context_excerpt: str = ""
    messages: list[dict[str, Any]] = Field(default_factory=list)
    terms: list[dict[str, Any]] = Field(default_factory=list)
    own_positions: list[dict[str, Any]] = Field(default_factory=list)
    previous_outputs: list[dict[str, Any]] = Field(default_factory=list)
    deterministic_flags: list[dict[str, Any]] = Field(default_factory=list)
    benchmarks: dict[str, Any] = Field(default_factory=dict)
    focus: str | None = None


class DealAgentRequest(BaseModel):
    party: Literal["founder", "investor"]
    deal_context: DealContext
    token_budget: int | None = Field(default=None, gt=0)


class State(TypedDict, total=False):
    request: DealAgentRequest
    blocks: list[DataBlock]
    output: dict[str, Any]
    model: str
    usage_in: int
    usage_out: int
    attempts: int
    hit: bool


def _block(source: str, value: Any) -> DataBlock:
    return DataBlock(source=source, content=json.dumps(value, ensure_ascii=False))


def _prepare(state: State) -> State:
    ctx = state["request"].deal_context
    messages = list(ctx.messages)

    def build() -> list[DataBlock]:
        return [
            _block("deal_messages", messages),
            _block("startup_context", {"startup": ctx.startup, "excerpt": ctx.context_excerpt}),
            _block("deal_terms", ctx.terms),
            _block("own_positions", ctx.own_positions),
            _block("benchmarks", ctx.benchmarks),
            _block("rule_flags", ctx.deterministic_flags),
            _block("previous_suggestions", ctx.previous_outputs),
            _block("user_focus", ctx.focus or ""),
        ]

    blocks = build()
    while messages and sum(estimate_tokens(b.content) for b in blocks) > MAX_INPUT_TOKENS:
        messages.pop(0)  # oldest first
        blocks = build()
    return {"blocks": blocks, "attempts": 0, "usage_in": 0, "usage_out": 0}


def _make_generate(gateway: Gateway, rctx: RequestContext) -> Any:
    def generate(state: State) -> State:
        reminder = REMINDER if state["attempts"] > 0 else ""
        request = StructuredRequest(
            task=TASK,
            prompt_id=PROMPT_ID,
            prompt_version=PROMPT_VERSION,
            schema_id=SCHEMA_ID,
            input={"party": state["request"].party, "reminder": reminder},
            data_blocks=state["blocks"],
        )
        response = gateway.structured(request, rctx)
        return {
            "output": response["output"],
            "model": response["model"],
            "attempts": state["attempts"] + 1,
            "usage_in": state["usage_in"] + response["usage"]["input_tokens"],
            "usage_out": state["usage_out"] + response["usage"]["output_tokens"],
        }

    return generate


def _texts(output: dict[str, Any]) -> list[str]:
    texts = [str(output.get("analysis", ""))]
    texts += [str(f.get("reason", "")) for f in output.get("flags", [])]
    if output.get("suggestion"):
        texts.append(str(output["suggestion"].get("text", "")))
    return texts


def _flagged(text: str) -> bool:
    return any(pattern.search(text) for pattern in RECOMMENDATION_PATTERNS)


def _guard(state: State) -> State:
    return {"hit": any(_flagged(t) for t in _texts(state["output"]))}


def _after_guard(state: State) -> str:
    if not state["hit"]:
        return "finish"
    return "generate" if state["attempts"] < 2 else "sanitize"


def _sanitize(state: State) -> State:
    output = state["output"]
    kept = [f for f in output.get("flags", []) if not _flagged(str(f.get("reason", "")))]
    return {"output": {"analysis": SAFE_ANALYSIS, "flags": kept, "suggestion": None}}


def _finish(state: State) -> State:
    return {}


def build_graph(gateway: Gateway, rctx: RequestContext) -> Any:
    graph = StateGraph(State)
    graph.add_node("prepare", _prepare)
    graph.add_node("generate", _make_generate(gateway, rctx))
    graph.add_node("guard", _guard)
    graph.add_node("sanitize", _sanitize)
    graph.add_node("finish", _finish)
    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "generate")
    graph.add_edge("generate", "guard")
    graph.add_conditional_edges(
        "guard", _after_guard, {"generate": "generate", "sanitize": "sanitize", "finish": "finish"}
    )
    graph.add_edge("sanitize", "finish")
    graph.add_edge("finish", END)
    return graph.compile()


def run(gateway: Gateway, request: DealAgentRequest, rctx: RequestContext) -> dict[str, Any]:
    final = build_graph(gateway, rctx).invoke({"request": request})
    return {
        "output": final["output"],
        "model": final["model"],
        "prompt_id": PROMPT_ID,
        "prompt_version": PROMPT_VERSION,
        "usage": {"input_tokens": final["usage_in"], "output_tokens": final["usage_out"]},
        "ai_generated": True,
        "advisory_scope": "information_only",
    }
