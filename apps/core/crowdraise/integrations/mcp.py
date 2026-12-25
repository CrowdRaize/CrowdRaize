"""`mcp_jira` / `mcp_notion` providers: the real adapter asks the AI service, the fake returns a scripted snapshot."""

from typing import Any

from crowdraise.integrations import constants as c
from crowdraise.platform import providers
from crowdraise.platform.ai_client import PROVIDER_NAME as AI_PROVIDER
from crowdraise.platform.providers.errors import ProviderError


class McpSyncProvider:
    def sync(self, *, provider: str, grant: str, resources: list[dict[str, Any]]) -> dict[str, Any]:
        raise NotImplementedError


class AiServiceMcpSync(McpSyncProvider):
    def sync(self, *, provider: str, grant: str, resources: list[dict[str, Any]]) -> dict[str, Any]:
        client = providers.get(AI_PROVIDER)
        return dict(
            client.post("/v1/mcp/sync", {"provider": provider, "grant": grant, "resources": resources}, task="mcp_sync")
        )


class AuthRejected(ProviderError):
    """The AI service answered 401 provider_auth: the workspace token no longer works."""


class FakeMcpSync(McpSyncProvider):
    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.calls: list[dict[str, Any]] = []
        self.snapshot: dict[str, Any] | None = None
        self.error: Exception | None = None

    def set_snapshot(self, snapshot: dict[str, Any]) -> None:
        self.snapshot, self.error = snapshot, None

    def fail_with(self, error: Exception) -> None:
        self.error = error

    def sync(self, *, provider: str, grant: str, resources: list[dict[str, Any]]) -> dict[str, Any]:
        self.calls.append({"provider": provider, "resources": resources, "grant": "***"})
        if self.error is not None:
            raise self.error
        return dict(self.snapshot or default_snapshot(provider))


def default_snapshot(provider: str) -> dict[str, Any]:
    if provider == c.JIRA:
        return {
            "provider": "jira",
            "sprint_name": "Sprint 4",
            "sprint_start": "2026-12-01T00:00:00Z",
            "sprint_end": "2026-12-15T00:00:00Z",
            "sprint_completion_pct": 40.0,
            "completion_basis": "points",
            "velocity": [{"sprint": "Sprint 2", "points": 20}, {"sprint": "Sprint 3", "points": 22}],
            "open_issues": 7,
            "blockers": [],
            "recent_issues": [],
        }
    return {"provider": "notion", "page_count": 0, "pages_by_status": {}, "milestone_notes": [], "pages": []}


def register_providers() -> None:
    for name, key in (("mcp_jira", c.JIRA), ("mcp_notion", c.NOTION)):
        providers.register(
            name,
            interface=McpSyncProvider,
            real=AiServiceMcpSync,
            fake=lambda key=key: FakeMcpSync(key),  # type: ignore[misc]
            timeout_s=60.0,
        )
