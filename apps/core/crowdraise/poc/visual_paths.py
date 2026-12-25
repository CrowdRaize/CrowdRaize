"""Allow-listed JSON Patch (RFC 6902) paths for visual edits (POC-F08)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from crowdraise.poc.models import PocTemplate


@dataclass(frozen=True)
class PathRule:
    ops: frozenset[str]
    pattern: re.Pattern[str]
    from_pattern: re.Pattern[str] | None = None


@dataclass(frozen=True)
class Violation:
    path: str
    reason: str


_PAGE_INDEX_RE = re.compile(r"^/pages/\d+$")
_SAMPLE_REMOVE_ENTITY_RE = re.compile(r"^/sample_data/([a-z][a-z0-9_]{1,31})/\d+$")

ALLOWED_RULES: tuple[PathRule, ...] = (
    # Product name, tagline, tone, font
    PathRule(frozenset({"replace"}), re.compile(r"^/branding/(product_name|tagline|tone|font)$")),
    # Colours
    PathRule(frozenset({"replace"}), re.compile(r"^/branding/colors/(primary|secondary|background|text)$")),
    # Logo
    PathRule(frozenset({"replace"}), re.compile(r"^/branding/logo$")),
    # Page text
    PathRule(frozenset({"replace"}), re.compile(r"^/pages/\d+/title$")),
    PathRule(frozenset({"replace"}), re.compile(r"^/pages/\d+/blocks/\d+/(text|label|alt|title|value)$")),
    PathRule(frozenset({"replace"}), re.compile(r"^/pages/\d+/blocks/\d+/items/\d+/(title|text|label|value)$")),
    PathRule(frozenset({"replace"}), re.compile(r"^/pages/\d+/widgets/\d+/title$")),
    # Page visibility and order
    PathRule(frozenset({"replace"}), re.compile(r"^/pages/\d+/nav/(show|order)$")),
    PathRule(frozenset({"move"}), _PAGE_INDEX_RE, from_pattern=_PAGE_INDEX_RE),
    # Entity and field labels
    PathRule(frozenset({"replace"}), re.compile(r"^/entities/\d+/label$")),
    PathRule(frozenset({"replace"}), re.compile(r"^/entities/\d+/fields/\d+/(label|hidden|required)$")),
    # Persona display
    PathRule(frozenset({"replace"}), re.compile(r"^/personas/\d+/(name|role_label|avatar_color)$")),
    # Sample data
    PathRule(
        frozenset({"replace", "add", "remove"}),
        re.compile(r"^/sample_data/[a-z][a-z0-9_]{1,31}/\d+(/[a-z][a-z0-9_]{1,31})?$"),
    ),
    PathRule(
        frozenset({"add"}),
        re.compile(r"^/sample_data/[a-z][a-z0-9_]{1,31}/-$"),
    ),
)

ALLOWED_OPS: frozenset[str] = frozenset({"add", "remove", "replace", "move"})


def _op_is_allowed(op: str, path: str, from_path: str | None) -> bool:
    if op not in ALLOWED_OPS:
        return False
    for rule in ALLOWED_RULES:
        if op not in rule.ops:
            continue
        if not rule.pattern.fullmatch(path):
            continue
        if rule.from_pattern is not None:
            if not isinstance(from_path, str) or not rule.from_pattern.fullmatch(from_path):
                continue
        return True
    return False


def check_patch(
    patch: list[dict[str, Any]],
    spec: dict[str, Any],
    template: PocTemplate | None = None,
) -> list[Violation]:
    """Validate every operation in a visual edit JSON Patch against the allow-list."""
    violations: list[Violation] = []
    for item in patch:
        if not isinstance(item, dict):
            violations.append(Violation(path="", reason="not_allowed"))
            continue
        op = str(item.get("op", ""))
        path = str(item.get("path", ""))
        from_path = item.get("from")
        if not _op_is_allowed(op, path, from_path if isinstance(from_path, str) else None):
            violations.append(Violation(path=path or str(from_path or ""), reason="path_not_allowed"))
    return violations


def check_min_records_after_apply(
    patch: list[dict[str, Any]],
    patched_spec: dict[str, Any],
    template: PocTemplate | None,
) -> list[Violation]:
    """Ensure sample-data record removals never drop an entity below its template `min_records`."""
    if template is None or not isinstance(template.min_records, dict):
        return []
    removed_entities: dict[str, str] = {}
    for item in patch:
        if not isinstance(item, dict) or item.get("op") != "remove":
            continue
        path = str(item.get("path", ""))
        m = _SAMPLE_REMOVE_ENTITY_RE.fullmatch(path)
        if m:
            removed_entities.setdefault(m.group(1), path)

    violations: list[Violation] = []
    sample_data = patched_spec.get("sample_data") if isinstance(patched_spec, dict) else {}
    for ent_key, offending_path in removed_entities.items():
        min_req = template.min_records.get(ent_key)
        if isinstance(min_req, int):
            current_records = sample_data.get(ent_key, []) if isinstance(sample_data, dict) else []
            if len(current_records) < min_req:
                violations.append(Violation(path=offending_path, reason="below_min_records"))
    return violations
