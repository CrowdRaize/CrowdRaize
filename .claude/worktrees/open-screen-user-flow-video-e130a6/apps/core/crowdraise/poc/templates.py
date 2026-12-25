"""Product-type template selection, lookup, and seeding (POC-F02).

Sync note: template files (`crowdraise/poc/templates/*.json`) and example files
(`crowdraise/poc/examples/`) are plain data in the repository. Changing a template's content
requires bumping its `version` integer so `poc_seed_templates` creates a new version row and
deactivates older rows for that key.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.db import transaction

from crowdraise.platform.errors import DomainError
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.models import PocTemplate, TemplateKey

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

KEYWORD_GROUPS: tuple[tuple[TemplateKey, tuple[str, ...]], ...] = (
    (
        TemplateKey.FINTECH_WALLET,
        ("fintech", "payment", "wallet", "remittance", "lending", "neobank", "banking"),
    ),
    (
        TemplateKey.HEALTHTECH_APPOINTMENT,
        ("health", "clinic", "doctor", "patient", "telemedicine", "medical", "wellness"),
    ),
    (
        TemplateKey.EDTECH_COURSE,
        ("education", "edtech", "course", "learning", "tutor", "school", "training"),
    ),
    (
        TemplateKey.LOGISTICS_TRACKING,
        ("logistics", "shipping", "freight", "delivery", "fleet", "supply chain", "courier"),
    ),
    (
        TemplateKey.BOOKING,
        ("booking", "reservation", "appointment", "scheduling", "rental", "travel", "events"),
    ),
    (
        TemplateKey.ECOMMERCE,
        ("e-commerce", "ecommerce", "retail", "shop", "store", "d2c", "fashion"),
    ),
    (
        TemplateKey.MARKETPLACE,
        ("marketplace", "two-sided", "platform connecting", "listings", "gig", "peer-to-peer"),
    ),
    (
        TemplateKey.COMMUNITY,
        ("community", "social", "forum", "network", "creator", "membership"),
    ),
    (
        TemplateKey.SAAS_DASHBOARD,
        (
            "saas",
            "software",
            "analytics",
            "dashboard",
            "b2b",
            "subscription",
            "workflow",
            "automation",
            "inventory",
            "stock",
        ),
    ),
)


def _flatten_text(value: Any) -> list[str]:
    """Collect string leaves from nested project_context fields (dicts, lists, or plain strings)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        parts: list[str] = []
        for item in value.values():
            parts.extend(_flatten_text(item))
        return parts
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            parts.extend(_flatten_text(item))
        return parts
    return []


def pick(context: dict[str, Any] | None) -> str:
    """Pick a template key from `project_context.v1` content using deterministic keyword matching."""
    if not isinstance(context, dict):
        return TemplateKey.GENERIC

    chunks: list[str] = []
    # Support both `context["identity"]["industry"]` (project_context.v1) and top-level `context["industry"]`.
    identity = context.get("identity")
    if isinstance(identity, dict) and isinstance(identity.get("industry"), str):
        chunks.append(identity["industry"])
    if isinstance(context.get("industry"), str):
        chunks.append(context["industry"])

    # Revenue model (may be a dict with `streams` in project_context.v1 or a plain string).
    if "revenue_model" in context:
        chunks.extend(_flatten_text(context["revenue_model"]))

    # Solution text (may be a dict with `description`, `key_features`, `differentiation` or a plain string).
    if "solution" in context:
        chunks.extend(_flatten_text(context["solution"]))

    haystack = " ".join(chunks).lower()
    # Most distinct keyword hits wins; ties keep the table order. First-match let the industry word alone decide,
    # so a "healthtech" pharmacy-inventory SaaS got the patient appointment template.
    best_key, best_hits = TemplateKey.GENERIC, 0
    for template_key, keywords in KEYWORD_GROUPS:
        hits = sum(1 for kw in keywords if kw in haystack)
        if hits > best_hits:
            best_key, best_hits = template_key, hits
    return best_key


def get(key: str) -> PocTemplate:
    """Return the active PocTemplate for `key`, or raise 404 `template_not_found`."""
    row = PocTemplate.objects.filter(key=key, active=True).order_by("-version").first()
    if row is None:
        raise DomainError("template_not_found", f"PoC template '{key}' was not found.", 404)
    return row


def load_template_files(directory: Path | None = None) -> list[dict[str, Any]]:
    """Read and validate all template JSON files from disk."""
    target_dir = directory or TEMPLATES_DIR
    files = sorted(target_dir.glob("*.json"))
    valid_keys = set(TemplateKey.values)
    loaded: list[dict[str, Any]] = []
    for file_path in files:
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Template file {file_path} must contain a JSON object.")
        key = data.get("key")
        if key not in valid_keys:
            raise ValueError(f"Template file {file_path} has unknown key {key!r}.")
        version = data.get("version")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(f"Template file {file_path} must declare a positive integer version.")
        default_spec = data.get("default_spec")
        errors = poc_spec.validate(default_spec)
        if errors:
            first = errors[0]
            raise ValueError(
                f"Template file {file_path} failed poc_spec validation at '{first.path}' "
                f"({first.code}): {first.message}"
            )
        pages = default_spec.get("pages", []) if isinstance(default_spec, dict) else []
        entities = default_spec.get("entities", []) if isinstance(default_spec, dict) else []
        flows = default_spec.get("flows", []) if isinstance(default_spec, dict) else []
        sample_data = default_spec.get("sample_data", {}) if isinstance(default_spec, dict) else {}
        if len(pages) < 3 or len(entities) < 1 or len(flows) < 1:
            raise ValueError(f"Template file {file_path} must have >=3 pages, >=1 entity, and >=1 flow.")
        if not any(isinstance(sample_data.get(e["key"]), list) and sample_data.get(e["key"]) for e in entities):
            raise ValueError(f"Template file {file_path} must include sample_data for at least one entity.")
        loaded.append(data)
    return loaded


def seed_templates(directory: Path | None = None) -> tuple[int, int]:
    """Validate and idempotently upsert all template JSON files by `(key, version)`.

    Returns `(created_count, changed_count)`. When a file for `key` introduces a higher `version`,
    the new row is created active and older rows for `key` are set `active=False`.
    """
    records = load_template_files(directory)
    created_count = 0
    changed_count = 0

    # Group by key to determine the highest version present in files per key.
    highest_by_key: dict[str, int] = {}
    for item in records:
        k = str(item["key"])
        v = int(item["version"])
        highest_by_key[k] = max(highest_by_key.get(k, 0), v)

    with transaction.atomic():
        for item in records:
            key = str(item["key"])
            version = int(item["version"])
            max_db_version = (
                PocTemplate.objects.filter(key=key).order_by("-version").values_list("version", flat=True).first()
            )
            effective_max = max(highest_by_key[key], max_db_version or 0)
            should_be_active = version == effective_max

            desired_fields: dict[str, Any] = {
                "product_type": str(item["product_type"]),
                "default_spec": item["default_spec"],
                "required_pages": item["required_pages"],
                "required_flows": item["required_flows"],
                "min_records": item["min_records"],
                "required_personas": item["required_personas"],
                "active": should_be_active,
            }

            existing = PocTemplate.objects.filter(key=key, version=version).first()
            if existing is None:
                PocTemplate.objects.create(key=key, version=version, **desired_fields)
                created_count += 1
            else:
                updates: list[str] = []
                for field_name, desired_val in desired_fields.items():
                    if getattr(existing, field_name) != desired_val:
                        setattr(existing, field_name, desired_val)
                        updates.append(field_name)
                if updates:
                    existing.save(update_fields=[*updates, "updated_at"])
                    changed_count += 1

            if should_be_active:
                deactivated = (
                    PocTemplate.objects.filter(key=key, active=True).exclude(version=version).update(active=False)
                )
                changed_count += deactivated

    return created_count, changed_count
