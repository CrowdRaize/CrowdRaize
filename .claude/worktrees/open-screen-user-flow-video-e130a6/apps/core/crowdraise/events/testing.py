"""Test helper: run outbox events synchronously."""

from crowdraise.events import services
from crowdraise.events.models import OutboxEvent

MAX_ROUNDS = 50


def drain() -> int:
    """Dispatch every pending event (retries included, whatever their backoff) until none remain.

    Returns the number of dispatches. Raises `RuntimeError` after 50 rounds, which means handlers keep emitting.
    """
    total = 0
    for _ in range(MAX_ROUNDS):
        ids = list(
            OutboxEvent.objects.filter(status=OutboxEvent.Status.PENDING)
            .order_by("created_at")
            .values_list("pk", flat=True)
        )
        if not ids:
            return total
        for event_id in ids:
            total += services.dispatch(str(event_id), only_due=False)
    raise RuntimeError(f"events.testing.drain() still found pending events after {MAX_ROUNDS} rounds")
