"""Jira normalisation (DASH-F04 rule 8): the active sprint, velocity, open issues, blockers and recent issues."""

from typing import Any
from urllib.parse import urlparse

from app.mcp import tool_map as tm
from app.mcp.client import McpClient
from app.mcp.text import clean, iso

PAGE = 100


def _fields(issue: dict[str, Any]) -> dict[str, Any]:
    fields = issue.get("fields")
    return fields if isinstance(fields, dict) else {}


def _done(issue: dict[str, Any]) -> bool:
    status = _fields(issue).get("status") or {}
    return str((status.get("statusCategory") or {}).get("key", "")).lower() == tm.DONE_CATEGORY


def _points(issue: dict[str, Any]) -> float:
    value = _fields(issue).get(tm.STORY_POINTS_FIELD)
    return float(value) if isinstance(value, (int, float)) else 0.0


def _sprints(issue: dict[str, Any]) -> list[dict[str, Any]]:
    value = _fields(issue).get(tm.SPRINT_FIELD)
    return [s for s in value if isinstance(s, dict)] if isinstance(value, list) else []


def _is_blocker(issue: dict[str, Any]) -> bool:
    f = _fields(issue)
    labels = {str(label).lower() for label in f.get("labels") or []}
    priority = str((f.get("priority") or {}).get("name", "")).lower()
    return bool(labels & tm.BLOCKER_LABELS) or priority == tm.BLOCKER_PRIORITY or bool(f.get(tm.FLAGGED_FIELD))


def _issues(result: Any) -> list[dict[str, Any]]:
    items = result.get("issues") if isinstance(result, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _site_host(url: str) -> str:
    return urlparse(url).hostname or ""


async def _search(client: McpClient, jql: str, fields: list[str], limit: int = PAGE) -> list[dict[str, Any]]:
    return _issues(await client.call(tm.JIRA_SEARCH_TOOL, {"jql": jql, "fields": fields, "maxResults": limit}))


async def sync(
    client: McpClient, account_ref: str, resources: list[dict[str, Any]], site_url: str = ""
) -> dict[str, Any]:
    keys = ", ".join(f'"{r["id"]}"' for r in resources if r.get("type") == "project" and str(r["id"]).isalnum()) or '""'
    scope = f"project in ({keys})"
    base = ["summary", "status", "assignee", "updated", "labels", "priority", tm.STORY_POINTS_FIELD, tm.SPRINT_FIELD]
    active = await _search(client, f"{scope} AND sprint in openSprints()", base)
    closed = await _search(client, f"{scope} AND sprint in closedSprints()", base, 500)
    open_issues = await _search(client, f"{scope} AND statusCategory != Done", [*base, tm.FLAGGED_FIELD])
    recent = await _search(client, f"{scope} ORDER BY updated DESC", base, 10)

    sprint: dict[str, Any] | None = None
    for issue in active:
        for s in _sprints(issue):
            if str(s.get("state", "")).lower() == "active" and (
                sprint is None or str(s.get("startDate")) > str(sprint.get("startDate"))
            ):
                sprint = s
    completion: float | None = None
    basis: str | None = None
    if sprint is not None:
        members = [i for i in active if any(s.get("id") == sprint.get("id") for s in _sprints(i))]
        total_points = sum(_points(i) for i in members)
        if total_points > 0:
            completion, basis = sum(_points(i) for i in members if _done(i)) / total_points * 100, "points"
        elif members:
            completion, basis = sum(1 for i in members if _done(i)) / len(members) * 100, "issues"

    by_sprint: dict[str, tuple[str, float]] = {}
    for issue in closed:
        if not _done(issue):
            continue
        for s in _sprints(issue):
            if str(s.get("state", "")).lower() != "closed":
                continue
            ended, points = by_sprint.get(str(s.get("name")), ("", 0.0))
            by_sprint[str(s.get("name"))] = (max(ended, str(s.get("endDate", ""))), points + _points(issue))
    velocity = [
        {"sprint": clean(name, 60), "points": round(points, 1)}
        for name, (_ended, points) in sorted(by_sprint.items(), key=lambda kv: kv[1][0])
    ][-8:]

    host = _site_host(site_url)

    def recent_item(issue: dict[str, Any]) -> dict[str, Any]:
        f = _fields(issue)
        key = clean(issue.get("key"), 40)
        return {
            "key": key,
            "summary": clean(f.get("summary"), 200),
            "status": clean((f.get("status") or {}).get("name"), 60),
            "assignee_name": clean((f.get("assignee") or {}).get("displayName"), 80) or None,
            "updated_at": iso(f.get("updated")) or "1970-01-01T00:00:00Z",
            "url": f"https://{host}/browse/{key}" if host and key else None,
        }

    return {
        "provider": "jira",
        "sprint_name": clean(sprint.get("name"), 120) if sprint else None,
        "sprint_start": iso(sprint.get("startDate")) if sprint else None,
        "sprint_end": iso(sprint.get("endDate")) if sprint else None,
        "sprint_completion_pct": round(completion, 1) if completion is not None else None,
        "completion_basis": basis,
        "velocity": velocity,
        "open_issues": len(open_issues),
        "blockers": [
            {"key": clean(i.get("key"), 40), "summary": clean(_fields(i).get("summary"), 200)}
            for i in open_issues
            if _is_blocker(i)
        ][:10],
        "recent_issues": [recent_item(i) for i in recent[:10]],
    }
