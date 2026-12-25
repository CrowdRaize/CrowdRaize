"""A thin MCP streamable-HTTP client (JSON-RPC over POST) that can only call read tools.

Deviation from the prompt: written on httpx instead of the official `mcp` SDK, to avoid a new dependency and keep
the transport testable in-process; it speaks the subset the sync needs (initialize, tools/call).
"""

import json
from typing import Any

import httpx

from app.mcp.tool_map import READ_TOOLS

PROTOCOL_VERSION = "2025-03-26"
TOOL_TIMEOUT_S = 15.0


class McpError(Exception):
    """Base class for MCP failures."""


class McpUnavailable(McpError):  # noqa: N818
    """Server unreachable, timed out or broke the protocol: 502 `mcp_unavailable`."""


class McpUnauthorized(McpError):  # noqa: N818
    """The server rejected the bearer token: 401 `provider_auth`."""


class McpWriteBlocked(McpError):  # noqa: N818
    """A tool outside the read allow-list was requested."""


def _payload(response: httpx.Response) -> dict[str, Any]:
    """Body of a JSON-RPC reply, whether sent as JSON or as one server-sent event."""
    text = response.text
    if "text/event-stream" in response.headers.get("content-type", ""):
        data = [line.removeprefix("data:").strip() for line in text.splitlines() if line.startswith("data:")]
        text = data[-1] if data else ""
    try:
        body = json.loads(text)
    except ValueError:
        raise McpUnavailable("invalid MCP response") from None
    if not isinstance(body, dict):
        raise McpUnavailable("invalid MCP response")
    return body


class McpClient:
    def __init__(self, url: str, token: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._url = url
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self._http = httpx.AsyncClient(timeout=TOOL_TIMEOUT_S, transport=transport)
        self._next_id = 0
        self._ready = False

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _rpc(self, method: str, params: dict[str, Any], *, notify: bool = False) -> dict[str, Any]:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notify:
            self._next_id += 1
            message["id"] = self._next_id
        try:
            response = await self._http.post(self._url, json=message, headers=self._headers)
        except httpx.HTTPError:
            raise McpUnavailable("MCP server unreachable") from None
        if response.status_code in (401, 403):
            raise McpUnauthorized("MCP server rejected the token")
        if response.status_code >= 400:
            raise McpUnavailable(f"MCP server error {response.status_code}")
        session = response.headers.get("mcp-session-id")
        if session:
            self._headers["Mcp-Session-Id"] = session
        if notify:
            return {}
        body = _payload(response)
        if "error" in body:
            raise McpUnavailable("MCP protocol error")
        result = body.get("result")
        return result if isinstance(result, dict) else {}

    async def _initialize(self) -> None:
        if self._ready:
            return
        await self._rpc(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "crowdraise-sync", "version": "1"},
            },
        )
        await self._rpc("notifications/initialized", {}, notify=True)
        self._ready = True

    async def call(self, tool: str, arguments: dict[str, Any]) -> Any:
        """Call one read tool and return its parsed JSON (or text) content."""
        if tool not in READ_TOOLS:
            raise McpWriteBlocked(tool)
        await self._initialize()
        result = await self._rpc("tools/call", {"name": tool, "arguments": arguments})
        if result.get("isError"):
            raise McpUnavailable("MCP tool reported an error")
        texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
        joined = "\n".join(texts)
        try:
            return json.loads(joined)
        except ValueError:
            return joined
