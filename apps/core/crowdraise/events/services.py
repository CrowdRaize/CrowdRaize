"""emit and the dispatch engine."""

import json
import uuid
from datetime import timedelta
from typing import Any

import structlog
from django.db import connection, transaction
from django.utils import timezone

from crowdraise.audit.pii import assert_no_pii
from crowdraise.events import registry
from crowdraise.events.models import HandlerRun, OutboxEvent
from crowdraise.platform.middleware import current_request_id, request_id_context

logger = structlog.get_logger(__name__)

MAX_ATTEMPTS = 8
BACKOFF_SECONDS = (10, 30, 90, 270, 810, 1800, 3600)  # delay after failed attempt 1..7
STALE_AFTER = timedelta(seconds=60)
PENDING_BATCH = 100


def emit(type: str, payload: dict[str, Any], dedupe_key: str | None = None) -> OutboxEvent:  # noqa: A002
    """Write an event in the caller's transaction; a worker dispatches it after commit.

    Raises `RuntimeError` outside `transaction.atomic()`, `ValueError` for a bad type, a payload that is not JSON,
    or personal data in the payload. A repeated `dedupe_key` returns the existing event.
    """
    from crowdraise.events.tasks import dispatch_event  # tasks import services; keep the cycle out of import time

    if not connection.in_atomic_block:
        raise RuntimeError("events.emit must run inside a transaction")
    if not registry.EVENT_TYPE_PATTERN.fullmatch(type):
        raise ValueError(f"invalid event type {type!r}; expected <noun>.<past_verb>")
    try:
        plain = json.loads(json.dumps(payload))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"event payload must be JSON-serializable: {exc}") from None
    assert_no_pii(plain)
    key = dedupe_key or f"{type}:{uuid.uuid4()}"
    event = OutboxEvent(type=type, payload=plain, dedupe_key=key, request_id=(current_request_id() or "")[:128])
    OutboxEvent.objects.bulk_create([event], ignore_conflicts=True)  # INSERT ... ON CONFLICT DO NOTHING
    stored = OutboxEvent.objects.get(dedupe_key=key)
    if stored.pk == event.pk:
        event_id = str(event.pk)
        transaction.on_commit(lambda: dispatch_event.delay(event_id))
    return stored


def _delay_after(attempts: int) -> timedelta:
    return timedelta(seconds=BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS)) - 1])


def run_handlers(event: OutboxEvent) -> None:
    """Run every handler that has not succeeded yet, then settle the event. Caller holds the event row lock."""
    runs = {r.handler: r for r in event.handler_runs.all()}
    retry_attempts = 0
    permanent = False
    with request_id_context(event.request_id):
        for handler in registry.handlers_for(event.type):
            path = registry.handler_path(handler)
            run = runs.get(path)
            if run and (run.status == HandlerRun.Status.SUCCEEDED or run.attempts >= MAX_ATTEMPTS):
                permanent = permanent or run.status == HandlerRun.Status.FAILED
                continue
            attempts = (run.attempts if run else 0) + 1
            try:
                with transaction.atomic():
                    handler(event)
                    HandlerRun.objects.update_or_create(
                        event=event,
                        handler=path,
                        defaults={"status": HandlerRun.Status.SUCCEEDED, "attempts": attempts, "last_error": ""},
                    )
            except Exception as exc:  # noqa: BLE001 - a handler may raise anything; it is recorded and retried
                error = f"{type(exc).__name__}: {exc}"[:2000]
                HandlerRun.objects.update_or_create(
                    event=event,
                    handler=path,
                    defaults={"status": HandlerRun.Status.FAILED, "attempts": attempts, "last_error": error},
                )
                event.last_error = error
                if attempts >= MAX_ATTEMPTS:
                    permanent = True
                    logger.error(
                        "event.handler_failed", event_id=str(event.pk), event_type=event.type, handler=path, error=error
                    )
                else:
                    retry_attempts = max(retry_attempts, attempts)
    event.attempts += 1
    if retry_attempts:
        event.available_at = timezone.now() + _delay_after(retry_attempts)
        event.save(update_fields=["attempts", "available_at", "last_error", "updated_at"])
        from crowdraise.events.tasks import dispatch_event

        event_id = str(event.pk)
        countdown = _delay_after(retry_attempts).total_seconds()
        transaction.on_commit(lambda: dispatch_event.apply_async(args=(event_id,), countdown=countdown))
        return
    event.status = OutboxEvent.Status.FAILED if permanent else OutboxEvent.Status.DISPATCHED
    if not permanent:
        event.dispatched_at = timezone.now()
        event.last_error = ""
    event.save(update_fields=["status", "attempts", "dispatched_at", "last_error", "updated_at"])


def dispatch(event_id: str, *, only_due: bool = True) -> bool:
    """Dispatch one pending event under a row lock (skipped if another worker holds it). Returns True if it ran."""
    with transaction.atomic():
        qs = OutboxEvent.objects.select_for_update(no_key=True, skip_locked=True).filter(
            pk=event_id, status=OutboxEvent.Status.PENDING
        )
        if only_due:
            qs = qs.filter(available_at__lte=timezone.now())
        event = qs.first()
        if event is None:
            return False
        run_handlers(event)
        return True


def dispatch_pending() -> int:
    """Safety net: dispatch committed events whose on_commit kick was lost. Returns how many ran."""
    now = timezone.now()
    count = 0
    with transaction.atomic():
        events = list(
            OutboxEvent.objects.select_for_update(no_key=True, skip_locked=True)
            .filter(status=OutboxEvent.Status.PENDING, available_at__lte=now, created_at__lte=now - STALE_AFTER)
            .order_by("created_at")[:PENDING_BATCH]
        )
        for event in events:
            run_handlers(event)
            count += 1
    return count
