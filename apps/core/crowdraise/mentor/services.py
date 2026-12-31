"""The mentor conversation (MENT-F02 to F04). An answer is complete and checked before anything is stored or sent."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from redis.exceptions import LockError

from crowdraise import events
from crowdraise.accounts.models import User
from crowdraise.mentor import items, memory
from crowdraise.mentor.models import MentorActionItem, MentorMessage, MentorThread
from crowdraise.platform import ai, rt
from crowdraise.platform.errors import DomainError
from crowdraise.startups import services as startups
from crowdraise.startups.models import Startup

logger = structlog.get_logger(__name__)

TASK = "mentor_answer"
PATH = "/v1/mentor/answer"
LOCK_SECONDS = 120
SCOPE = "information_only"
HISTORY_CHARS = 1500
MAX_ANSWER = 3000
MAX_FOLLOW_UP = 400
MAX_STEP = 200
MENTOR_MAX_STEPS = 5
TOKEN_CHARS = 40
# Five 800-token chunks, ten messages, the summary and 25 items do not fit the AI service's default of 8,000.
TOKEN_BUDGET = 16_000
ROUTES = MentorMessage.Route.values
_WORD = re.compile(r"\s*\S+\s*")


@dataclass(frozen=True)
class Exchange:
    user_message: MentorMessage
    message: MentorMessage


@dataclass(frozen=True)
class _Answer:
    content: str
    steps: list[dict[str, Any]]
    route: str
    confidence: Decimal
    citations: list[dict[str, Any]]
    label: dict[str, Any]
    usage: dict[str, int]


def _text(value: Any) -> str:
    return value.replace("\x00", "").strip() if isinstance(value, str) else ""  # Postgres refuses NUL


def clean_question(content: Any) -> str:
    text = _text(content)
    limit = settings.MENTOR_MAX_QUESTION_CHARS
    if not 1 <= len(text) <= limit:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"content": [f"Must be 1 to {limit} characters."]}}
        )
    return text


@contextmanager
def _turn_lock(thread: MentorThread) -> Iterator[None]:
    lock = rt._redis().lock(f"mentor:thread:{thread.pk}", timeout=LOCK_SECONDS)
    if not lock.acquire(blocking=False):
        raise DomainError("turn_in_progress", "Another message is still being answered.", 409)
    try:
        yield
    finally:
        try:
            lock.release()
        except LockError:  # it expired: another request may own it now, so leave it alone
            logger.warning("mentor.lock_expired", thread_id=str(thread.pk))


def ask(user: User, startup_id: Any, content: Any) -> Exchange:
    """Answer one question. Nothing is stored when the AI call fails."""
    question = clean_question(content)
    startup = startups.get_owned(user, startup_id)
    thread, _ = MentorThread.objects.get_or_create(founder=user, startup=startup)
    with _turn_lock(thread):
        thread.refresh_from_db()  # the summary may have been written since
        context = memory.build_context(thread, timezone.now())
        response = ai.call(TASK, PATH, _payload(thread, startup, question, context), user=user)
        return _store(thread, question, _checked(response), context)


def _payload(thread: MentorThread, startup: Startup, question: str, context: memory.MentorContext) -> dict[str, Any]:
    recent = list(thread.messages.order_by("-created_at", "-id")[: settings.MENTOR_HISTORY_MESSAGES])
    return {
        "startup_id": str(startup.pk),
        "startup_profile": {"name": startup.name, "industry": startup.industry, "stage": startup.stage},
        "question": question,
        "history": [{"role": m.role, "content": m.content[:HISTORY_CHARS]} for m in reversed(recent)],
        "summary_memory": context.summary_memory,
        "open_items": context.open_items,
        "open_total": context.open_total,
        "completed_items": context.completed_items,
        "followup_refs": context.followup_refs,
        "prompt_version": settings.MENTOR_PROMPT_VERSION,
        "token_budget": TOKEN_BUDGET,
    }


def _checked(response: dict[str, Any]) -> _Answer:
    """The AI service validated this already; check again, because it is about to be stored."""
    invalid = DomainError("ai_invalid_output", "The AI returned an invalid answer.", 502)
    answer, follow_up = _text(response.get("answer")), _text(response.get("follow_up"))
    route, confidence, raw_steps = response.get("route"), response.get("confidence"), response.get("steps")
    if not 1 <= len(answer) <= MAX_ANSWER or len(follow_up) > MAX_FOLLOW_UP or route not in ROUTES:
        raise invalid
    if isinstance(confidence, bool) or not isinstance(confidence, int | float) or not 0 <= confidence <= 1:
        raise invalid
    if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= MENTOR_MAX_STEPS:
        raise invalid
    steps: list[dict[str, Any]] = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            raise invalid
        text = " ".join(_text(raw.get("text")).split())
        outcome = " ".join(_text(raw.get("measurable_outcome")).split())
        if not 1 <= len(text) <= MAX_STEP or not 1 <= len(outcome) <= MAX_STEP:
            raise invalid
        steps.append({"text": text, "measurable_outcome": outcome, "ref": raw.get("ref")})
    usage = response.get("usage") or {}
    return _Answer(
        content=f"{follow_up}\n\n{answer}" if follow_up else answer,
        steps=steps,
        route=str(route),
        confidence=Decimal(str(confidence)).quantize(Decimal("0.001")),
        citations=list(response.get("citations") or []),
        label=ai.label_fields(ai._result(response)),
        usage={key: int(usage.get(key, 0)) for key in ("input_tokens", "output_tokens")},
    )


def _store(thread: MentorThread, question: str, answer: _Answer, context: memory.MentorContext) -> Exchange:
    now = timezone.now()
    if thread.last_message_at is not None:  # keep times strictly increasing even if the clock steps back
        now = max(now, thread.last_message_at + timedelta(microseconds=1))
    answered_at = now + timedelta(microseconds=1)
    with transaction.atomic():
        user_message = MentorMessage.objects.create(
            thread=thread, role=MentorMessage.Role.USER, content=question, created_at=now
        )
        message = MentorMessage(
            thread=thread,
            role=MentorMessage.Role.ASSISTANT,
            content=answer.content,
            route=answer.route,
            confidence=answer.confidence,
            citations=answer.citations,
            usage=answer.usage,
            created_at=answered_at,
            **answer.label,
        )
        message.save(force_insert=True)
        persisted = items.persist_steps(thread, message, answer.steps, context.ref_map)
        message.steps = persisted.steps
        message.save(update_fields=["steps", "updated_at"])
        if context.followup_refs:
            MentorActionItem.objects.filter(pk__in=context.followup_ids).update(last_followup_at=now, updated_at=now)
        thread.last_message_at = answered_at
        thread.save(update_fields=["last_message_at", "updated_at"])
        events.emit(
            "mentor.answered",
            {"thread_id": str(thread.pk), "message_id": str(message.pk), "startup_id": str(thread.startup_id)},
            dedupe_key=f"mentor.answered:{message.pk}",
        )
    _log(thread, message, persisted, context)
    return Exchange(user_message, message)


def _log(
    thread: MentorThread, message: MentorMessage, persisted: items.Persisted, context: memory.MentorContext
) -> None:
    for step in message.steps:
        if not any(char.isdigit() for char in step["measurable_outcome"]):
            logger.info("mentor.step_unmeasurable", message_id=str(message.pk))
    logger.info(
        "mentor.answered",
        thread_id=str(thread.pk),
        route=message.route,
        confidence=float(message.confidence or 0),
        # Keys containing "token" are redacted by the log formatter, so these have their own names.
        usage_in=message.usage["input_tokens"],
        usage_out=message.usage["output_tokens"],
        chunk_count=sum(1 for citation in message.citations if citation.get("type") == "chunk"),
        open_total=context.open_total,
        followup_count=len(context.followup_refs),
        linked_count=persisted.linked,
        created_count=persisted.created,
    )


def history(user: User, startup_id: Any) -> QuerySet[MentorMessage]:
    startup = startups.get_owned(user, startup_id)
    return MentorMessage.objects.filter(thread__founder=user, thread__startup=startup)


def token_chunks(text: str) -> Iterator[str]:
    """`text` cut at word boundaries into pieces of about 40 characters; joined, they are `text` again."""
    piece = ""
    for word in _WORD.findall(text) or [text]:
        piece += word
        if len(piece) >= TOKEN_CHARS:
            yield piece
            piece = ""
    if piece:
        yield piece
