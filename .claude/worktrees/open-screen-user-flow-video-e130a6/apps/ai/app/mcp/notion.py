"""Notion normalisation (DASH-F04 rule 8, DASH-A14): status counts, milestone notes and recent pages."""

from typing import Any

from app.mcp import tool_map as tm
from app.mcp.client import McpClient
from app.mcp.text import clean, iso

MAX_PAGES = 200


def _title(page: dict[str, Any]) -> str:
    for prop in (page.get("properties") or {}).values():
        if isinstance(prop, dict) and prop.get("type") == "title":
            return clean("".join(t.get("plain_text", "") for t in prop.get("title", [])), 200) or "Untitled"
    return clean(page.get("title"), 200) or "Untitled"


def _status(page: dict[str, Any]) -> str | None:
    prop = (page.get("properties") or {}).get(tm.STATUS_PROPERTY) or {}
    value = prop.get(prop.get("type", "")) or {}
    name = value.get("name") if isinstance(value, dict) else None
    return clean(name, 60) or None


def _is_milestone(page: dict[str, Any]) -> bool:
    prop = (page.get("properties") or {}).get(tm.MILESTONE_PROPERTY)
    if not isinstance(prop, dict):
        return False
    kind = prop.get("type")
    value = prop.get(kind or "")
    if kind == "checkbox":
        return value is True
    if kind == "select":
        return bool(value and value.get("name"))
    if kind in ("rich_text", "title"):
        return any(t.get("plain_text", "").strip() for t in value or [])
    return False


def _results(data: Any) -> list[dict[str, Any]]:
    items = data.get("results") if isinstance(data, dict) else None
    return [p for p in items if isinstance(p, dict)] if isinstance(items, list) else []


async def sync(client: McpClient, resources: list[dict[str, Any]]) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    for resource in resources:
        data = await client.call(tm.NOTION_FETCH_TOOL, {"id": resource["id"]})
        found = _results(data) or ([data] if isinstance(data, dict) and data.get("object") == "page" else [])
        pages.extend(found)
        if len(pages) >= MAX_PAGES:
            break
    pages = pages[:MAX_PAGES]
    by_status: dict[str, int] = {}
    for page in pages:
        name = _status(page) or tm.NO_STATUS
        by_status[name] = by_status.get(name, 0) + 1
    newest = sorted(pages, key=lambda p: str(p.get("last_edited_time", "")), reverse=True)
    notes = [
        {
            "title": _title(p),
            "status": _status(p),
            "updated_at": iso(p.get("last_edited_time")) or "1970-01-01T00:00:00Z",
        }
        for p in newest
        if _is_milestone(p)
    ][:10]
    return {
        "provider": "notion",
        "page_count": len(pages),
        "pages_by_status": by_status,
        "milestone_notes": notes,
        "pages": [
            {
                "id": clean(p.get("id"), 80),
                "title": _title(p),
                "status": _status(p),
                "updated_at": iso(p.get("last_edited_time")) or "1970-01-01T00:00:00Z",
            }
            for p in newest[:50]
        ],
    }
