"""ADVS indexing tasks."""

import time
from datetime import timedelta
from typing import Any

import structlog
from celery import shared_task
from django.db.models import Q
from django.utils import timezone

from crowdraise.advisory import sources
from crowdraise.advisory.models import IndexRecord
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError

logger = structlog.get_logger(__name__)

RETRY_DELAYS_S = (30, 120, 480)
TRANSIENT_CODES = {"ai_unavailable", "provider_unavailable", "provider_not_configured", "rate_limited"}
# `attempts` accumulates over every run of a record, so the daily reconcile gives up on a source after this many
# failures. A new version of the source (or `reindex_rag`) resets it to 0.
MAX_ATTEMPTS = 6
STALE_PENDING = timedelta(minutes=15)


@shared_task(name="advisory.index_source", ignore_result=True, acks_late=True, bind=True, max_retries=3)
def index_source_task(self: Any, record_id: str, version: int, title: str = "", text: str | None = None) -> None:
    record = IndexRecord.objects.filter(pk=record_id).first()
    if record is None or record.source_version > version:
        return  # deleted, or a newer version has its own task
    if text is None:
        loaded = sources.load(record.source_type, record.source_id)
        if loaded is None:
            _fail(record, version, "source_missing")
            return
        title, text = loaded
    started = time.perf_counter()
    try:
        body = providers.get("llm").post(
            "/v1/rag/index",
            {
                "collection": record.collection,
                "startup_id": str(record.startup_id) if record.startup_id else None,
                "source_type": record.source_type,
                "source_key": record.source_key,
                "source_id": str(record.source_id),
                "source_version": version,
                "title": title[:200],
                "text": text,
            },
            user_id=None,
            task=None,
        )
    except (ProviderError, DomainError) as error:
        code = error.code if isinstance(error, DomainError) else "ai_unavailable"
        if code not in TRANSIENT_CODES:
            _fail(record, version, code)
            return
        IndexRecord.objects.filter(pk=record.pk, source_version=version).update(
            attempts=record.attempts + 1, updated_at=timezone.now()
        )
        if self.request.retries >= len(RETRY_DELAYS_S):
            _fail(record, version, code, count=False)
            return
        raise self.retry(exc=error, countdown=RETRY_DELAYS_S[self.request.retries]) from error
    updated = IndexRecord.objects.filter(pk=record.pk, source_version=version).update(
        status=IndexRecord.Status.INDEXED,
        chunk_count=body.get("chunk_count", 0),
        indexed_at=timezone.now(),
        error_code="",
        updated_at=timezone.now(),
    )
    if not updated:
        # A newer version arrived while this one was being written and may have been overwritten: index it again.
        newer = IndexRecord.objects.filter(pk=record.pk).first()
        if newer is not None and newer.source_type != "kb_doc":
            index_source_task.delay(str(newer.pk), newer.source_version)
        return
    logger.info(
        "advisory.indexed",
        startup_id=str(record.startup_id or ""),
        source_key=record.source_key,
        version=version,
        chunks=body.get("chunk_count", 0),
        ms=int((time.perf_counter() - started) * 1000),
    )


def _fail(record: IndexRecord, version: int, code: str, *, count: bool = True) -> None:
    changes: dict[str, Any] = {
        "status": IndexRecord.Status.FAILED,
        "error_code": code[:60],
        "updated_at": timezone.now(),
    }
    if count:
        changes["attempts"] = record.attempts + 1
    IndexRecord.objects.filter(pk=record.pk, source_version=version).update(**changes)
    logger.warning("advisory.index_failed", source_key=record.source_key, version=version, code=code)


@shared_task(name="advisory.reconcile_index", ignore_result=True, acks_late=True)
def reconcile_index() -> int:
    """Re-queue records stuck in `pending` and failed ones below the attempt limit. KB text is MENT's to resend."""
    stuck = Q(status=IndexRecord.Status.PENDING, updated_at__lt=timezone.now() - STALE_PENDING)
    retry = Q(status=IndexRecord.Status.FAILED, attempts__lt=MAX_ATTEMPTS)
    queued = 0
    for record in IndexRecord.objects.filter(stuck | retry).exclude(source_type="kb_doc").iterator():
        index_source_task.delay(str(record.pk), record.source_version)
        queued += 1
    failed = IndexRecord.objects.filter(status=IndexRecord.Status.FAILED).count()
    if failed:
        logger.warning("advisory.index_failed_total", count=failed)
    return queued
