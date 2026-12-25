"""Untrusted text handling: strip control characters, collapse whitespace, cap length. Never interpret content."""

import re
from datetime import UTC, datetime
from typing import Any

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACE = re.compile(r"\s+")


def clean(value: Any, limit: int) -> str:
    return _SPACE.sub(" ", _CONTROL.sub("", str(value or ""))).strip()[:limit]


def iso(value: Any) -> str | None:
    """Normalise a provider timestamp to `YYYY-MM-DDTHH:MM:SSZ`; None when it cannot be read."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
