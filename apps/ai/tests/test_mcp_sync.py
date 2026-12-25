"""DASH-F04 AI side: normalisation, read-only guard, grant redemption, route errors. No network."""

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import service_jwt
from app.config import Settings
from app.errors import ApiError
from app.main import create_app
from app.mcp import jira, notion, service
from app.mcp.client import McpClient, McpUnauthorized, McpUnavailable, McpWriteBlocked
from app.mcp.fakes import DANGEROUS_TOOL, FakeMcpServer
from tests.conftest import K1, make_settings

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _client(server: FakeMcpServer) -> McpClient:
    return McpClient("http://mcp.test/", "tok", transport=httpx.ASGITransport(app=server))


def _core(status: int = 200, body: dict[str, Any] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/integrations/grants/redeem"
        return httpx.Response(
            status, json=body or {"provider": "jira", "access_token": "ws-token", "account_ref": "c1", "resources": []}
        )

    return httpx.MockTransport(handler)


async def test_jira_sync_normalises_sprint_velocity_and_blockers() -> None:
    server = FakeMcpServer("jira")
    out = await jira.sync(_client(server), "c1", [{"id": "10001", "name": "NS", "type": "project"}])
    assert out["sprint_name"] == "Sprint 14" and out["completion_basis"] == "points"
    assert out["sprint_completion_pct"] == 50.0  # 5 of 10 points done
    assert [v["points"] for v in out["velocity"]] == [20.0, 20.0, 20.0]
    assert out["open_issues"] == 2 and out["blockers"] == [{"key": "NS-3", "summary": "Fix export"}]
    assert out["provider"] == "jira" and len(out["recent_issues"]) <= 10
    assert all("authorization" not in json.dumps(c) or "***" in json.dumps(c) for c in server.calls)


async def test_jira_without_active_sprint_has_null_sprint_fields() -> None:
    server = FakeMcpServer("jira")
    server.jira_active = []
    out = await jira.sync(_client(server), "c1", [{"id": "10001", "name": "NS", "type": "project"}])
    assert out["sprint_name"] is None and out["sprint_completion_pct"] is None and out["completion_basis"] is None


async def test_notion_sync_counts_statuses_and_milestone_notes() -> None:
    server = FakeMcpServer("notion")

    def page(pid: str, status: str | None, milestone: bool, edited: str) -> dict[str, Any]:
        props: dict[str, Any] = {"Name": {"type": "title", "title": [{"plain_text": f"Page {pid}"}]}}
        if status:
            props["Status"] = {"type": "status", "status": {"name": status}}
        props["Milestone"] = {"type": "checkbox", "checkbox": milestone}
        return {"object": "page", "id": pid, "last_edited_time": edited, "properties": props}

    server.notion_pages = [
        page("a", "Done", True, "2026-12-02T00:00:00Z"),
        page("b", None, False, "2026-12-01T00:00:00Z"),
    ]
    out = await notion.sync(_client(server), [{"id": "db1", "name": "Plan", "type": "database"}])
    assert out["page_count"] == 2 and out["pages_by_status"] == {"Done": 1, "No status": 1}
    assert out["milestone_notes"][0]["title"] == "Page a"


async def test_read_only_guard_blocks_unlisted_tools_even_if_server_offers_them() -> None:
    server = FakeMcpServer("jira")
    assert DANGEROUS_TOOL in server.tools()
    client = _client(server)
    with pytest.raises(McpWriteBlocked):
        await client.call(DANGEROUS_TOOL, {"key": "NS-1"})
    assert server.calls == []  # nothing was even sent


async def test_client_errors_map_to_unauthorized_and_unavailable() -> None:
    server = FakeMcpServer("jira")
    server.unauthorized = True
    with pytest.raises(McpUnauthorized):
        await _client(server).call("getJiraIssue", {})
    server.unauthorized = False
    server.fail_next(1)
    with pytest.raises(McpUnavailable):
        await _client(server).call("getJiraIssue", {})


async def test_service_redeems_grant_and_maps_failures() -> None:
    settings = make_settings()
    service_jwt.configure(settings.service_jwt_keys, settings.service_jwt_active_kid)
    server = FakeMcpServer("jira")
    req = service.McpSyncRequest(provider="jira", grant="g", resources=[service.ResourceIn(id="10001", type="project")])
    out = await service.run(
        settings, req, "req-12345678", core_transport=_core(), mcp_transport=httpx.ASGITransport(app=server)
    )
    assert out["provider"] == "jira" and "ws-token" not in json.dumps(out)
    assert server.calls[0]["authorization"] == "Bearer ***"
    with pytest.raises(ApiError) as bad:
        await service.run(
            settings, req, "req-12345678", core_transport=_core(404), mcp_transport=httpx.ASGITransport(app=server)
        )
    assert bad.value.code == "grant_invalid" and bad.value.status == 409
    server.unauthorized = True
    with pytest.raises(ApiError) as auth:
        await service.run(
            settings, req, "req-12345678", core_transport=_core(), mcp_transport=httpx.ASGITransport(app=server)
        )
    assert auth.value.code == "provider_auth" and auth.value.status == 401


def test_route_requires_a_core_service_token() -> None:
    client = TestClient(create_app(Settings(service_jwt_keys=json.dumps({"k1": K1}), service_jwt_active_kid="k1")))
    body = {"provider": "jira", "grant": "g", "resources": [{"id": "1"}]}
    assert client.post("/v1/mcp/sync", json=body).status_code == 401
    token = service_jwt.mint("core", "ai", "system", "req-12345678", "mcp_sync")
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post(
        "/v1/mcp/sync", json={"provider": "slack", "grant": "g", "resources": []}, headers=headers
    ).status_code in (400, 422)
