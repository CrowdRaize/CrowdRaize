"""Core-side validation and cleaning of AI-service snapshots (untrusted Jira/Notion text)."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jsonschema
from django.conf import settings

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACE = re.compile(r"\s+")
_HOSTS = ("atlassian.net", "notion.so")


@lru_cache(maxsize=1)
def _schema() -> dict[str, Any]:
    return dict(json.loads(Path(str(settings.SCHEMAS_DIR), "mcp_snapshot.v1.json").read_text()))


def clean_text(value: str, limit: int) -> str:
    return _SPACE.sub(" ", _CONTROL.sub("", value)).strip()[:limit]


def _url(value: str | None) -> str | None:
    if not value:
        return None
    parsed = urlparse(value)
    host = parsed.hostname or ""
    ok = parsed.scheme == "https" and any(host == h or host.endswith("." + h) for h in _HOSTS)
    return value if ok else None


def _walk(obj: Any) -> Any:
    if isinstance(obj, str):
        return clean_text(obj, 500)
    if isinstance(obj, list):
        return [_walk(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _walk(v) for k, v in obj.items()}
    return obj


def validate_and_clean(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Raises `jsonschema.ValidationError` when the snapshot does not match the contract."""
    jsonschema.validate(snapshot, _schema(), format_checker=jsonschema.FormatChecker())
    cleaned = _walk(snapshot)
    for issue in cleaned.get("recent_issues", []):
        issue["url"] = _url(issue.get("url"))
    return dict(cleaned)


def split(snapshot: dict[str, Any]) -> tuple[list[Any], dict[str, Any]]:
    """(items, metrics) as stored."""
    if snapshot["provider"] == "jira":
        metrics = {k: v for k, v in snapshot.items() if k not in ("provider", "recent_issues")}
        return list(snapshot["recent_issues"]), metrics
    metrics = {k: snapshot[k] for k in ("page_count", "pages_by_status", "milestone_notes")}
    return list(snapshot["pages"]), metrics


def content_hash(items: list[Any], metrics: dict[str, Any]) -> str:
    canonical = json.dumps({"items": items, "metrics": metrics}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
