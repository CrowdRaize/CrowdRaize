"""Celery tasks for crowdraise.poc (POC-F06, POC-F09, POC-F10+)."""

from __future__ import annotations

from typing import Any

from celery import shared_task

from crowdraise.poc import chat_edits, expiry, previews, publishing, upgrades


@shared_task(name="poc.sweep_previews")
def sweep_previews() -> int:
    return previews.sweep_old_previews(max_age_hours=24)


@shared_task(name="poc.expire_chat_previews")
def expire_chat_previews() -> int:
    return chat_edits.expire_chat_previews()


@shared_task(bind=True, name="poc.push_snapshot", max_retries=5)
def push_snapshot(self: Any, poc_id: str) -> bool:
    try:
        return publishing.push_snapshot(poc_id)
    except Exception as exc:
        retries = int(getattr(self.request, "retries", 0))
        backoffs = publishing.SNAPSHOT_RETRY_BACKOFFS
        countdown = backoffs[min(retries, len(backoffs) - 1)]
        raise self.retry(exc=exc, countdown=countdown) from exc


@shared_task(name="poc.retry_pending_snapshots")
def retry_pending_snapshots() -> int:
    return publishing.retry_pending_snapshots()


@shared_task(name="poc.expiry_daily")
def expiry_daily() -> dict[str, int]:
    return expiry.expiry_daily()


@shared_task(name="poc.flush_views")
def flush_views() -> int:
    return expiry.flush_views()


@shared_task(name="poc.upgrade_idle")
def upgrade_idle() -> int:
    return upgrades.scale_idle_upgrades()


@shared_task(name="poc.upgrade_expire")
def upgrade_expire() -> int:
    return upgrades.expire_upgrades()
