import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from app.auth import RequestContext, request_context
from app.errors import ApiError
from app.mcp import service

router = APIRouter(prefix="/v1/mcp")
Context = Annotated[RequestContext, Depends(request_context)]
REQUEST_TIMEOUT_S = 45.0


@router.post("/sync")
async def sync(body: service.McpSyncRequest, ctx: Context, request: Request) -> dict[str, Any]:
    """Read-only workspace sync. Only Core (service JWT) may call it; the response never contains the token."""
    try:
        return await asyncio.wait_for(
            service.run(request.app.state.settings, body, ctx.request_id), timeout=REQUEST_TIMEOUT_S
        )
    except TimeoutError:
        raise ApiError("mcp_unavailable", "The workspace took too long to answer.", 502) from None
