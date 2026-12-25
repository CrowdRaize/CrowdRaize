"""POST /v1/embeddings/embed (ADVS-F01)."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, StringConstraints

from app.auth import require_service_jwt
from app.providers.embeddings import get_embedder

router = APIRouter(prefix="/v1/embeddings", dependencies=[Depends(require_service_jwt)])


class EmbedRequest(BaseModel):
    texts: list[Annotated[str, StringConstraints(min_length=1, max_length=8000)]] = Field(min_length=1, max_length=64)


@router.post("/embed")
def embed(body: EmbedRequest, request: Request) -> dict[str, Any]:
    embedder = get_embedder(request.app.state.settings)
    return {"vectors": embedder.embed(body.texts), "dim": embedder.dim, "provider": embedder.name}
