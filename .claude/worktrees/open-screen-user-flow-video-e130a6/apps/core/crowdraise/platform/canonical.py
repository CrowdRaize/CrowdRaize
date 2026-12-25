"""Canonical JSON: the one text form of a JSON value, used wherever a hash must be reproducible."""

import json
from typing import Any


def canonical_json(value: Any) -> str:
    """Sorted keys, compact separators, UTF-8 (not ASCII-escaped): equal data always gives equal text."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
