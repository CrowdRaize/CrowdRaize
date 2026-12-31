"""POST /v1/mentor/answer and /v1/mentor/memory (MENT). Plain JSON: Core streams the finished answer."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.auth import RequestContext, request_context
from app.graphs import mentor

router = APIRouter(prefix="/v1/mentor")
Context = Annotated[RequestContext, Depends(request_context)]


@router.post("/answer")
def answer(body: mentor.MentorRequest, ctx: Context, request: Request) -> dict[str, Any]:
    state = request.app.state
    return mentor.run(body, ctx, state.gateway, state.vectorstore, state.settings)


@router.post("/memory")
def memory(body: mentor.MemoryRequest, ctx: Context, request: Request) -> dict[str, Any]:
    return mentor.summarize(body, ctx, request.app.state.gateway)
