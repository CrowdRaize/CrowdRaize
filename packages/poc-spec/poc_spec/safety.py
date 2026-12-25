"""Safety checks for PoC specs: strings, SVG sanitizer, URLs, JSONLogic, banned content, size, forbidden keys."""

from __future__ import annotations

import functools
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import defusedxml.ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

from poc_spec.errors import SpecError, json_pointer
from poc_spec.jsonlogic import check_expression

MAX_SPEC_BYTES = 600 * 1024
MAX_STRING_LENGTH = 2000
MAX_SVG_LENGTH = 20000
MAX_ERRORS = 50

DEFAULT_IMAGE_HOST_ALLOWLIST = "images.unsplash.com,images.pexels.com"

FORBIDDEN_KEYS: frozenset[str] = frozenset({"password", "secret", "token"})

_SVG_NS = "{http://www.w3.org/2000/svg}"

_ALLOWED_SVG_TAGS: frozenset[str] = frozenset(
    {
        "svg",
        "g",
        "path",
        "circle",
        "rect",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "text",
        "defs",
        "linearGradient",
        "radialGradient",
        "stop",
        "title",
    }
)

_ALLOWED_SVG_ATTRS: frozenset[str] = frozenset(
    {
        "fill",
        "stroke",
        "stroke-width",
        "viewBox",
        "xmlns",
        "id",
        "transform",
        "offset",
        "stop-color",
        "font-size",
        "text-anchor",
        "x",
        "y",
        "d",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "width",
        "height",
        "points",
        "x1",
        "x2",
        "y1",
        "y2",
        "opacity",
    }
)

_DANGEROUS_SCHEME_RE = re.compile(r"(?:javascript|data|vbscript)\s*:", re.IGNORECASE)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]")
_URL_RE = re.compile(r"(?:https?://|//|\bwww\.)", re.IGNORECASE)
_FILE_REF_RE = re.compile(r"^file:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_SVG_FILL_URL_RE = re.compile(r"^url\(#([A-Za-z_][A-Za-z0-9_.-]*)\)$")

_BANNED_TERMS_PATH = Path(__file__).resolve().parent / "data" / "banned_terms.txt"

ContentCheckFn = Callable[[str], bool]
_content_checks: list[ContentCheckFn] = []


def register_content_check(fn: ContentCheckFn) -> None:
    """Register an additional content moderation predicate (returns True on violation)."""
    _content_checks.append(fn)


def clear_content_checks() -> None:
    """Clear registered content checks (for test isolation)."""
    _content_checks.clear()


def get_image_host_allowlist() -> frozenset[str]:
    """Return allowed HTTPS hostnames for PoC image URLs from POC_IMAGE_HOST_ALLOWLIST."""
    raw = os.environ.get("POC_IMAGE_HOST_ALLOWLIST", DEFAULT_IMAGE_HOST_ALLOWLIST)
    return frozenset(h.strip().lower() for h in raw.split(",") if h.strip())


@functools.lru_cache(maxsize=1)
def _banned_terms_regex() -> re.Pattern[str] | None:
    if not _BANNED_TERMS_PATH.exists():
        return None
    terms: list[str] = []
    for line in _BANNED_TERMS_PATH.read_text(encoding="utf-8").splitlines():
        cleaned = line.strip()
        if cleaned and not cleaned.startswith("#"):
            terms.append(re.escape(cleaned))
    if not terms:
        return None
    # Sort longest-first so multi-word phrases match cleanly.
    terms.sort(key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(terms) + r")\b", re.IGNORECASE)


def _has_banned_content(text: str) -> bool:
    pattern = _banned_terms_regex()
    if pattern is not None and pattern.search(text) is not None:
        return True
    return any(fn(text) for fn in _content_checks)


def _strip_svg_ns(tag: str) -> str | None:
    if tag.startswith(_SVG_NS):
        return tag[len(_SVG_NS) :]
    if tag.startswith("{"):
        return None
    return tag


def sanitize_svg(svg: str) -> str:
    """Validate an SVG string against a strict element/attribute allow-list using defusedxml.

    Returns the SVG string if safe; raises ValueError if unsafe or malformed.
    """
    if not isinstance(svg, str) or not svg.strip():
        raise ValueError("SVG must be a non-empty string.")
    if len(svg) > MAX_SVG_LENGTH:
        raise ValueError(f"SVG exceeds maximum length of {MAX_SVG_LENGTH} characters.")
    if _CONTROL_CHAR_RE.search(svg):
        raise ValueError("SVG contains disallowed control characters.")

    try:
        root = DefusedET.fromstring(svg)
    except (DefusedXmlException, Exception) as exc:
        raise ValueError(f"Invalid or unsafe SVG XML: {exc}") from None

    root_tag = _strip_svg_ns(root.tag)
    if root_tag != "svg":
        raise ValueError("SVG root element must be <svg>.")

    declared_ids: set[str] = set()
    for elem in root.iter():
        elem_id = elem.attrib.get("id")
        if elem_id:
            declared_ids.add(elem_id)

    for elem in root.iter():
        local_tag = _strip_svg_ns(elem.tag)
        if local_tag is None or local_tag not in _ALLOWED_SVG_TAGS:
            raise ValueError(f"Disallowed SVG element: {elem.tag!r}.")

        for attr_name, attr_val in elem.attrib.items():
            if attr_name.startswith("{") or ":" in attr_name:
                raise ValueError(f"Disallowed namespaced SVG attribute: {attr_name!r}.")
            lower_attr = attr_name.lower()
            if lower_attr.startswith("on") or lower_attr in ("href", "style"):
                raise ValueError(f"Disallowed SVG attribute: {attr_name!r}.")
            if attr_name not in _ALLOWED_SVG_ATTRS:
                raise ValueError(f"Disallowed SVG attribute: {attr_name!r}.")
            if _DANGEROUS_SCHEME_RE.search(attr_val):
                raise ValueError(f"Disallowed scheme in SVG attribute {attr_name!r}.")
            if "url(" in attr_val.lower():
                if attr_name != "fill":
                    raise ValueError(f"Disallowed url() reference in SVG attribute {attr_name!r}.")
                m = _SVG_FILL_URL_RE.match(attr_val.strip())
                if not m or m.group(1) not in declared_ids:
                    raise ValueError("SVG fill url() must reference an id declared in the same document.")

    return svg


def _is_valid_image_url(value: str, allowlist: frozenset[str]) -> bool:
    if _FILE_REF_RE.match(value):
        return True
    parsed = urlsplit(value)
    if parsed.scheme != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").lower()
    if not host or host not in allowlist:
        return False
    return bool(parsed.path and parsed.path != "/")


def _collect_image_field_keys(spec: dict[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    entities = spec.get("entities")
    if not isinstance(entities, list):
        return result
    for ent in entities:
        if not isinstance(ent, dict):
            continue
        ent_key = ent.get("key")
        fields = ent.get("fields")
        if not isinstance(ent_key, str) or not isinstance(fields, list):
            continue
        img_fields: set[str] = set()
        for f in fields:
            if isinstance(f, dict) and f.get("type") == "image" and isinstance(f.get("key"), str):
                img_fields.add(f["key"])
        if img_fields:
            result[ent_key] = img_fields
    return result


def _check_plain_string(
    value: str, path: str, *, is_image_url: bool, allowlist: frozenset[str], errors: list[SpecError]
) -> None:
    if len(value) > MAX_STRING_LENGTH:
        errors.append(
            SpecError(
                code="safety_string",
                path=path,
                message=f"String exceeds maximum length of {MAX_STRING_LENGTH} characters.",
            )
        )
    if "<" in value or ">" in value:
        errors.append(
            SpecError(
                code="safety_string",
                path=path,
                message="String must not contain '<' or '>' characters.",
            )
        )
    if _DANGEROUS_SCHEME_RE.search(value):
        errors.append(
            SpecError(
                code="safety_string",
                path=path,
                message="String contains a disallowed URI scheme.",
            )
        )
    if _CONTROL_CHAR_RE.search(value):
        errors.append(
            SpecError(
                code="safety_string",
                path=path,
                message="String contains disallowed control characters.",
            )
        )

    if is_image_url:
        if not _is_valid_image_url(value, allowlist):
            errors.append(
                SpecError(
                    code="safety_image_url",
                    path=path,
                    message="Image URL must be an allow-listed https URL or a file:<uuid> reference.",
                )
            )
    else:
        if _URL_RE.search(value):
            errors.append(
                SpecError(
                    code="safety_url",
                    path=path,
                    message="External URLs are not allowed in this field.",
                )
            )

    if _has_banned_content(value):
        errors.append(
            SpecError(
                code="safety_banned_content",
                path=path,
                message="String contains disallowed content.",
            )
        )


def _check_flow_jsonlogic(spec: dict[str, Any], errors: list[SpecError]) -> None:
    flows = spec.get("flows")
    if not isinstance(flows, list):
        return
    for fi, flow in enumerate(flows):
        if not isinstance(flow, dict):
            continue
        steps = flow.get("steps")
        if not isinstance(steps, list):
            continue
        for si, step in enumerate(steps):
            if not isinstance(step, dict):
                continue
            step_type = step.get("type")
            if step_type in ("create_record", "update_record"):
                values = step.get("values")
                if isinstance(values, dict):
                    for k, v in values.items():
                        if isinstance(v, dict) and "expr" in v:
                            expr_path = json_pointer(["flows", fi, "steps", si, "values", k, "expr"])
                            errors.extend(check_expression(v["expr"], expr_path))
            elif step_type == "simulate_payment":
                amount = step.get("amount")
                if isinstance(amount, dict) and "expr" in amount:
                    expr_path = json_pointer(["flows", fi, "steps", si, "amount", "expr"])
                    errors.extend(check_expression(amount["expr"], expr_path))
            elif step_type == "compute" and "expr" in step:
                expr_path = json_pointer(["flows", fi, "steps", si, "expr"])
                errors.extend(check_expression(step["expr"], expr_path))


def check(spec: object) -> list[SpecError]:
    """Run all safety checks on a candidate PoC spec."""
    if not isinstance(spec, dict):
        return []

    errors: list[SpecError] = []

    # 1. Serialised size limit (<= 600 KB)
    try:
        encoded = json.dumps(spec, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError):
        return []
    if len(encoded) > MAX_SPEC_BYTES:
        errors.append(
            SpecError(
                code="safety_size",
                path="",
                message=f"Serialized PoC spec exceeds {MAX_SPEC_BYTES // 1024} KB limit.",
            )
        )
        return errors

    allowlist = get_image_host_allowlist()
    image_fields_by_entity = _collect_image_field_keys(spec)

    # 2. Walk the entire spec tree for forbidden keys, strings, SVG, and URLs
    def walk(node: Any, path_parts: list[str | int]) -> None:
        if len(errors) >= MAX_ERRORS:
            return

        if isinstance(node, dict):
            for k, v in node.items():
                if len(errors) >= MAX_ERRORS:
                    return
                next_path = [*path_parts, k]
                if isinstance(k, str) and k.lower() in FORBIDDEN_KEYS:
                    errors.append(
                        SpecError(
                            code="safety_forbidden_key",
                            path=json_pointer(next_path),
                            message=f"Forbidden key '{k}' is not allowed in a PoC spec.",
                        )
                    )
                # Special case: branding.logo.svg
                if path_parts == ["branding", "logo"] and k == "svg" and isinstance(v, str):
                    try:
                        sanitize_svg(v)
                    except ValueError as exc:
                        errors.append(
                            SpecError(
                                code="safety_svg",
                                path=json_pointer(next_path),
                                message=str(exc),
                            )
                        )
                    else:
                        # Check text nodes inside valid SVG for banned content
                        root = DefusedET.fromstring(v)
                        svg_text = " ".join(t.strip() for t in root.itertext() if t and t.strip())
                        if svg_text and _has_banned_content(svg_text):
                            errors.append(
                                SpecError(
                                    code="safety_banned_content",
                                    path=json_pointer(next_path),
                                    message="String contains disallowed content.",
                                )
                            )
                    continue

                walk(v, next_path)
            return

        if isinstance(node, list):
            for idx, item in enumerate(node):
                if len(errors) >= MAX_ERRORS:
                    return
                walk(item, [*path_parts, idx])
            return

        if isinstance(node, str):
            is_image_url = False
            # pages[i].blocks[j].src (when block type is image)
            if (
                len(path_parts) == 5
                and path_parts[0] == "pages"
                and path_parts[2] == "blocks"
                and path_parts[4] == "src"
            ):
                is_image_url = True
            # sample_data[entity][i][field] where field is image-typed
            elif (
                len(path_parts) == 4
                and path_parts[0] == "sample_data"
                and isinstance(path_parts[1], str)
                and isinstance(path_parts[3], str)
                and path_parts[3] in image_fields_by_entity.get(path_parts[1], set())
            ):
                is_image_url = True

            _check_plain_string(
                node,
                json_pointer(path_parts),
                is_image_url=is_image_url,
                allowlist=allowlist,
                errors=errors,
            )

    walk(spec, [])

    # 3. JSONLogic expression checks
    if len(errors) < MAX_ERRORS:
        _check_flow_jsonlogic(spec, errors)

    return errors[:MAX_ERRORS]
