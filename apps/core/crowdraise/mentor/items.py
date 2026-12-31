"""Action items (MENT-F03) and the de-duplication of new steps against open ones (MENT-F04)."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from crowdraise import events
from crowdraise.mentor.models import MentorActionItem, MentorMessage, MentorThread
from crowdraise.platform.errors import DomainError
from crowdraise.startups.models import Startup

logger = structlog.get_logger(__name__)

MAX_COMPARED = 500
Status = MentorActionItem.Status
_NOT_WORD = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class Persisted:
    steps: list[dict[str, Any]]  # as stored on the message
    linked: int
    created: int


def normalize(text: str) -> str:
    return _NOT_WORD.sub(" ", text.lower()).strip()


def _ratio(first: str, second: str) -> float:
    """`SequenceMatcher` depends on the argument order, so take the better of the two. "autojunk" makes long equal texts
    look different."""
    return max(
        SequenceMatcher(None, first, second, autojunk=False).ratio(),
        SequenceMatcher(None, second, first, autojunk=False).ratio(),
    )


def similarity(a: str, b: str) -> float:
    return _ratio(normalize(a), normalize(b))


def _ratio_at_least(a: str, b: str, threshold: float) -> float | None:
    """The similarity when it reaches the threshold. Cheap upper bounds rule most pairs out."""
    first, second = normalize(a), normalize(b)
    if not first or not second:  # nothing a-z in it (another script): only the very same text is a duplicate
        return 1.0 if " ".join(a.split()).casefold() == " ".join(b.split()).casefold() else None
    matcher = SequenceMatcher(None, first, second, autojunk=False)
    if matcher.real_quick_ratio() < threshold or matcher.quick_ratio() < threshold:
        return None
    ratio = _ratio(first, second)
    return ratio if ratio >= threshold else None


def _closest(text: str, candidates: Sequence[MentorActionItem]) -> MentorActionItem | None:
    """The most similar item at or above the threshold; `candidates` are oldest first, so a tie goes to the oldest."""
    best: MentorActionItem | None = None
    best_ratio = 0.0
    for item in candidates:
        ratio = _ratio_at_least(text, item.text, settings.MENTOR_DEDUPE_THRESHOLD)
        if ratio is not None and ratio > best_ratio:
            best, best_ratio = item, ratio
    return best


def persist_steps(
    thread: MentorThread,
    message: MentorMessage,
    steps: Sequence[Mapping[str, Any]],
    ref_map: Mapping[str, UUID] | None = None,
) -> Persisted:
    """Turn the steps of an answer into items: link to an open item or create one. The only place that does so.

    Call it inside the transaction that stores the message."""
    # Locked, so an item cannot be ticked off between this check and the commit. Newest first to keep the cap useful.
    newest = list(
        MentorActionItem.objects.select_for_update()
        .filter(founder_id=thread.founder_id, startup_id=thread.startup_id, status=Status.OPEN)
        .order_by("-created_at", "-id")[: MAX_COMPARED + 1]
    )
    if len(newest) > MAX_COMPARED:
        logger.warning("mentor.dedupe_truncated", thread_id=str(thread.pk), compared=MAX_COMPARED)
    open_items = newest[:MAX_COMPARED][::-1]
    by_id = {item.pk: item for item in open_items}
    created: list[MentorActionItem] = []
    stored: list[dict[str, Any]] = []
    for step in steps:
        ref = step.get("ref")
        target = ref_map.get(ref) if ref_map and isinstance(ref, str) else None
        item = by_id.get(target) if target else None
        item = item or _closest(step["text"], [*open_items, *created])
        linked = item is not None
        if item is None:
            item = MentorActionItem(
                founder_id=thread.founder_id,
                startup_id=thread.startup_id,
                source_message=message,
                text=step["text"],
                measurable_outcome=step["measurable_outcome"],
            )
            created.append(item)
        stored.append(
            {
                "text": step["text"],
                "measurable_outcome": step["measurable_outcome"],
                "item_id": str(item.pk),
                "linked_existing": linked,
            }
        )
    MentorActionItem.objects.bulk_create(created)
    return Persisted(stored, linked=len(stored) - len(created), created=len(created))


def list_items(founder: Any, startup: Startup, status: str | None) -> QuerySet[MentorActionItem]:
    chosen = status or Status.OPEN.value
    if chosen not in (*Status.values, "all"):
        allowed = ", ".join([*Status.values, "all"])
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"status": [f"Must be one of: {allowed}."]}}
        )
    rows = MentorActionItem.objects.filter(founder=founder, startup=startup)
    return rows if chosen == "all" else rows.filter(status=chosen)


def change_status(founder: Any, startup: Startup, item_id: UUID, status: str) -> MentorActionItem:
    with transaction.atomic():
        item = MentorActionItem.objects.select_for_update().filter(pk=item_id, founder=founder, startup=startup).first()
        if item is None:
            raise DomainError("not_found", "Not found.", 404)
        previous = item.status
        if status == previous:
            return item
        if Status.OPEN not in (previous, status):
            raise DomainError(
                "illegal_transition",
                f"An item that is {previous} must be reopened first.",
                409,
                {"from": previous, "to": status, "allowed": [Status.OPEN.value]},
            )
        now = timezone.now()
        item.status = status
        item.completed_at = now if status == Status.DONE else None
        item.status_changed_at = now
        item.save(update_fields=["status", "completed_at", "status_changed_at", "updated_at"])
        events.emit(
            "mentor.item_status_changed",
            {
                "item_id": str(item.pk),
                "startup_id": str(startup.pk),
                "from_status": previous,
                "to_status": status,
            },
        )
    return item
