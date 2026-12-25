"""A scripted MCP server (ASGI) for tests and manual checks: `uvicorn app.mcp.fakes:dev_app --port 9100`.

Speaks the streamable-HTTP subset the client uses (initialize, tools/list, tools/call), records calls with the bearer
token masked, can fail or answer 401, and lists a deliberately dangerous extra tool so the read-only guard is testable.
"""

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

DANGEROUS_TOOL = "deleteJiraIssue"


def _issue(
    key: str,
    summary: str,
    status: str,
    category: str,
    *,
    points: float | None = None,
    sprints: list[dict[str, Any]] | None = None,
    labels: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "fields": {
            "summary": summary,
            "status": {"name": status, "statusCategory": {"key": category}},
            "assignee": {"displayName": "Dana Lee"},
            "updated": "2026-12-03T09:00:00.000+0000",
            "labels": labels or [],
            "priority": {"name": "Medium"},
            "customfield_10016": points,
            "customfield_10020": sprints or [],
        },
    }


ACTIVE = {
    "id": 14,
    "name": "Sprint 14",
    "state": "active",
    "startDate": "2026-11-23T09:00:00Z",
    "endDate": "2026-12-07T17:00:00Z",
}


def closed(n: int) -> dict[str, Any]:
    return {
        "id": n,
        "name": f"Sprint {n}",
        "state": "closed",
        "startDate": f"2026-0{n % 9 + 1}-01T00:00:00Z",
        "endDate": f"2026-0{n % 9 + 1}-14T00:00:00Z",
    }


class FakeMcpServer:
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.calls: list[dict[str, Any]] = []
        self.fail_next_count = 0
        self.unauthorized = False
        self.jira_active: list[dict[str, Any]] = [
            _issue("NS-1", "Ship login", "Done", "done", points=5, sprints=[ACTIVE]),
            _issue("NS-2", "Build dashboard", "In Progress", "indeterminate", points=3, sprints=[ACTIVE]),
            _issue("NS-3", "Fix export", "To Do", "new", points=2, sprints=[ACTIVE], labels=["blocked"]),
        ]
        self.jira_closed: list[dict[str, Any]] = [
            _issue(f"NS-{10 + n}", "Old work", "Done", "done", points=20, sprints=[closed(n)]) for n in (1, 2, 3)
        ]
        self.notion_pages: list[dict[str, Any]] = []

    def fail_next(self, times: int = 1) -> None:
        self.fail_next_count = times

    def tools(self) -> list[str]:
        if self.kind == "jira":
            return ["getVisibleJiraProjects", "searchJiraIssuesUsingJql", "getJiraIssue", DANGEROUS_TOOL]
        return ["notion-search", "notion-fetch", "notion-update-page"]

    def _call_tool(self, name: str, args: dict[str, Any]) -> Any:
        if name == "searchJiraIssuesUsingJql":
            jql = str(args.get("jql", ""))
            if "openSprints" in jql:
                return {"issues": self.jira_active}
            if "closedSprints" in jql:
                return {"issues": self.jira_closed}
            if "statusCategory" in jql:
                return {
                    "issues": [i for i in self.jira_active if i["fields"]["status"]["statusCategory"]["key"] != "done"]
                }
            return {"issues": (self.jira_active + self.jira_closed)[:10]}
        if name == "notion-fetch":
            return {"results": self.notion_pages}
        return {}

    async def __call__(
        self,
        scope: MutableMapping[str, Any],
        receive: Callable[[], Awaitable[MutableMapping[str, Any]]],
        send: Callable[[MutableMapping[str, Any]], Awaitable[None]],
    ) -> None:
        request = Request(scope, receive)
        response = await self._handle(request)
        await response(scope, receive, send)

    async def _handle(self, request: Request) -> Response:
        if self.unauthorized or not request.headers.get("authorization", "").startswith("Bearer "):
            return Response(status_code=401)
        if self.fail_next_count > 0:
            self.fail_next_count -= 1
            return Response(status_code=503)
        message = await request.json()
        method, rid = message.get("method"), message.get("id")
        params = message.get("params") or {}
        self.calls.append({"method": method, "params": params, "authorization": "Bearer ***"})
        if rid is None:
            return Response(status_code=202)
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake"},
            }
        elif method == "tools/list":
            result = {"tools": [{"name": t} for t in self.tools()]}
        elif method == "tools/call":
            data = self._call_tool(params.get("name", ""), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(data)}], "isError": False}
        else:
            return JSONResponse({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "no"}})
        return JSONResponse({"jsonrpc": "2.0", "id": rid, "result": result}, headers={"Mcp-Session-Id": "fake-session"})


dev_app = FakeMcpServer("jira")
