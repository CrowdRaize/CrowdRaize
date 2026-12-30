"""Publish, unpublish, takedown, restore, gate registry, and S3 snapshot push (POC-F10)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.files import s3
from crowdraise.files.models import Document
from crowdraise.notifications import services as notifications
from crowdraise.platform.errors import DomainError
from crowdraise.poc import expiry, generation, members, runtime_client, versions, visual
from crowdraise.poc.models import PocSite, PocSiteStatus, PocSpecVersion
from crowdraise.startups import services as startups

logger = structlog.get_logger(__name__)

ALLOWED_ASSET_MIMES = frozenset({"image/png", "image/jpeg"})
SNAPSHOT_RETRY_BACKOFFS = (10, 30, 120, 600, 1800)

PublishGateFn = Callable[[PocSite, PocSpecVersion, bool], None]
_gates: list[PublishGateFn] = []


def register_gate(fn: PublishGateFn) -> None:
    """Register a pre-publish gate callback `fn(poc, version, acknowledged)` (POC-F15)."""
    if fn not in _gates:
        _gates.append(fn)


def clear_gates() -> None:
    _gates.clear()


def _run_gates(poc: PocSite, version: PocSpecVersion, acknowledged: bool) -> None:
    for gate in _gates:
        gate(poc, version, acknowledged)


def snapshot_s3_key(poc_id: str) -> str:
    return f"poc-snapshots/{poc_id}/live.json"


def asset_s3_key(poc_id: str, file_id: str) -> str:
    return f"poc-snapshots/{poc_id}/assets/{file_id}"


def _delete_s3_prefix(prefix: str) -> int:
    client = s3._client()
    bucket_name = s3.bucket()
    paginator = client.get_paginator("list_objects_v2")
    deleted = 0
    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        contents = page.get("Contents") or []
        if not contents:
            continue
        keys = [{"Key": obj["Key"]} for obj in contents]
        client.delete_objects(Bucket=bucket_name, Delete={"Objects": keys, "Quiet": True})
        deleted += len(keys)
    return deleted


def delete_live_snapshot(poc_id: str) -> None:
    """Delete live.json and all copied assets for `poc_id`."""
    _delete_s3_prefix(f"poc-snapshots/{poc_id}/")


def delete_poc_objects(poc_id: str) -> None:
    """Delete both snapshots and previews for `poc_id` (used during post-expiry purge)."""
    _delete_s3_prefix(f"poc-snapshots/{poc_id}/")
    _delete_s3_prefix(f"poc-previews/{poc_id}/")


def validate_publish_assets(poc: PocSite, spec_data: dict[str, Any]) -> list[Document]:
    """Validate every `file:<uuid>` ref is a clean, uploaded PNG/JPEG owned by the startup team."""
    file_ids = visual.collect_file_refs(spec_data)
    if not file_ids:
        return []

    team_owner_ids = set(members.team_ids(poc.startup))
    docs: list[Document] = []
    for fid in file_ids:
        doc = Document.objects.filter(pk=fid, deleted_at__isnull=True).first()
        if doc is None or doc.owner_id not in team_owner_ids:
            raise DomainError(
                "asset_unavailable",
                "A referenced image asset is unavailable.",
                422,
                {"file_id": fid},
            )
        if doc.upload_status != Document.UploadStatus.UPLOADED or doc.scan_status != Document.ScanStatus.CLEAN:
            raise DomainError(
                "asset_unavailable",
                "A referenced image asset has not passed scanning.",
                422,
                {"file_id": fid},
            )
        effective_mime = (doc.mime or doc.declared_mime or "").lower()
        if effective_mime not in ALLOWED_ASSET_MIMES:
            raise DomainError(
                "asset_unavailable",
                "Only PNG and JPEG images can be published in a PoC.",
                422,
                {"file_id": fid},
            )
        docs.append(doc)
    return docs


def push_snapshot(poc_id: str) -> bool:
    """Copy clean assets and write `live.json` to S3, then refresh `poc-runtime`."""
    poc = PocSite.objects.select_related("startup", "live_version").filter(poc_id=poc_id).first()
    if poc is None:
        return True

    if poc.status != PocSiteStatus.LIVE or poc.live_version is None:
        delete_live_snapshot(poc.poc_id)
        runtime_client.refresh(poc.poc_id)
        if poc.snapshot_pending:
            PocSite.objects.filter(pk=poc.pk).update(snapshot_pending=False)
        return True

    ver = poc.live_version
    docs = validate_publish_assets(poc, ver.spec)
    asset_ids: list[str] = []
    for doc in docs:
        fid = str(doc.id)
        body = s3.open_stream(doc.s3_key)
        try:
            raw_bytes = bytes(body.read())
        finally:
            body.close()
        mime = (doc.mime or doc.declared_mime or "application/octet-stream").lower()
        s3.put(asset_s3_key(poc.poc_id, fid), raw_bytes, mime)
        asset_ids.append(fid)

    published_at = (poc.published_at or timezone.now()).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "poc_id": poc.poc_id,
        "version": ver.version,
        "published_at": published_at,
        "spec": ver.spec,
        "assets": asset_ids,
    }
    raw_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    s3.put(snapshot_s3_key(poc.poc_id), raw_json, "application/json")

    runtime_client.refresh(poc.poc_id)
    PocSite.objects.filter(pk=poc.pk).update(snapshot_pending=False)
    logger.info("poc.snapshot_pushed", poc_id=poc.poc_id, version=ver.version, assets=len(asset_ids))
    return True


def retry_pending_snapshots(older_than_s: int = 300) -> int:
    """Re-enqueue snapshot pushes that are still pending after their Celery retries ran out.

    Without this a PoC whose push failed (S3/runtime/worker outage) stays `live` in Core while the
    runtime answers 404, so the public link is dead until someone republishes.
    """
    cutoff = timezone.now() - timedelta(seconds=older_than_s)
    ids = list(
        PocSite.objects.filter(snapshot_pending=True, updated_at__lt=cutoff).values_list("poc_id", flat=True)[:200]
    )
    for pid in ids:
        _enqueue_push_snapshot(pid)
    if ids:
        logger.warning("poc.snapshot_retry_sweep", count=len(ids))
    return len(ids)


def _enqueue_push_snapshot(poc_id: str) -> None:
    from crowdraise.poc import tasks

    tasks.push_snapshot.delay(poc_id)


def _safe_runtime_refresh(poc_id: str) -> None:
    try:
        runtime_client.refresh(poc_id)
    except Exception:
        logger.warning("poc.runtime_refresh_failed", poc_id=poc_id, exc_info=True)


def publish(
    poc: PocSite,
    user: User,
    version_num: int,
    *,
    acknowledge_soft_failures: bool = False,
) -> dict[str, Any]:
    """Publish version `version_num` (creating a rollback copy if older than latest)."""
    if poc.status == PocSiteStatus.TAKEN_DOWN:
        raise DomainError("poc_taken_down", "This PoC has been taken down and cannot be published.", 409)
    if poc.status in (PocSiteStatus.GENERATING, PocSiteStatus.EXPIRED):
        raise DomainError(
            "poc_not_publishable",
            "This PoC cannot be published in its current state.",
            409,
            {"status": poc.status},
        )

    target = versions.get(poc, version_num)

    # Idempotent if this exact version is already live
    if poc.status == PocSiteStatus.LIVE and poc.live_version_id == target.pk:
        return {
            "poc_id": poc.poc_id,
            "status": PocSiteStatus.LIVE,
            "live_version": target.version,
            "public_url": poc.public_url,
            "published_at": (poc.published_at or timezone.now()).isoformat(),
        }

    # Validate assets before entering the commit transaction
    validate_publish_assets(poc, target.spec)

    now = timezone.now()
    with transaction.atomic():
        locked_poc = (
            PocSite.objects.select_for_update(no_key=True, of=("self",))
            .select_related("startup", "live_version")
            .get(pk=poc.pk)
        )
        if locked_poc.status == PocSiteStatus.TAKEN_DOWN:
            raise DomainError("poc_taken_down", "This PoC has been taken down and cannot be published.", 409)
        if locked_poc.status in (PocSiteStatus.GENERATING, PocSiteStatus.EXPIRED):
            raise DomainError(
                "poc_not_publishable",
                "This PoC cannot be published in its current state.",
                409,
                {"status": locked_poc.status},
            )

        target = versions.get(locked_poc, version_num)
        if locked_poc.status == PocSiteStatus.LIVE and locked_poc.live_version_id == target.pk:
            return {
                "poc_id": locked_poc.poc_id,
                "status": PocSiteStatus.LIVE,
                "live_version": target.version,
                "public_url": locked_poc.public_url,
                "published_at": (locked_poc.published_at or now).isoformat(),
            }

        latest = versions.latest(locked_poc)
        if latest is not None and target.version != latest.version:
            target = versions.rollback_copy(locked_poc, target.version, user)

        _run_gates(locked_poc, target, acknowledge_soft_failures)

        locked_poc.live_version = target
        locked_poc.status = PocSiteStatus.LIVE
        locked_poc.published_at = now
        locked_poc.snapshot_pending = True
        locked_poc.acknowledged_soft_failures_for = target.version if acknowledge_soft_failures else None
        expiry.recompute(locked_poc, save=False, now=now)
        locked_poc.save(
            update_fields=[
                "live_version",
                "status",
                "published_at",
                "snapshot_pending",
                "acknowledged_soft_failures_for",
                "expires_at",
                "expiry_warned_at",
                "updated_at",
            ]
        )

        startups.set_live_demo_url(locked_poc.startup, locked_poc.public_url)
        audit.record(
            actor=user,
            action="poc.published",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"poc_id": locked_poc.poc_id, "version": target.version},
        )
        events.emit(
            "poc.live",
            {
                "poc_id": locked_poc.poc_id,
                "startup_id": str(locked_poc.startup_id),
                "version": target.version,
            },
        )
        notifications.notify(
            locked_poc.startup.owner_id,
            "poc.live",
            body="Your PoC demo is live.",
            path=f"/startups/{locked_poc.startup_id}/poc",
            dedupe_key=f"poc-live:{locked_poc.id}:{target.version}",
        )
        poc_id_to_push = locked_poc.poc_id
        transaction.on_commit(lambda: _enqueue_push_snapshot(poc_id_to_push))

    return {
        "poc_id": locked_poc.poc_id,
        "status": PocSiteStatus.LIVE,
        "live_version": target.version,
        "public_url": locked_poc.public_url,
        "published_at": now.isoformat(),
    }


def unpublish(poc: PocSite, user: User) -> dict[str, str]:
    """Unpublish a live PoC, remove S3 snapshot/assets, and clear startup.live_demo_url."""
    now = timezone.now()
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        if locked_poc.status != PocSiteStatus.LIVE:
            raise DomainError("not_live", "This PoC is not currently live.", 409)

        locked_poc.status = PocSiteStatus.UNPUBLISHED
        locked_poc.live_version = None
        locked_poc.snapshot_pending = False
        expiry.recompute(locked_poc, save=False, now=now)
        locked_poc.save(
            update_fields=["status", "live_version", "snapshot_pending", "expires_at", "expiry_warned_at", "updated_at"]
        )
        startups.set_live_demo_url(locked_poc.startup, None)
        audit.record(
            actor=user,
            action="poc.unpublished",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"poc_id": locked_poc.poc_id},
        )
        events.emit("poc.unpublished", {"poc_id": locked_poc.poc_id, "startup_id": str(locked_poc.startup_id)})
        poc_id_to_clean = locked_poc.poc_id

        def _cleanup() -> None:
            delete_live_snapshot(poc_id_to_clean)
            _safe_runtime_refresh(poc_id_to_clean)

        transaction.on_commit(_cleanup)

    return {"status": PocSiteStatus.UNPUBLISHED}


def takedown(poc: PocSite, actor: User | None, reason: str) -> None:
    """Admin/system takedown: unpublish, block republishing, and notify owner (mandatory)."""
    cleaned = reason.strip() if isinstance(reason, str) else ""
    if not cleaned or len(cleaned) > 500:
        raise DomainError("validation_error", "Takedown reason must be 1 to 500 characters.", 400)

    now = timezone.now()
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        locked_poc.status = PocSiteStatus.TAKEN_DOWN
        locked_poc.live_version = None
        locked_poc.snapshot_pending = False
        locked_poc.takedown_reason = cleaned
        locked_poc.save(update_fields=["status", "live_version", "snapshot_pending", "takedown_reason", "updated_at"])
        from crowdraise.poc import upgrades

        upgrades.stop_all(locked_poc, cleaned)
        startups.set_live_demo_url(locked_poc.startup, None)

        audit.record(
            actor=actor,
            action="poc.taken_down",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"poc_id": locked_poc.poc_id, "reason": cleaned},
        )
        events.emit(
            "poc.taken_down",
            {"poc_id": locked_poc.poc_id, "startup_id": str(locked_poc.startup_id), "reason": cleaned},
        )
        notifications.notify(
            locked_poc.startup.owner_id,
            "poc.taken_down",
            body=f"Your PoC was taken down: {cleaned}",
            path=f"/startups/{locked_poc.startup_id}/poc",
            dedupe_key=f"poc-takedown:{locked_poc.id}:{int(now.timestamp())}",
        )
        poc_id_to_clean = locked_poc.poc_id

        def _cleanup() -> None:
            delete_live_snapshot(poc_id_to_clean)
            _safe_runtime_refresh(poc_id_to_clean)

        transaction.on_commit(_cleanup)


def clear_takedown(poc: PocSite, actor: User | None, reason: str) -> None:
    """Clear a takedown, returning the PoC to `unpublished` so the owner may publish again."""
    cleaned = reason.strip() if isinstance(reason, str) else ""
    if not cleaned or len(cleaned) > 500:
        raise DomainError("validation_error", "Reason must be 1 to 500 characters.", 400)

    now = timezone.now()
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        if locked_poc.status != PocSiteStatus.TAKEN_DOWN:
            raise DomainError("not_taken_down", "This PoC is not currently taken down.", 409)
        locked_poc.status = PocSiteStatus.UNPUBLISHED
        locked_poc.takedown_reason = ""
        expiry.recompute(locked_poc, save=False, now=now)
        locked_poc.save(update_fields=["status", "takedown_reason", "expires_at", "expiry_warned_at", "updated_at"])
        audit.record(
            actor=actor,
            action="poc.takedown_cleared",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"poc_id": locked_poc.poc_id, "reason": cleaned},
        )
        events.emit(
            "poc.takedown_cleared",
            {"poc_id": locked_poc.poc_id, "startup_id": str(locked_poc.startup_id)},
        )


def expire_site(poc: PocSite, *, now: datetime | None = None) -> None:
    """Transition an idle PoC to `expired`, remove any live snapshot, and notify the owner."""
    current = now or timezone.now()
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        was_live = locked_poc.status == PocSiteStatus.LIVE
        locked_poc.status = PocSiteStatus.EXPIRED
        locked_poc.live_version = None
        locked_poc.snapshot_pending = False
        locked_poc.expired_at = current
        locked_poc.save(update_fields=["status", "live_version", "snapshot_pending", "expired_at", "updated_at"])
        if was_live:
            startups.set_live_demo_url(locked_poc.startup, None)
        events.emit("poc.expired", {"poc_id": locked_poc.poc_id, "startup_id": str(locked_poc.startup_id)})
        notifications.notify(
            locked_poc.startup.owner_id,
            "poc.expired",
            body="Your PoC has expired. You can restore it within 30 days.",
            path=f"/startups/{locked_poc.startup_id}/poc",
            dedupe_key=f"poc-expired:{locked_poc.id}:{current.date().isoformat()}",
        )
        poc_id_to_clean = locked_poc.poc_id

        def _cleanup() -> None:
            delete_live_snapshot(poc_id_to_clean)
            _safe_runtime_refresh(poc_id_to_clean)

        transaction.on_commit(_cleanup)


def restore(poc: PocSite, user: User) -> dict[str, Any]:
    """Restore an expired PoC within 30 days to `draft` with a new rollback copy (does not publish)."""
    now = timezone.now()
    with transaction.atomic():
        locked_poc = PocSite.objects.select_for_update(no_key=True).select_related("startup").get(pk=poc.pk)
        if locked_poc.status == PocSiteStatus.TAKEN_DOWN:
            raise DomainError("poc_taken_down", "This PoC has been taken down and cannot be restored.", 409)
        if locked_poc.purged_at is not None:
            raise DomainError("poc_purged", "This PoC has been purged and can no longer be restored.", 410)
        if locked_poc.status != PocSiteStatus.EXPIRED:
            raise DomainError("not_expired", "This PoC is not expired.", 409)
        if locked_poc.expired_at is not None and locked_poc.expired_at < now - timedelta(
            days=expiry.EXPIRED_PURGE_DAYS
        ):
            raise DomainError("poc_purged", "The 30-day restore window has passed.", 410)

        latest = versions.latest(locked_poc)
        if latest is None:
            raise DomainError("poc_purged", "No versions remain to restore.", 410)

        new_ver = versions.rollback_copy(locked_poc, latest.version, user)
        locked_poc.status = PocSiteStatus.DRAFT
        locked_poc.expired_at = None
        locked_poc.expiry_warned_at = None
        locked_poc.last_edited_at = now
        expiry.recompute(locked_poc, save=False, now=now)
        locked_poc.save(
            update_fields=[
                "status",
                "expired_at",
                "expiry_warned_at",
                "last_edited_at",
                "expires_at",
                "updated_at",
            ]
        )
        audit.record(
            actor=user,
            action="poc.restored",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={"poc_id": locked_poc.poc_id, "version": new_ver.version},
        )
        events.emit(
            "poc.restored",
            {"poc_id": locked_poc.poc_id, "startup_id": str(locked_poc.startup_id), "version": new_ver.version},
        )

    detail = generation.get_startup_poc(user, locked_poc.startup_id)
    assert detail is not None  # noqa: S101
    return detail
