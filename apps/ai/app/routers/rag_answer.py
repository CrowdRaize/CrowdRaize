"""POST /v1/rag/answer (ADVS-F03), server-sent events."""

import itertools
import json
from collections.abc import Iterator
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.auth import RequestContext, request_context
from app.errors import ApiError
from app.graphs import advisory

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/v1/rag")
Context = Annotated[RequestContext, Depends(request_context)]


def _frame(event: dict[str, Any]) -> str:
    data = {key: value for key, value in event.items() if key != "event"}
    return f"event: {event['event']}\ndata: {json.dumps(data)}\n\n"


def _guarded(events: Iterator[dict[str, Any]]) -> Iterator[str]:
    try:
        for event in events:
            yield _frame(event)
    except ApiError as exc:
        yield _frame({"event": "error", "code": exc.code, "message": exc.message})
    except Exception as exc:
        logger.error("rag.stream_failed", error=type(exc).__name__)
        yield _frame({"event": "error", "code": "ai_unavailable", "message": "The AI service failed."})


@router.post("/answer")
def answer(body: advisory.AnswerRequest, ctx: Context, request: Request) -> StreamingResponse:
    state = request.app.state
    events = advisory.run(body, ctx, state.gateway, state.vectorstore, state.settings)
    # Failures before the first event (bad collections, mismatch, store down) are plain JSON errors.
    first = next(events)
    if first["event"] == "error":
        raise ApiError(first["code"], first["message"], 503)
    return StreamingResponse(
        _guarded(itertools.chain([first], events)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
