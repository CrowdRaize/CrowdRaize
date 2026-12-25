# ruff: noqa: E501
"""Document template registry and slot validation (PITCH-F04). Templates: `packages/schemas/doc_templates/<kind>.v1.json`;
AI output schemas: `packages/schemas/artifact/<kind>.v1.json`."""

import json
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from jsonschema import Draft202012Validator


@dataclass(frozen=True)
class SlotError:
    path: str
    rule: str
    message: str


def _dir() -> Path:
    return Path(settings.SCHEMAS_DIR)


@cache
def _template_validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads((_dir() / "doc_templates" / "doc_template.schema.json").read_text()))


def validate_template(template: dict[str, Any]) -> None:
    errors = sorted(e.message for e in _template_validator().iter_errors(template))
    if errors:
        raise ImproperlyConfigured(f"Invalid document template {template.get('kind')}: {errors[0]}")


@cache
def load_template(kind: str) -> dict[str, Any]:
    template: dict[str, Any] = json.loads((_dir() / "doc_templates" / f"{kind}.v1.json").read_text())
    validate_template(template)
    return template


def validate_all() -> None:
    for path in sorted((_dir() / "doc_templates").glob("*.v1.json")):
        validate_template(json.loads(path.read_text()))


@cache
def output_schema(kind: str) -> dict[str, Any] | None:
    path = _dir() / "artifact" / f"{kind}.v1.json"
    return json.loads(path.read_text()) if path.is_file() else None


def _words(value: Any) -> int:
    return len(str(value).split())


def _is_gap(value: Any) -> bool:
    return isinstance(value, dict) and value.get("gap") is True


def _check(slot: dict[str, Any], value: Any, path: str, out: list[SlotError]) -> None:
    kind, lim = slot["type"], slot.get("limits", {})
    if _is_gap(value):
        if not (slot.get("allow_gap") or kind == "data_gap"):
            out.append(SlotError(path, "gap_not_allowed", "This slot may not be a data gap."))
        elif not str(value.get("note", "")).strip():
            out.append(SlotError(path, "gap_note", "A data gap needs a note."))
        return
    if kind == "text":
        n = _words(value) if isinstance(value, str) else -1
        if n < 0:
            out.append(SlotError(path, "type", "Expected text."))
        elif n < lim.get("min_words", 0) or n > lim.get("max_words", 10**9):
            out.append(
                SlotError(
                    path, "words", f"Expected {lim.get('min_words', 0)}-{lim.get('max_words', '')} words, got {n}."
                )
            )
    elif kind == "list":
        if not isinstance(value, list):
            out.append(SlotError(path, "type", "Expected a list."))
            return
        n = len(value)
        exact = lim.get("exact_items")
        if (exact is not None and n != exact) or n < lim.get("min_items", 0) or n > lim.get("max_items", 10**9):
            out.append(SlotError(path, "items", f"Wrong number of items ({n})."))
        cap = lim.get("item_max_words")
        for i, item in enumerate(value):
            if lim.get("item_type") == "assumption":
                _check({"type": "assumption"}, item, f"{path}[{i}]", out)
            if cap and isinstance(item, str) and _words(item) > cap:
                out.append(SlotError(f"{path}[{i}]", "words", f"At most {cap} words per item."))
    elif kind == "table":
        if not isinstance(value, list):
            out.append(SlotError(path, "type", "Expected rows."))
            return
        if len(value) < lim.get("min_rows", 0) or len(value) > lim.get("max_rows", 10**9):
            out.append(SlotError(path, "rows", f"Wrong number of rows ({len(value)})."))
        inc = lim.get("increasing_field")
        if inc and value:
            try:
                nums = [float(r[inc]) for r in value]
                if any(b <= a for a, b in zip(nums, nums[1:], strict=False)):
                    out.append(SlotError(path, "order", f"{inc} must be strictly increasing."))
            except (KeyError, TypeError, ValueError):
                out.append(SlotError(path, "order", f"Every row needs a numeric {inc}."))
        cols = lim.get("columns", [])
        cap = lim.get("column_max_words")
        sum_field = lim.get("sum_field")
        if sum_field and value:
            try:
                if sum(Decimal(str(r[sum_field])) for r in value) != Decimal(lim.get("sum_to", "100.00")):
                    out.append(
                        SlotError(path, "sum", f"{sum_field} values must add up to {lim.get('sum_to', '100.00')}.")
                    )
            except (KeyError, TypeError, ArithmeticError):
                out.append(SlotError(path, "sum", f"Every row needs a numeric {sum_field}."))
        for i, row in enumerate(value):
            if not isinstance(row, dict) or any(c not in row for c in cols):
                out.append(SlotError(f"{path}[{i}]", "columns", "A row is missing a column."))
            elif cap:
                out.extend(
                    SlotError(f"{path}[{i}].{c}", "words", f"At most {cap} words.")
                    for c in cols
                    if isinstance(row[c], str) and _words(row[c]) > cap
                )
    elif kind == "score":
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100:
            out.append(SlotError(path, "score", "Expected an integer from 0 to 100."))
    elif kind == "number_with_basis":
        if not (isinstance(value, dict) and "value" in value and str(value.get("basis", "")).strip()):
            out.append(SlotError(path, "basis", "Expected {value, basis}."))
    elif kind == "assumption":
        if not (isinstance(value, dict) and str(value.get("text", "")).strip() and value.get("label") == "Estimate"):
            out.append(SlotError(path, "assumption", 'Expected {text, label: "Estimate"}.'))
    elif kind == "data_gap":
        out.append(SlotError(path, "data_gap", "Expected a data gap."))
    elif kind == "object":
        if not isinstance(value, dict):
            out.append(SlotError(path, "type", "Expected an object."))
            return
        _check_fields(slot.get("fields", {}), value, path, out)


def _check_fields(fields: dict[str, Any], values: dict[str, Any], path: str, out: list[SlotError]) -> None:
    for name, slot in fields.items():
        sub = f"{path}.{name}" if path else name
        if name not in values:
            out.append(SlotError(sub, "missing", "Slot is missing."))
        else:
            _check(slot, values[name], sub, out)


def validate_slots(kind: str, content: dict[str, Any], *, template: dict[str, Any] | None = None) -> list[SlotError]:
    """The AI output against the kind's output schema (when it has one) and the template's word/item limits."""
    template = template or load_template(kind)
    out: list[SlotError] = []
    schema = output_schema(kind)
    if schema is not None:
        out.extend(
            SlotError(".".join(str(p) for p in e.absolute_path) or "$", "schema", e.message[:200])
            for e in Draft202012Validator(schema).iter_errors(content)
        )
        if out:
            return out
    if template.get("container") == "slides":
        by_kind = {s["key"]: s for s in template["sections"]}
        present = {s.get("kind") for s in content.get("slides", [])}
        for section in template["sections"]:
            if section.get("required", True) and not section.get("code_built") and section["key"] not in present:
                out.append(SlotError(f"slides.{section['key']}", "missing", "Required slide is missing."))
        for i, slide in enumerate(content.get("slides", [])):
            section = by_kind.get(slide.get("kind"))
            if section is None or section.get("code_built"):
                out.append(SlotError(f"slides[{i}]", "kind", "Unknown slide kind."))
                continue
            if slide.get("gap") is True:
                if section.get("required", True):
                    out.append(SlotError(f"slides[{i}]", "gap_not_allowed", "This slide may not be a data gap."))
                continue
            _check_fields(
                {n: s for n, s in section["slots"].items() if n in slide or s.get("required", True)},
                slide,
                f"slides[{i}]",
                out,
            )
        return out
    for section in template["sections"]:
        data = content.get(section["key"])
        if data is None:
            if section.get("required", True) and section["slots"]:
                out.append(SlotError(section["key"], "missing", "Section is missing."))
            continue
        if "$" in section["slots"]:
            _check(section["slots"]["$"], data, section["key"], out)
        else:
            _check_fields(section["slots"], data, section["key"], out)
    return out
