from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.auth import RequestContext, request_context
from app.gateway.schemas import LLMRequest, StructuredRequest
from app.gateway.service import Gateway

router = APIRouter(prefix="/v1/llm")
Context = Annotated[RequestContext, Depends(request_context)]


def _gateway(request: Request) -> Gateway:
    gateway: Gateway = request.app.state.gateway
    return gateway


@router.post("/complete")
def complete(body: LLMRequest, ctx: Context, request: Request) -> dict[str, Any]:
    return _gateway(request).complete(body, ctx)


@router.post("/structured")
def structured(body: StructuredRequest, ctx: Context, request: Request) -> dict[str, Any]:
    return _gateway(request).structured(body, ctx)


@router.post("/stream")
def stream(body: LLMRequest, ctx: Context, request: Request) -> StreamingResponse:
    frames = _gateway(request).stream(body, ctx)
    return StreamingResponse(frames, media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
