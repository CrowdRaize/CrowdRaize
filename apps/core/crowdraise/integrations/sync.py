"""One sync of one integration (DASH-F04 rule 4). Never holds a transaction open during the AI call."""

import logging
import random
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jsonschema
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.integrations import constants as c
from crowdraise.integrations import grants, sanitize, tokens
from crowdraise.integrations.mcp import AuthRejected
from crowdraise.integrations.models import Integration, ProgressSnapshot
from crowdraise.notifications import notify
from crowdraise.platform import providers
from crowdraise.platform.providers.errors import ProviderError, ProviderUnavailable

logger = logging.getLogger(__name__)
LOCK_SECONDS = 120
FAILURES_BEFORE_NOTICE = 3


@dataclass
class SyncResult:
    status: str  # synced | skipped | failed
    changed: bool = False


def lock_key(integration_id: UUID | str) -> str:
    return f"integ:sync:{integration_id}"


def _fail(integration: Integration, message: str) -> SyncResult:
    with transaction.atomic():
        row = Integration.objects.select_for_update(no_key=True).get(pk=integration.pk)
        row.consecutive_failures += 1
        row.last_error = message
        row.save(update_fields=["consecutive_failures", "last_error", "updated_at"])
        if row.consecutive_failures == FAILURES_BEFORE_NOTICE:
            key = f"integration.error:{row.pk}:{timezone.now().date()}"
            notify(
                row.founder_id,
                "integration.error",
                body=f"We couldn't sync {c.PROVIDER_NAMES[row.provider]} several times in a row.",
                payload={"integration_id": str(row.pk), "startup_id": str(row.startup_id), "provider": row.provider},
                path=f"/startups/{row.startup_id}/integrations",
                dedupe_key=key,
            )
            events.emit(
                "integration.error",
                {"integration_id": str(row.pk), "startup_id": str(row.startup_id), "provider": row.provider},
                dedupe_key=key,
            )
    logger.warning("integrations.sync_failed", extra={"integration_id": str(integration.pk)})
    return SyncResult("failed")


def run(integration_id: UUID | str, trigger: str) -> SyncResult:
    integration = Integration.objects.filter(pk=integration_id).first()
    if integration is None or integration.status != c.CONNECTED or not integration.resources:
        return SyncResult("skipped")
    if not cache.add(lock_key(integration.pk), 1, LOCK_SECONDS):
        return SyncResult("skipped")
    try:
        try:
            provider: Any = providers.get(f"mcp_{integration.provider}")
        except ProviderUnavailable:
            return SyncResult("skipped")
        try:
            tokens.ensure_fresh(integration.pk)
            grant = grants.issue(integration)
            raw = provider.sync(provider=integration.provider, grant=grant, resources=integration.resources)
        except ProviderUnavailable:
            return SyncResult("skipped")
        except tokens.IntegrationAuthError:
            return SyncResult("failed")
        except AuthRejected:
            tokens.mark_auth_failed(integration)
            return SyncResult("failed")
        except (ProviderError, ValueError):
            return _fail(integration, "Last sync failed. We'll try again shortly.")
        try:
            snapshot = sanitize.validate_and_clean(raw)
        except (jsonschema.ValidationError, KeyError, TypeError):
            return _fail(integration, f"We couldn't read the data from {c.PROVIDER_NAMES[integration.provider]}.")
        return _store(integration, snapshot, trigger)
    finally:
        cache.delete(lock_key(integration.pk))


def _store(integration: Integration, snapshot: dict[str, Any], trigger: str) -> SyncResult:
    items, metrics = sanitize.split(snapshot)
    digest = sanitize.content_hash(items, metrics)
    now = timezone.now()
    with transaction.atomic():
        newest = (
            ProgressSnapshot.objects.filter(startup_id=integration.startup_id, provider=integration.provider)
            .order_by("-fetched_at")
            .first()
        )
        changed = newest is None or newest.content_hash != digest
        if newest is None or changed:
            ProgressSnapshot.objects.create(
                startup_id=integration.startup_id,
                integration=integration,
                provider=integration.provider,
                items=items,
                metrics=metrics,
                fetched_at=now,
                trigger=trigger,
                content_hash=digest,
            )
        else:
            newest.fetched_at, newest.trigger = now, trigger
            newest.save(update_fields=["fetched_at", "trigger", "updated_at"])
        Integration.objects.filter(pk=integration.pk).update(
            last_synced_at=now, last_error="", consecutive_failures=0, updated_at=now
        )
        events.emit(
            "progress.updated",
            {
                "startup_id": str(integration.startup_id),
                "integration_id": str(integration.pk),
                "provider": integration.provider,
                "changed": changed,
            },
            dedupe_key=f"progress.updated:{integration.pk}:{now.isoformat()}",
        )
    return SyncResult("synced", changed)


def schedule_all() -> int:
    """Enqueue a scheduled sync for every connected integration with resources, spread over 5 minutes."""
    from crowdraise.integrations.tasks import sync_one

    ids = [i.pk for i in Integration.objects.filter(status=c.CONNECTED) if i.resources]
    for pk in ids:
        sync_one.apply_async(args=(str(pk), "scheduled"), countdown=random.randint(0, 300))  # noqa: S311
    return len(ids)


def prune() -> dict[str, int]:
    from datetime import timedelta

    from django.db.models import Max

    cutoff = timezone.now() - timedelta(days=30)
    newest = {
        (r["startup_id"], r["provider"]): r["m"]
        for r in ProgressSnapshot.objects.values("startup_id", "provider").annotate(m=Max("fetched_at"))
    }
    stale = [
        s.pk
        for s in ProgressSnapshot.objects.filter(fetched_at__lt=cutoff)
        if newest[(s.startup_id, s.provider)] != s.fetched_at
    ]
    deleted, _ = ProgressSnapshot.objects.filter(pk__in=stale).delete()
    from crowdraise.integrations.models import McpGrant

    grants_deleted, _ = McpGrant.objects.filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()
    return {"snapshots": deleted, "grants": grants_deleted}
