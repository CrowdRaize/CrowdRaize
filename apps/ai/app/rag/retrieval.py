"""Top-k chunks across the requested collections (ADVS-F03). Never returns a chunk from any other collection."""

from dataclasses import dataclass
from typing import Any

import structlog

from app.providers.embeddings import EmbeddingProvider
from app.vectorstore import VectorStore

logger = structlog.get_logger(__name__)
HINT_CHARS = 300


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    similarity: float
    metadata: dict[str, Any]
    collection: str


def retrieve(
    question: str,
    collections: list[str],
    *,
    store: VectorStore,
    embedder: EmbeddingProvider,
    top_k: int = 5,
    history_hint: str | None = None,
) -> list[Chunk]:
    query = question
    if history_hint and len(question.split()) < 5:  # "and the price?" needs the previous question to mean anything
        query = f"{history_hint[:HINT_CHARS]} {question}"
    vector = embedder.embed([query])[0]
    found: list[tuple[int, Chunk]] = []
    for position, collection in enumerate(collections):
        for hit in store.query(collection, vector, top_k):
            found.append((position, Chunk(hit.id, hit.document, hit.similarity, hit.metadata, collection)))
    found.sort(key=lambda item: (-item[1].similarity, item[0], item[1].id))
    return only_requested([chunk for _, chunk in found], collections)[:top_k]


def only_requested(chunks: list[Chunk], collections: list[str]) -> list[Chunk]:
    """Defence in depth: a chunk that names a collection or startup outside the request is dropped."""
    allowed_startups = {name.removeprefix("startup_") for name in collections if name.startswith("startup_")} | {""}
    kept: list[Chunk] = []
    for chunk in chunks:
        if chunk.collection in collections and chunk.metadata.get("startup_id", "") in allowed_startups:
            kept.append(chunk)
        else:
            logger.error("rag.leak_blocked", collection=chunk.collection)
    return kept
