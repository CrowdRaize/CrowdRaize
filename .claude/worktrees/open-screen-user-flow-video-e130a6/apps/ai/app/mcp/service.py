"""One MCP sync: redeem the single-use grant at Core, read the workspace, normalise, forget the token."""

from typing import Any, Literal

import httpx
import structlog
from pydantic import BaseModel, Field

from app import service_jwt
from app.config import Settings
from app.errors import ApiError
from app.mcp import jira, notion
from app.mcp.client import McpClient, McpUnauthorized, McpUnavailable, McpWriteBlocked

logger = structlog.get_logger(__name__)
REDEEM_PATH = "/internal/integrations/grants/redeem"


class ResourceIn(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    name: str = Field(default="", max_length=200)
    type: str = Field(default="", max_length=20)


class McpSyncRequest(BaseModel):
    provider: Literal["jira", "notion"]
    grant: str = Field(min_length=1, max_length=200)
    resources: list[ResourceIn] = Field(min_length=1, max_length=20)


async def redeem_grant(
    settings: Settings, grant: str, request_id: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, Any]:
    token = service_jwt.mint("ai", "core", "mcp-sync", request_id or "no-request", None, 60)
    try:
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as http:
            response = await http.post(
                settings.core_url.rstrip("/") + REDEEM_PATH,
                json={"grant": grant},
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError:
        raise ApiError("mcp_unavailable", "The workspace could not be reached.", 502) from None
    if response.status_code != 200:
        raise ApiError("grant_invalid", "The sync grant is not valid.", 409)
    body = response.json()
    if not isinstance(body, dict) or not isinstance(body.get("access_token"), str):
        raise ApiError("grant_invalid", "The sync grant is not valid.", 409)
    return dict(body)


async def run(
    settings: Settings,
    request: McpSyncRequest,
    request_id: str,
    *,
    core_transport: httpx.AsyncBaseTransport | None = None,
    mcp_transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    redeemed = await redeem_grant(settings, request.grant, request_id, transport=core_transport)
    url = settings.atlassian_mcp_url if request.provider == "jira" else settings.notion_mcp_url
    client = McpClient(url, str(redeemed["access_token"]), transport=mcp_transport)
    resources = [r.model_dump() for r in request.resources]
    try:
        if request.provider == "jira":
            return await jira.sync(client, str(redeemed.get("account_ref", "")), resources)
        return await notion.sync(client, resources)
    except McpUnauthorized:
        raise ApiError("provider_auth", "The workspace rejected the connection.", 401) from None
    except McpUnavailable:
        raise ApiError("mcp_unavailable", "The workspace is temporarily unavailable.", 502) from None
    except McpWriteBlocked:
        logger.error("mcp.write_blocked")
        raise ApiError("ai_invalid_output", "The workspace data could not be read.", 502) from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ApiError("ai_invalid_output", "The workspace data could not be read.", 502) from None
    finally:
        await client.aclose()
        del redeemed  # the token lives only for this request
