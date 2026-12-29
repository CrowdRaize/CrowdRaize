"""The mentor graph (MENT-F02 to F04): retrieve -> score -> documents, web or nothing -> one validated answer.

Not streamed: the whole answer must pass its schema before Core sends the founder the first word. The collections come
from the startup id, never from the request, so a bad payload cannot name another startup's documents.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal
from uuid import UUID

import structlog
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.auth import RequestContext
from app.config import Settings
from app.errors import ApiError
from app.gateway.schemas import DataBlock, StructuredRequest
from app.gateway.service import Gateway
from app.providers.embeddings import get_embedder
from app.providers.web_search import WebResult
from app.rag import citations, retrieval, scoring, web
from app.vectorstore import KB_GLOBAL, VectorStore, collection_name_for_startup, validate_collection_name

logger = structlog.get_logger(__name__)

TASK = "mentor_answer"
MEMORY_TASK = "mentor_memory"
MEMORY_PROMPT_VERSION = "v1"
MEMORY_SCHEMA = "ai/mentor_memory.v1"
WEB_QUERY_CHARS = 200
# Input room kept free for the answer, so a long prompt cannot leave the model too few tokens to finish its JSON.
OUTPUT_RESERVE = 2048

MENTOR_VARIANTS: dict[str, dict[str, str]] = {
    "v1": {"schema_id": "ai/mentor_reply.v1"},
    "v2": {"schema_id": "ai/mentor_answer.v1"},
    "v3": {"schema_id": "ai/mentor_answer.v2", "followup_schema_id": "ai/mentor_answer_followup.v2"},
}

ShortText = Annotated[str, StringConstraints(max_length=200)]
Ref = Annotated[str, StringConstraints(pattern=r"^[IC][0-9]{1,2}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Profile(Strict):
    name: str = Field(max_length=200)
    industry: str = Field(default="", max_length=60)
    stage: str = Field(default="", max_length=60)


class HistoryItem(Strict):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=1500)


class Item(Strict):
    ref: Ref
    text: ShortText
    measurable_outcome: ShortText
    age_days: int = Field(default=0, ge=0)


class MentorRequest(Strict):
    startup_id: UUID
    startup_profile: Profile
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    history: list[HistoryItem] = Field(default_factory=list, max_length=10)
    summary_memory: str = Field(default="", max_length=4000)
    open_items: list[Item] = Field(default_factory=list, max_length=20)
    open_total: int = Field(default=0, ge=0)
    completed_items: list[Item] = Field(default_factory=list, max_length=5)
    followup_refs: list[Ref] = Field(default_factory=list, max_length=3)
    prompt_version: str
    model_override: str | None = None  # added by Core's budget hook
    token_budget: int | None = Field(default=None, gt=0)  # read by `request_context`


class MemoryMessage(Strict):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=1500)
    steps: list[ShortText] = Field(default_factory=list, max_length=5)


class MemoryRequest(Strict):
    previous_summary: str = Field(default="", max_length=4000)
    messages: list[MemoryMessage] = Field(min_length=1, max_length=20)
    model_override: str | None = None
    token_budget: int | None = Field(default=None, gt=0)


@dataclass
class GraphState:
    chunks: list[retrieval.Chunk] = field(default_factory=list)
    confidence: float = 0.0
    route: str = "none"
    web_results: list[WebResult] = field(default_factory=list)
    citations: list[dict[str, str]] = field(default_factory=list)
    response: dict[str, Any] = field(default_factory=dict)


def _own_chunks(chunks: list[retrieval.Chunk], startup_id: UUID) -> list[retrieval.Chunk]:
    """Defence in depth behind `retrieval.only_requested`: a chunk of another startup never reaches the model."""
    kept = [chunk for chunk in chunks if chunk.metadata.get("startup_id") in (None, "", str(startup_id))]
    if len(kept) != len(chunks):
        logger.error("mentor.leak_blocked", dropped=len(chunks) - len(kept), kept=len(kept))
    return kept


def _items_block(items: list[Item], *, ages: bool) -> str:
    keys = {"ref", "text", "measurable_outcome", "age_days"} if ages else {"ref", "text", "measurable_outcome"}
    return "\n".join(json.dumps(item.model_dump(include=keys), ensure_ascii=False) for item in items)


def _memory_blocks(body: MentorRequest) -> list[DataBlock]:
    due = [item for item in body.open_items if item.ref in body.followup_refs]
    candidates = [
        ("earlier_advice", body.summary_memory),
        ("open_items", _items_block(body.open_items, ages=True)),
        ("completed_items", _items_block(body.completed_items, ages=False)),
        ("follow_up_items", _items_block(due, ages=True)),
    ]
    return [DataBlock(source=source, content=content) for source, content in candidates if content]


def build(body: MentorRequest, ctx: RequestContext, gateway: Gateway, store: VectorStore, settings: Settings) -> Any:
    variant = MENTOR_VARIANTS[body.prompt_version]

    def retrieve(state: GraphState) -> dict[str, Any]:
        collections = [validate_collection_name(collection_name_for_startup(body.startup_id)), KB_GLOBAL]
        chunks = retrieval.retrieve(  # a collection that does not exist yet simply has no chunks
            body.question,
            collections,
            store=store,
            embedder=get_embedder(settings),
            top_k=settings.rag_top_k,
            history_hint=next((item.content for item in reversed(body.history) if item.role == "user"), None),
        )
        return {"chunks": _own_chunks(chunks, body.startup_id)}

    def score(state: GraphState) -> dict[str, Any]:
        value = scoring.confidence([chunk.similarity for chunk in state.chunks])
        return {"confidence": value, "route": scoring.route(value, settings.rag_confidence_threshold)}

    def web_search(state: GraphState) -> dict[str, Any]:
        # Only the question leaves the platform, nothing about the startup (MENT-A11).
        results = web.search(body.question[:WEB_QUERY_CHARS], settings=settings)
        return {"web_results": results, "route": "web" if results else "none"}

    def generate(state: GraphState) -> dict[str, Any]:
        chunks = [chunk for chunk in state.chunks if chunk.similarity >= settings.rag_chunk_min_sim]
        blocks, cited = citations.build(chunks if state.route == "kb" else [], state.web_results)
        history = [
            {"source": f"history.{number}", "content": f"{item.role}: {item.content}"}
            for number, item in enumerate(body.history, start=1)
        ]
        schema_id = variant["schema_id"]
        if body.followup_refs:  # this schema requires `follow_up`, so the gateway's one retry enforces the question
            schema_id = variant.get("followup_schema_id", schema_id)
        while True:
            request = StructuredRequest(
                task=TASK,
                prompt_id=TASK,
                prompt_version=body.prompt_version,
                schema_id=schema_id,
                input={
                    "route": state.route,
                    "open_total": body.open_total,
                    "has_follow_ups": bool(body.followup_refs),
                },
                data_blocks=[
                    DataBlock(source="founder_question", content=body.question),
                    DataBlock(source="startup_profile", content=body.startup_profile.model_dump_json()),
                    *(_memory_blocks(body) if body.prompt_version == "v3" else []),
                    *(DataBlock(**block) for block in [*history, *blocks]),
                ],
                model_override=body.model_override,
            )
            if not (history or len(blocks) > 1) or _fits(gateway, request, ctx):
                break
            # Too large: the oldest history goes first, then the weakest source.
            if history:
                history.pop(0)
            else:
                blocks.pop()
                cited.pop()
        return {"response": gateway.structured(request, ctx), "citations": cited}

    graph = StateGraph(GraphState)
    graph.add_node("retrieve", retrieve)
    graph.add_node("score", score)
    graph.add_node("web_search", web_search)
    graph.add_node("generate", generate)
    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "score")
    graph.add_conditional_edges(
        "score", lambda s: "generate" if s.route == "kb" else "web_search", ["generate", "web_search"]
    )
    graph.add_edge("web_search", "generate")
    graph.add_edge("generate", END)
    return graph.compile()


def _fits(gateway: Gateway, request: StructuredRequest, ctx: RequestContext) -> bool:
    try:
        prepared = gateway.prepare(request, ctx)
    except ApiError as exc:
        if exc.code != "token_budget_exceeded":
            raise
        return False
    return prepared.input_tokens + OUTPUT_RESERVE <= ctx.token_budget


def run(
    body: MentorRequest, ctx: RequestContext, gateway: Gateway, store: VectorStore, settings: Settings
) -> dict[str, Any]:
    if body.prompt_version not in MENTOR_VARIANTS:
        raise ApiError(
            "unknown_prompt", "Unknown prompt.", 400, {"prompt_id": TASK, "prompt_version": body.prompt_version}
        )
    started = time.perf_counter()
    final = build(body, ctx, gateway, store, settings).invoke(GraphState())
    response = final["response"]
    output = response["output"]
    steps = [
        {
            "text": step["text"],
            "measurable_outcome": step["measurable_outcome"],
            **({"ref": step["references_item"]} if "references_item" in step else {}),
        }
        for step in output.get("steps", [])
    ]
    logger.info(
        "mentor.answered",
        request_id=ctx.request_id,
        startup_id=str(body.startup_id),
        route=final["route"],
        confidence=final["confidence"],
        chunk_count=len(final["chunks"]),
        web_results=len(final["web_results"]),
        step_count=len(steps),
        model=response["model"],
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
    return {
        "answer": output["answer"],
        "steps": steps,
        "follow_up": output.get("follow_up"),
        "route": final["route"],
        "confidence": final["confidence"],
        "citations": final["citations"],
        **{key: value for key, value in response.items() if key != "output"},
    }


def summarize(body: MemoryRequest, ctx: RequestContext, gateway: Gateway) -> dict[str, Any]:
    """Merge new messages into the rolling summary (MENT-F04)."""
    blocks = [DataBlock(source="previous_summary", content=body.previous_summary)] if body.previous_summary else []
    for number, message in enumerate(body.messages, start=1):
        steps = "".join(f"\n- {step}" for step in message.steps)
        content = f"{message.role}: {message.content}" + (f"\nSteps given:{steps}" if steps else "")
        blocks.append(DataBlock(source=f"message.{number}", content=content))
    response = gateway.structured(
        StructuredRequest(
            task=MEMORY_TASK,
            prompt_id=MEMORY_TASK,
            prompt_version=MEMORY_PROMPT_VERSION,
            schema_id=MEMORY_SCHEMA,
            data_blocks=blocks,
            model_override=body.model_override,
        ),
        ctx,
    )
    return {
        "summary": response["output"]["summary"],
        **{key: value for key, value in response.items() if key != "output"},
    }
