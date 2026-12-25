"""MATCH-F05 search document sync and rebuild for StartupSearchDoc."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

from django.contrib.postgres.search import SearchVector
from django.db.models import Value

from crowdraise.startups.models import ModerationState, Startup, StartupStatus

from .models import StartupSearchDoc


def industry_label(industry: str) -> str:
    label = industry.replace("_", " ")
    if industry == "ai_ml":
        label = f"{label} artificial intelligence machine learning"
    return label


def source_hash_for(startup: Startup) -> str:
    payload = {
        "name": startup.name,
        "tagline": startup.tagline or "",
        "industry": startup.industry,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def sync(startup_id: UUID | str) -> bool:
    """Idempotently sync StartupSearchDoc for `startup_id`. Returns True if written."""
    startup = Startup.objects.filter(pk=startup_id).first()
    if startup is None:
        return False
    s_hash = source_hash_for(startup)
    existing = StartupSearchDoc.objects.filter(startup=startup).values_list("source_hash", flat=True).first()
    if existing == s_hash:
        return False

    vector = (
        SearchVector(Value(startup.name), weight="A", config="english")
        + SearchVector(Value(startup.tagline or ""), weight="B", config="english")
        + SearchVector(Value(industry_label(startup.industry)), weight="C", config="english")
    )
    StartupSearchDoc.objects.update_or_create(
        startup=startup,
        defaults={"search_vector": vector, "source_hash": s_hash},
    )
    return True


def sync_missing(*, limit: int = 1000) -> int:
    """Sync StartupSearchDoc for published visible startups that lack a doc."""
    missing_ids = list(
        Startup.objects.filter(
            status=StartupStatus.PUBLISHED,
            moderation_state=ModerationState.VISIBLE,
            search_doc__isnull=True,
        ).values_list("pk", flat=True)[:limit]
    )
    synced = 0
    for sid in missing_ids:
        if sync(sid):
            synced += 1
    return synced


def rebuild_all() -> tuple[int, int]:
    """Sync StartupSearchDoc for all published visible startups. Returns (synced, total)."""
    ids = list(
        Startup.objects.filter(
            status=StartupStatus.PUBLISHED,
            moderation_state=ModerationState.VISIBLE,
        ).values_list("pk", flat=True)
    )
    synced = 0
    for sid in ids:
        if sync(sid):
            synced += 1
    return synced, len(ids)
