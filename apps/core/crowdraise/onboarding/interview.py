"""The AI onboarding interview (ONBD-F03).

One turn costs two AI calls: the reply (`onboarding_interview`) and an extraction over the whole transcript
(`onboarding_extract`). Suggestions are kept on the interview and never written to the profile; the user accepts
them through `PATCH /onboarding/profile`. Turns and suggestions are encrypted at rest and never logged."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import structlog
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.onboarding import profiles, suggestions
from crowdraise.onboarding.models import OnboardingInterview
from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

MAX_TURNS = 40
MAX_MESSAGE = 2000
TRANSCRIPT_LIMIT = 24_000
STALE_AFTER = timedelta(days=30)
REPLY = ("onboarding_interview", "onboarding_interview", "v1")
EXTRACT = ("onboarding_extract", "onboarding_extract", "v1")
EXTRACT_ERRORS = ("ai_invalid_output", "ai_unavailable", "ai_paused", "ai_quota_exceeded")


@dataclass
class Prepared:
    interview: OnboardingInterview
    message: str
    input: dict[str, Any]
    blocks: list[dict[str, str]]


def _not_found() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def get_owned(user: User, interview_id: Any) -> OnboardingInterview:
    try:
        row = OnboardingInterview.objects.filter(pk=interview_id, user=user).first()
    except (ValueError, TypeError, ValidationError):  # a malformed id is a 404, never a 500
        row = None
    if row is None:
        raise _not_found()
    return row


def current(user: User) -> OnboardingInterview:
    row = OnboardingInterview.objects.filter(user=user, status=OnboardingInterview.Status.ACTIVE).first()
    if row is None:
        raise _not_found()
    return row


def _lines(turns: list[dict[str, Any]]) -> list[str]:
    return [f"{'User' if t['role'] == 'user' else 'Interviewer'}: {t['content']}" for t in turns]


def _transcript(turns: list[dict[str, Any]], limit: int = TRANSCRIPT_LIMIT) -> str:
    """The newest turns that fit in `limit` characters, oldest dropped first."""
    kept: list[str] = []
    size = 0
    for line in reversed(_lines(turns)):
        if size + len(line) + 1 > limit:
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(reversed(kept))


def _missing(user: User, role: str, extracted: dict[str, Any]) -> list[str]:
    allowed = set(suggestions.suggestion_fields(role))
    return [n for n in profiles.get_profile(user).missing_fields if n in allowed and n not in extracted]


def prepare(user: User, message: Any, interview_id: Any = None) -> Prepared:
    """Validate and gather everything for one turn without writing anything."""
    text = message.strip() if isinstance(message, str) else ""
    if not 1 <= len(text) <= MAX_MESSAGE:
        raise DomainError(
            "validation_error",
            "Invalid input.",
            400,
            {"fields": {"message": [f"Use 1 to {MAX_MESSAGE:,} characters."]}},
        )
    role = profiles.role_of(user)
    if interview_id:
        row = get_owned(user, interview_id)
        if row.status != OnboardingInterview.Status.ACTIVE:
            raise DomainError("interview_closed", "This interview is finished.", 409)
    else:
        row = OnboardingInterview.objects.filter(user=user, status=OnboardingInterview.Status.ACTIVE).first() or (
            OnboardingInterview(user=user, role=role, last_activity_at=timezone.now())
        )
    if row.user_turns >= MAX_TURNS:
        raise DomainError(
            "interview_turn_limit",
            f"This interview has reached {MAX_TURNS} messages. Review your suggestions to finish.",
            409,
        )
    payload = {
        "role": role,
        "fields": suggestions.field_meanings(role),
        "missing_fields": _missing(user, role, row.extracted_fields),
        "turn_number": row.user_turns + 1,
        "max_turns": MAX_TURNS,
    }
    blocks = [
        {"source": "interview.transcript", "content": _transcript(row.turns)},
        {"source": "interview.new_message", "content": text},
    ]
    return Prepared(row, text, payload, blocks)


def _extract(user: User, prep: Prepared, reply: str) -> tuple[dict[str, Any], bool, str | None]:
    """`(merged suggestions, interview_complete, error code)`; a failed extraction keeps the earlier suggestions."""
    row = prep.interview
    turns = [*row.turns, {"role": "user", "content": prep.message}, {"role": "assistant", "content": reply}]
    merged = dict(row.extracted_fields)
    try:
        result = ai.structured(
            *EXTRACT,
            f"ai/profile_suggestion.{row.role}.v1",
            user=user,
            input={"role": row.role, "fields": suggestions.field_meanings(row.role)},
            data_blocks=[{"source": "interview.transcript", "content": _transcript(turns)}],
        )
    except DomainError as exc:
        if exc.code not in EXTRACT_ERRORS:
            raise
        return merged, False, exc.code
    output = result.output if isinstance(result.output, dict) else {}
    merged.update(suggestions.clean(row.role, output.get("suggested_fields")))
    return merged, bool(output.get("interview_complete")), None


def finish_turn(user: User, prep: Prepared, reply: str, reply_result: ai.AIResult) -> dict[str, Any]:
    """Run the extraction, persist the exchange and build the response body."""
    merged, complete, extraction_error = _extract(user, prep, reply)
    labels = ai.label_fields(reply_result)
    now = timezone.now()
    row = prep.interview
    with transaction.atomic():
        if row._state.adding:
            try:
                row.save()
            except IntegrityError:  # a parallel request started an interview first: use that one
                row = current(user)
        row = OnboardingInterview.objects.select_for_update().get(pk=row.pk)
        if row.status != OnboardingInterview.Status.ACTIVE or row.user_turns >= MAX_TURNS:
            raise DomainError("interview_closed", "This interview is finished.", 409)
        stamp = now.isoformat()
        row.turns = [
            *row.turns,
            {"role": "user", "content": prep.message, "ts": stamp},
            {"role": "assistant", "content": reply, "ts": stamp},
        ]
        row.extracted_fields = merged
        row.user_turns += 1
        row.last_activity_at = now
        row.ai_model, row.ai_prompt_version = labels["ai_model"], labels["ai_prompt_version"]
        if complete or row.user_turns >= MAX_TURNS:
            row.status = OnboardingInterview.Status.COMPLETED
        row.save()
    return {
        "interview_id": str(row.pk),
        "reply": reply,
        "suggested_fields": row.extracted_fields,
        "done": row.status == OnboardingInterview.Status.COMPLETED,
        "turn": row.user_turns,
        "max_turns": MAX_TURNS,
        **labels,
        "extraction_error": extraction_error,
    }


def take_turn(user: User, prep: Prepared) -> dict[str, Any]:
    result = ai.complete(*REPLY, user=user, input=prep.input, data_blocks=prep.blocks)
    return finish_turn(user, prep, str(result.output), result)


def stream_turn(user: User, prep: Prepared) -> Iterator[tuple[str, dict[str, Any]]]:
    """`("token", {text})` as the reply arrives, then one `("done", body)`, or one `("error", {code, message})`."""
    parts: list[str] = []
    final: ai.AIResult | None = None
    try:
        for event in ai.stream(*REPLY, user=user, input=prep.input, data_blocks=prep.blocks):
            if event.event == "token":
                parts.append(str(event.data.get("text", "")))
                yield "token", {"text": event.data.get("text", "")}
            elif event.event == "done":
                final = event.result
            elif event.event == "error":
                yield (
                    "error",
                    {"code": event.data.get("code", "ai_unavailable"), "message": event.data.get("message", "")},
                )
                return
        if final is None:
            yield "error", {"code": "ai_unavailable", "message": ai.AI_UNAVAILABLE_MESSAGE}
            return
        yield "done", finish_turn(user, prep, "".join(parts), final)
    except DomainError as exc:
        yield "error", {"code": exc.code, "message": exc.message}


def finish(user: User, interview_id: Any) -> OnboardingInterview:
    with transaction.atomic():
        row = get_owned(user, interview_id)
        row = OnboardingInterview.objects.select_for_update().get(pk=row.pk)
        if row.status == OnboardingInterview.Status.ACTIVE:
            row.status = OnboardingInterview.Status.COMPLETED
            row.save(update_fields=["status", "updated_at"])
    return row


def view(row: OnboardingInterview) -> dict[str, Any]:
    return {
        "id": str(row.pk),
        "status": row.status,
        "turns": row.turns,
        "extracted_fields": row.extracted_fields,
        "user_turns": row.user_turns,
        "max_turns": MAX_TURNS,
        "ai_generated": True,
        "ai_model": row.ai_model,
        "ai_prompt_version": row.ai_prompt_version,
        "created_at": row.created_at,
    }


def abandon_stale(now: Any = None) -> int:
    cutoff = (now or timezone.now()) - STALE_AFTER
    return OnboardingInterview.objects.filter(
        status=OnboardingInterview.Status.ACTIVE, last_activity_at__lt=cutoff
    ).update(status=OnboardingInterview.Status.ABANDONED, updated_at=timezone.now())
