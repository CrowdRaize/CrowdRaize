"""PII guard shared by the audit log and domain-event payloads (PLAT-F07)."""

import re
from collections.abc import Mapping
from typing import Any

FORBIDDEN_KEYS = frozenset(
    {
        "email",
        "full_name",
        "name",
        "first_name",
        "last_name",
        "phone",
        "address",
        "ssn",
        "ein",
        "tin",
        "id_number",
        "account_number",
        "routing_number",
        "iban",
    }
)
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def assert_no_pii(obj: Any, _path: str = "") -> None:
    """Raise `ValueError("audit data contains personal data at <path>")` for a forbidden key or an email-like string.

    Walks dicts, lists and tuples recursively. Paths look like `after.items[2].email`; the top level is `$`.
    Callers pass ids or hashes instead of personal data.
    """
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            path = f"{_path}.{key}" if _path else str(key)
            if isinstance(key, str) and key.lower() in FORBIDDEN_KEYS:
                raise ValueError(f"audit data contains personal data at {path}")
            assert_no_pii(value, path)
    elif isinstance(obj, list | tuple):
        for index, item in enumerate(obj):
            assert_no_pii(item, f"{_path}[{index}]")
    elif isinstance(obj, str) and _EMAIL.search(obj):
        raise ValueError(f"audit data contains personal data at {_path or '$'}")
