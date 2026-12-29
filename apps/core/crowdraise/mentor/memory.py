"""What the mentor remembers (MENT-F04): the context sent before each answer and the rolling summary."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.utils import timezone
from redis.exceptions import LockError

from crowdraise.mentor.models import MentorActionItem, MentorMessage, MentorThread
from crowdraise.platform import ai, rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

TASK = "mentor_memory"
PATH = "/v1/mentor/memory"
SUMMARY_LOCK_SECONDS = 300
MAX_SUMMARY = 4000
MAX_COMPLETED = 5
MAX_FOLLOWUPS = 3
MESSAGE_CHARS = 1500
# A full batch (20 messages with their steps) plus the old summary is larger than the AI service's default budget.
TOKEN_BUDGET = 20_000
Status = MentorActionItem.Status


@dataclass(frozen=True)
class MentorContext:
    summary_memory: str
    open_items: list[dict[str, Any]]
    completed_items: list[dict[str, Any]]
    followup_refs: list[str]
    open_total: int
    ref_map: dict[str, UUID]

    @property
    def followup_ids(self) -> list[UUID]:
        return [self.ref_map[ref] for ref in self.followup_refs]


def age_days(item: MentorActionItem, now: datetime) -> int:
    return max(0, (now - item.created_at).days)


def _needs_followup(item: MentorActionItem, now: datetime) -> bool:
    if item.created_at > now - timedelta(days=settings.MENTOR_FOLLOWUP_DAYS):
        return False
    cooldown = timedelta(hours=settings.MENTOR_FOLLOWUP_COOLDOWN_HOURS)
    return item.last_followup_at is None or item.last_followup_at <= now - cooldown


def build_context(thread: MentorThread, now: datetime) -> MentorContext:
    """Items carry short refs (`I1`, `C1`); only `ref_map` can turn one back into an id."""
    mine = MentorActionItem.objects.filter(founder_id=thread.founder_id, startup_id=thread.startup_id)
    waiting = mine.filter(status=Status.OPEN)
    limit = settings.MENTOR_PROMPT_ITEMS_MAX
    oldest = list(waiting.order_by("created_at", "id")[:limit])
    total = len(oldest) if len(oldest) < limit else waiting.count()
    done = list(mine.filter(status=Status.DONE).order_by("-completed_at", "-id")[:MAX_COMPLETED])
    refs = {f"I{number}": item for number, item in enumerate(oldest, start=1)}

    def entry(ref: str, item: MentorActionItem) -> dict[str, Any]:
        return {
            "ref": ref,
            "text": item.text,
            "measurable_outcome": item.measurable_outcome,
            "age_days": age_days(item, now),
        }

    return MentorContext(
        summary_memory=thread.summary_memory[:MAX_SUMMARY],
        open_items=[entry(ref, item) for ref, item in refs.items()],
        completed_items=[entry(f"C{number}", item) for number, item in enumerate(done, start=1)],
        followup_refs=[ref for ref, item in refs.items() if _needs_followup(item, now)][:MAX_FOLLOWUPS],
        open_total=total,
        ref_map={ref: item.pk for ref, item in refs.items()},
    )


def _payload(thread: MentorThread, messages: list[MentorMessage]) -> dict[str, Any]:
    return {
        "previous_summary": thread.summary_memory[:MAX_SUMMARY],
        "messages": [
            {
                "role": message.role,
                "content": message.content[:MESSAGE_CHARS],
                "steps": [step["text"] for step in message.steps],
            }
            for message in messages
        ],
        "token_budget": TOKEN_BUDGET,
    }


def update_summary(thread_id: Any) -> bool:
    """Fold the messages after the pointer into the summary. True when more are waiting. A failure keeps the old
    summary and pointer, so the next answer's run catches up."""
    lock = rt._redis().lock(f"mentor:summary:{thread_id}", timeout=SUMMARY_LOCK_SECONDS)
    if not lock.acquire(blocking=False):
        return False
    try:
        thread = MentorThread.objects.select_related("summarized_until").filter(pk=thread_id).first()
        return thread is not None and _summarize(thread)
    finally:
        try:
            lock.release()
        except LockError:  # it expired and may belong to another run now
            logger.warning("mentor.summary_lock_expired", thread_id=str(thread_id))


def _summarize(thread: MentorThread) -> bool:
    pending = MentorMessage.objects.filter(thread=thread)
    if thread.summarized_until is not None:
        pending = pending.filter(created_at__gt=thread.summarized_until.created_at)
    size = settings.MENTOR_SUMMARY_BATCH
    rows = list(pending.order_by("created_at", "id")[: size + 1])
    batch = rows[:size]
    if not batch:
        return False
    try:
        summary = ai.call(TASK, PATH, _payload(thread, batch), user=None).get("summary")
        if not isinstance(summary, str) or not 1 <= len(summary.strip()) <= MAX_SUMMARY:
            raise DomainError("ai_invalid_output", "The AI returned an invalid answer.", 502)
    except DomainError as error:
        MentorThread.objects.filter(pk=thread.pk).update(summary_stale=True, updated_at=timezone.now())
        logger.warning("mentor.summary_failed", thread_id=str(thread.pk), code=error.code)
        return False
    MentorThread.objects.filter(pk=thread.pk).update(
        summary_memory=summary.replace("\x00", "").strip(),
        summarized_until=batch[-1],
        summary_stale=False,
        updated_at=timezone.now(),
    )
    return len(rows) > size
