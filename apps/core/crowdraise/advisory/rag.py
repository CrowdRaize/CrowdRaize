"""Indexing facade (ADVS-F02). Core never talks to Chroma: everything goes through the AI service."""

import hashlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.db import transaction

from crowdraise.advisory.models import IndexRecord
from crowdraise.platform import ai, providers
from crowdraise.platform.errors import DomainError
from crowdraise.startups import services as startups

KB_GLOBAL = "kb_global"
MAX_TASK_TEXT_BYTES = 200_000
MODES = ("investor_dd", "founder_advisor", "mentor")
TASK = "advisory_answer"
MAX_HISTORY = 10
MAX_HISTORY_CHARS = 4000
MAX_OTHER_NAMES = 200


@dataclass(frozen=True)
class RagToken:
    text: str


@dataclass(frozen=True)
class RagMeta:
    route: str
    confidence: float
    citations: list[dict[str, str]]
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RagDone:
    model: str
    prompt_id: str
    prompt_version: str
    usage: dict[str, int]
    ai_generated: bool
    advisory_scope: str


RagEvent = RagToken | RagMeta | RagDone


@dataclass(frozen=True)
class RagAnswer:
    text: str
    route: str
    confidence: float
    citations: list[dict[str, str]]
    model: str
    prompt_version: str
    usage: dict[str, int]


def answer(
    user: Any, startup: Any, mode: str, question: str, history: Sequence[dict[str, str]] = ()
) -> Iterator[RagEvent]:
    """Stream one answer about one startup. Does NO access check: the caller (sessions, NEGO, ASST) must."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    collections = [collection_for(startup)]
    others: list[str] = []
    if mode == "investor_dd":
        others = list(
            startups.visible_to(user)
            .exclude(pk=startup.pk)
            .order_by("-published_at")
            .values_list("name", flat=True)[:MAX_OTHER_NAMES]
        )
    else:
        collections.append(KB_GLOBAL)
    payload = {
        "question": question,
        "mode": mode,
        "startup_id": str(startup.pk),
        "startup_name": startup.name,
        "industry": startup.industry,
        "collections": collections,
        "history": [
            {"role": item["role"], "content": item["content"][:MAX_HISTORY_CHARS]}
            for item in list(history)[-MAX_HISTORY:]
        ],
        "other_startup_names": [name[:120] for name in others],
    }
    return _parse(ai.call_stream(TASK, "/v1/rag/answer", payload, user=user))


def _parse(events: Iterator[dict[str, Any]]) -> Iterator[RagEvent]:
    try:
        for event in events:
            name = event.get("event")
            if name == "token":
                yield RagToken(str(event.get("text", "")))
            elif name == "meta":
                extra = {k: v for k, v in event.items() if k not in ("event", "route", "confidence", "citations")}
                yield RagMeta(event["route"], event["confidence"], event["citations"], extra)
            elif name == "done":
                yield RagDone(
                    str(event.get("model") or ""),
                    str(event.get("prompt_id", "")),
                    str(event.get("prompt_version", "")),
                    dict(event.get("usage") or {}),
                    bool(event.get("ai_generated", True)),
                    str(event.get("advisory_scope", "information_only")),
                )
            elif name == "error":
                raise DomainError("ai_unavailable", ai.AI_UNAVAILABLE_MESSAGE, 503)
    finally:
        ai.close_stream(events)


def answer_text(user: Any, startup: Any, mode: str, question: str, history: Sequence[dict[str, str]] = ()) -> RagAnswer:
    """`answer`, drained into one object."""
    parts: list[str] = []
    meta: RagMeta | None = None
    done: RagDone | None = None
    for event in answer(user, startup, mode, question, history):
        if isinstance(event, RagToken):
            parts.append(event.text)
        elif isinstance(event, RagMeta):
            meta = event
        else:
            done = event
    if meta is None or done is None:
        raise DomainError("ai_unavailable", ai.AI_UNAVAILABLE_MESSAGE, 503)
    return RagAnswer(
        "".join(parts), meta.route, meta.confidence, meta.citations, done.model, done.prompt_version, done.usage
    )


# MENT registers a lister that yields `index_source` keyword arguments for every KB document.
_kb_listers: list[Callable[[], Iterable[dict[str, Any]]]] = []


def register_kb_source_lister(fn: Callable[[], Iterable[dict[str, Any]]]) -> None:
    if fn not in _kb_listers:
        _kb_listers.append(fn)


def kb_sources() -> list[dict[str, Any]]:
    return [source for lister in _kb_listers for source in lister()]


def collection_for(startup: Any) -> str:
    return f"startup_{startup.pk}" if startup is not None else KB_GLOBAL


def _default_key(source_type: str, source_id: Any) -> str:
    return "context" if source_type == "context" else f"{source_type}:{source_id}"


def index_source(
    *,
    startup: Any = None,
    source_type: str,
    source_id: Any,
    version: int,
    title: str,
    text: str,
    source_key: str | None = None,
    force: bool = False,
) -> IndexRecord:
    """Record the source and queue indexing. An unchanged, already indexed version queues nothing unless `force`."""
    if startup is None and source_type != "kb_doc":
        raise ValueError("only kb_doc sources may be global")
    collection = collection_for(startup)
    key = source_key or _default_key(source_type, source_id)
    digest = hashlib.sha256(text.encode()).hexdigest()
    lookup: dict[str, Any] = {"collection": collection, "source_type": source_type, "source_key": key}
    with transaction.atomic():
        record = IndexRecord.objects.select_for_update().filter(**lookup).first()
        if record is not None and record.source_version > version:
            return record  # events can arrive out of order; never go back to an older version
        if (
            record is not None
            and not force
            and record.status == IndexRecord.Status.INDEXED
            and (record.source_version, record.content_hash) == (version, digest)
        ):
            return record
        record, _ = IndexRecord.objects.update_or_create(
            **lookup,
            defaults={
                "startup": startup,
                "source_id": source_id,
                "source_version": version,
                "content_hash": digest,
                "status": IndexRecord.Status.PENDING,
                "error_code": "",
                "attempts": 0,
            },
        )
        # A large text is re-read by the task from its owner, so the broker is not flooded. Core cannot re-read KB text.
        large = source_type != "kb_doc" and len(text.encode()) > MAX_TASK_TEXT_BYTES
        args = (str(record.pk), version, title, None if large else text)
        transaction.on_commit(lambda: _enqueue(*args))
    return record


def _enqueue(record_id: str, version: int, title: str, text: str | None) -> None:
    from crowdraise.advisory.tasks import index_source_task

    index_source_task.delay(record_id, version, title, text)


def delete_source(source_type: str, source_id: Any, startup: Any = None, source_key: str | None = None) -> None:
    collection = collection_for(startup)
    key = source_key or _default_key(source_type, source_id)
    providers.get("llm").post("/v1/rag/delete", {"collection": collection, "source_key": key, "drop_collection": False})
    IndexRecord.objects.filter(collection=collection, source_type=source_type, source_key=key).delete()


def delete_startup(startup: Any) -> None:
    collection = collection_for(startup)
    providers.get("llm").post("/v1/rag/delete", {"collection": collection, "source_key": None, "drop_collection": True})
    IndexRecord.objects.filter(collection=collection).delete()
