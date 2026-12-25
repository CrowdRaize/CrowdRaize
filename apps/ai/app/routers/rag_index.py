"""POST /v1/rag/index and /v1/rag/delete (ADVS-F02). Internal: Core is the only caller. No LLM call happens here."""

import hashlib
from typing import Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, model_validator

from app.auth import require_service_jwt
from app.config import Settings
from app.errors import ApiError
from app.providers.embeddings import get_embedder
from app.rag.chunking import chunk_text
from app.vectorstore import KB_GLOBAL, VectorStore, collection_name_for_startup, validate_collection_name

router = APIRouter(prefix="/v1/rag", dependencies=[Depends(require_service_jwt)])
EMBED_BATCH = 64


class IndexRequest(BaseModel):
    collection: str
    startup_id: UUID | None = None
    source_type: Literal["context", "artifact", "founder_doc", "kb_doc"]
    source_key: str = Field(min_length=1, max_length=120)
    source_id: UUID
    source_version: int = Field(ge=0)
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(max_length=1_000_000)

    @model_validator(mode="after")
    def startup_matches_collection(self) -> Self:
        if self.collection == KB_GLOBAL and self.startup_id is not None:
            raise ValueError("startup_id must be null for the global collection")
        if self.collection.startswith("startup_") and (
            self.startup_id is None or self.collection != collection_name_for_startup(self.startup_id)
        ):
            raise ValueError("startup_id does not match the collection")
        return self


class DeleteRequest(BaseModel):
    collection: str
    source_key: str | None = Field(default=None, min_length=1, max_length=120)
    drop_collection: bool = False

    @model_validator(mode="after")
    def one_target(self) -> Self:
        if self.drop_collection == (self.source_key is not None):
            raise ValueError("give source_key, or drop_collection without source_key")
        return self


def _store(request: Request) -> VectorStore:
    store: VectorStore = request.app.state.vectorstore
    return store


@router.post("/index")
def index(body: IndexRequest, request: Request) -> dict[str, Any]:
    validate_collection_name(body.collection)
    settings: Settings = request.app.state.settings
    store = _store(request)
    embedder = get_embedder(settings)
    store.collection(body.collection)  # refuses an embedding mismatch before any work
    try:
        chunks = chunk_text(body.text, tokens=settings.rag_chunk_tokens, overlap=settings.rag_chunk_overlap)
        vectors: list[list[float]] = []
        for start in range(0, len(chunks), EMBED_BATCH):
            vectors += embedder.embed(chunks[start : start + EMBED_BATCH])
    except ApiError:
        raise
    except Exception as exc:
        raise ApiError("ai_unavailable", "The knowledge store is temporarily unavailable.", 503) from exc
    ids = [
        hashlib.sha1(
            f"{body.collection}|{body.source_key}|{body.source_version}|{i}".encode(), usedforsecurity=False
        ).hexdigest()
        for i in range(len(chunks))
    ]
    if chunks:
        metadata: dict[str, Any] = {
            "startup_id": str(body.startup_id) if body.startup_id else "",
            "source_type": body.source_type,
            "source_key": body.source_key,
            "source_id": str(body.source_id),
            "source_version": body.source_version,
            "title": body.title,
        }
        metadatas = [{**metadata, "chunk_index": i} for i in range(len(chunks))]
        store.upsert(body.collection, ids, chunks, vectors, metadatas)
    # Add first, delete second, so a question asked meanwhile still finds something.
    replaced = store.delete(
        body.collection,
        {"$and": [{"source_key": body.source_key}, {"source_version": {"$ne": body.source_version}}]},
    )
    store.delete(  # a shorter re-index of the same version leaves no tail behind
        body.collection,
        {
            "$and": [
                {"source_key": body.source_key},
                {"source_version": body.source_version},
                {"chunk_index": {"$gte": len(chunks)}},
            ]
        },
    )
    return {
        "chunk_count": len(chunks),
        "replaced_chunks": replaced,
        "embedding_provider": embedder.name,
        "dim": embedder.dim,
    }


@router.post("/delete")
def delete(body: DeleteRequest, request: Request) -> dict[str, int]:
    validate_collection_name(body.collection)
    store = _store(request)
    if body.drop_collection:
        return {"deleted_chunks": store.drop(body.collection)}
    return {"deleted_chunks": store.delete(body.collection, {"source_key": body.source_key})}
