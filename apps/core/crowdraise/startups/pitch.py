"""Pitch engine (PITCH-F02): sessions, AI turns, step edits and force-complete."""

import json
import math
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, cast

import structlog
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError
from crowdraise.startups import context
from crowdraise.startups import pitch_steps as ps
from crowdraise.startups import services as startups
from crowdraise.startups.models import PitchSession, Startup, StartupStatus

log = structlog.get_logger(__name__)
LOCK_SECONDS = 90
MAX_MESSAGE = 4000
FORCE_AFTER_FOLLOWUPS = 2


def _now() -> str:
    return timezone.now().isoformat().replace("+00:00", "Z")


def _fields_error(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _step_state(session: PitchSession, key: str) -> dict[str, Any]:
    for s in session.steps:
        if s["key"] == key:
            state: dict[str, Any] = s
            return state
    raise _fields_error("step", "Unknown step.")


def get_or_create_session(startup: Startup) -> PitchSession:
    existing = PitchSession.objects.filter(startup=startup).first()
    if existing is not None:
        return existing
    steps = [
        {"key": k, "status": "current" if i == 0 else "pending", "followups": 0, "forced": False, "completed_at": None}
        for i, k in enumerate(ps.KEYS)
    ]
    session, _ = PitchSession.objects.get_or_create(
        startup=startup, defaults={"steps": steps, "current_step": ps.KEYS[0]}
    )
    return session


@contextmanager
def turn_lock(startup: Startup) -> Iterator[None]:
    key = f"pitch-turn:{startup.pk}"
    if not cache.add(key, "1", LOCK_SECONDS):
        raise DomainError("turn_in_progress", "Another message is still being processed.", 409)
    try:
        yield
    finally:
        cache.delete(key)


def _recompute(session: PitchSession) -> None:
    done = [s for s in session.steps if s["status"] == "completed"]
    session.progress_pct = math.floor(len(done) / len(ps.STEPS) * 100)
    if not any(s["status"] == "current" for s in session.steps):
        nxt = next((s for s in session.steps if s["status"] == "pending"), None)
        if nxt is not None:
            nxt["status"] = "current"
    current = next((s["key"] for s in session.steps if s["status"] == "current"), None)
    session.current_step = current


def _complete_step(session: PitchSession, key: str, *, forced: bool) -> None:
    state = _step_state(session, key)
    if state["status"] != "completed":
        state["completed_at"] = _now()
    state["status"] = "completed"
    state["forced"] = forced
    _recompute(session)


def _sync_startup_facts(startup: Startup, key: str, structured: dict[str, Any]) -> None:
    """funding_ask / equity_offered copy their value to the startup (PD-3)."""
    if key == "funding_ask":
        startup.funding_ask_minor = int(structured["amount_minor"])
        fields = ["funding_ask_minor"]
    elif key == "equity_offered":
        startup.equity_offered_pct = Decimal(structured["equity_pct"])
        fields = ["equity_offered_pct"]
    else:
        return
    startup.save_with_version(startup.version, update_fields=fields)
    events.emit("startup.updated", {"startup_id": str(startup.pk), "changed_fields": fields})


def _finish_if_all_done(session: PitchSession, startup: Startup, actor: User) -> None:
    if session.completed_at is None and all(s["status"] == "completed" for s in session.steps):
        session.completed_at = timezone.now()
        version = context.ensure_version(startup, actor=actor, session=session)[0].version
        events.emit(
            "pitch.completed",
            {"startup_id": str(startup.pk), "session_id": str(session.pk), "context_version": version},
            dedupe_key=f"pitch-completed:{startup.pk}",
        )
        audit.record(
            actor=actor,
            action="pitch.completed",
            target_type="startup",
            target_id=startup.pk,
            data={"session_id": str(session.pk)},
        )


def _step_text(session: PitchSession, key: str) -> str:
    return "\n\n".join(t["content"] for t in session.transcript if t["step"] == key and t["role"] == "founder")


def _view(session: PitchSession, *, with_transcript: bool = True) -> dict[str, Any]:
    steps = [
        {
            "key": s["key"],
            "title": ps.BY_KEY[s["key"]].title,
            "status": s["status"],
            "followups": s["followups"],
            "forced": s["forced"],
            "can_force_complete": s["status"] == "current" and s["followups"] >= FORCE_AFTER_FOLLOWUPS,
        }
        for s in session.steps
    ]
    return {
        "startup_id": str(session.startup_id),
        "steps": steps,
        "answers": session.answers,
        "transcript": session.transcript if with_transcript else [],
        "progress_pct": session.progress_pct,
        "current_step": session.current_step,
        "completed_at": session.completed_at.isoformat().replace("+00:00", "Z") if session.completed_at else None,
        "ai_generated": True,
    }


def session_view(startup: Startup) -> dict[str, Any]:
    return _view(get_or_create_session(startup))


def next_action(startup_status: str) -> str:
    if startup_status in (StartupStatus.DRAFT, StartupStatus.PITCHING):
        return "continue_pitch"
    return "review_documents" if startup_status == StartupStatus.READY else "view_pitch_page"


def _answer_schema(key: str) -> str:
    schema = {k: v for k, v in ps.load_schema(key).items() if k not in ("$schema", "title", "examples")}
    return json.dumps(schema, separators=(",", ":"), sort_keys=True)


def _rejected_note(paths: list[str]) -> str:
    return "structured_answer was rejected at: " + ", ".join(paths)


def _call_turn(
    session: PitchSession, key: str, message: str, user: User, rejected_paths: list[str] | None = None
) -> ai.AIResult:
    step = ps.BY_KEY[key]
    recent = [t for t in session.transcript if t["step"] == key][-12:]
    transcript = "\n".join(f"{t['role']}: {t['content']}" for t in recent)
    prior = {k: v["structured"] for k, v in session.answers.items() if k != key and v.get("structured")}
    return ai.structured(
        "pitch_turn",
        "pitch_turn",
        "v1",
        "pitch/turn.v1",
        user=user,
        input={
            "step_key": key,
            "step_title": step.title,
            "step_question": step.question,
            "step_goal": step.goal,
            "required_fields": ps.required_fields(key),
            "followups_so_far": _step_state(session, key)["followups"],
            "is_last_step": key == ps.KEYS[-1],
            # Field names alone left the model guessing shapes (a string where the schema wants a list of
            # objects), so every answer failed validation and steps could only be force-completed.
            "answer_schema": _answer_schema(key),
            "answer_example": json.dumps(ps.example(key), separators=(",", ":"), sort_keys=True),
        },
        data_blocks=[
            {"source": "founder_message", "content": message},
            {"source": "step_transcript", "content": transcript},
            {"source": "prior_answers", "content": json.dumps(prior, sort_keys=True)},
            *([{"source": "validation_errors", "content": _rejected_note(rejected_paths)}] if rejected_paths else []),
        ],
    )


def take_turn(startup: Startup, user: User, message: str, step_key: str | None) -> dict[str, Any]:
    """One founder message. The caller holds `turn_lock`. Nothing is stored if the AI call fails."""
    message = (message or "").strip()
    if not 1 <= len(message) <= MAX_MESSAGE:
        raise _fields_error("message", f"Must be 1 to {MAX_MESSAGE} characters.")
    session = get_or_create_session(startup)
    key = step_key or session.current_step
    if key is not None and key not in ps.BY_KEY:
        raise _fields_error("step", "Unknown step.")
    if key is None or _step_state(session, key)["status"] == "pending":
        raise DomainError("step_not_available", "That step is not available yet.", 409)

    result = _call_turn(session, key, message, user)
    out = result.output if isinstance(result.output, dict) else {}
    sufficient = bool(out.get("sufficient"))
    structured = out.get("structured_answer")
    if sufficient and (errors := ps.validate(key, structured)):
        # The model judged the answer complete but shaped it wrongly: one retry with the failing paths.
        log.warning("pitch.structured_rejected", step=key, error_paths=errors, attempt=1)
        result = _call_turn(session, key, message, user, rejected_paths=errors)
        out = result.output if isinstance(result.output, dict) else {}
        sufficient = bool(out.get("sufficient"))
        structured = out.get("structured_answer")
    reply = str(out.get("reply", ""))
    if sufficient:
        errors = ps.validate(key, structured)
        if errors:
            log.warning("pitch.structured_rejected", step=key, error_paths=errors)
            sufficient = False
            # The model's reply says the step is done; it is not, so do not tell the founder it is.
            reply = (
                "Thanks. I could not record that answer in the right format yet. "
                "Please add a little more detail or send it again."
            )
    draft = out.get("draft_answer") if isinstance(out.get("draft_answer"), dict) else {}
    labels = ai.label_fields(result)
    now = _now()

    with transaction.atomic():
        locked = PitchSession.objects.select_for_update().get(pk=session.pk)
        fresh = Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        state = _step_state(locked, key)
        locked.transcript = [
            *locked.transcript,
            {"role": "founder", "content": message, "step": key, "ts": now},
            {
                "role": "assistant",
                "content": reply,
                "step": key,
                "ts": now,
                "sufficient": sufficient,
                "ai_model": labels["ai_model"],
                "ai_prompt_version": labels["ai_prompt_version"],
            },
        ]
        answer = dict(locked.answers.get(key) or {"text": "", "structured": None, "draft": None, "forced": False})
        if sufficient:
            answer.update(text=_step_text(locked, key), structured=structured, draft=None, updated_at=now, forced=False)
            locked.answers = {**locked.answers, key: answer}
            _complete_step(locked, key, forced=False)
            _sync_startup_facts(fresh, key, cast("dict[str, Any]", structured))
        else:
            if state["status"] == "current":
                state["followups"] += 1
            answer.update(draft=draft, updated_at=now)
            locked.answers = {**locked.answers, key: answer}
        if fresh.status == StartupStatus.DRAFT:
            startups.set_status(fresh, StartupStatus.PITCHING, actor=user)
        _finish_if_all_done(locked, fresh, user)
        locked.save_with_version(locked.version)
        state = _step_state(locked, key)

    return {
        "step": key,
        "reply": reply,
        "step_status": state["status"],
        "sufficient": sufficient,
        "structured_answer": structured if sufficient else None,
        "progress_pct": locked.progress_pct,
        "next_step": locked.current_step,
        "followups": state["followups"],
        "can_force_complete": state["status"] == "current" and state["followups"] >= FORCE_AFTER_FOLLOWUPS,
        **labels,
    }


def _text_for_structured(key: str, structured: dict[str, Any]) -> str:
    if key == "funding_ask":
        return f"Funding ask: USD {Decimal(structured['amount_minor']) / 100:,.2f}"
    return f"Equity offered: {structured['equity_pct']}%"


def edit_step(startup: Startup, user: User, key: str, body: dict[str, Any]) -> dict[str, Any]:
    if key not in ps.BY_KEY:
        raise DomainError("not_found", "Not found.", 404)
    session = get_or_create_session(startup)
    if _step_state(session, key)["status"] != "completed":
        raise DomainError("step_not_editable", "Only a completed step can be edited.", 409)
    if key in ps.STRUCTURED_ONLY:
        structured = body.get("structured")
        errors = ps.validate(key, structured)
        if errors:
            raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"structured": errors}})
        structured = cast("dict[str, Any]", structured)
        text = _text_for_structured(key, structured)
    else:
        text = str(body.get("text") or "").strip()
        if not 1 <= len(text) <= MAX_MESSAGE:
            raise _fields_error("text", f"Must be 1 to {MAX_MESSAGE} characters.")
        result = ai.structured(
            "pitch_step_extract",
            "pitch_step_extract",
            "v1",
            f"pitch/step.{key}.v1",
            user=user,
            input={"step_key": key, "step_title": ps.BY_KEY[key].title, "required_fields": ps.required_fields(key)},
            data_blocks=[{"source": "founder_text", "content": text}],
        )
        structured = dict(result.output) if isinstance(result.output, dict) else {}
        if "gaps" not in structured:
            structured["gaps"] = []
        structured["gaps"] = sorted(set(structured["gaps"]) | set(ps.missing_required(key, structured)))
    with transaction.atomic():
        locked = PitchSession.objects.select_for_update().get(pk=session.pk)
        fresh = Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        old = locked.answers.get(key) or {}
        locked.answers = {
            **locked.answers,
            key: {**old, "text": text, "structured": structured, "draft": None, "forced": False, "updated_at": _now()},
        }
        _sync_startup_facts(fresh, key, structured)
        events.emit("pitch.answer_edited", {"startup_id": str(startup.pk), "step": key})
        locked.save_with_version(locked.version)
    return _view(locked)


def _salvage_draft(key: str, draft: dict[str, Any]) -> dict[str, Any]:
    """Keep only the parts of an AI draft that match the step schema.

    A forced step stores the last draft as its structured answer. Models sometimes return the wrong shape
    (for example `segments` as a string instead of a list of objects); stored as-is it later crashes the
    project-context build and the pitch can never finish. Invalid list items are dropped, and any other
    invalid field is removed so that it is reported as a data gap instead.
    """
    out = {k: v for k, v in draft.items() if k != "gaps"}
    for _ in range(10):
        errors = [e for e in ps.validate(key, {**out, "gaps": []}) if e != "$"]
        if not errors:
            break
        drop_items: dict[str, set[int]] = {}
        for path in errors:
            head, _, rest = path.partition(".")
            idx = rest.split(".", 1)[0]
            if isinstance(out.get(head), list) and idx.isdigit():
                drop_items.setdefault(head, set()).add(int(idx))
            else:
                out.pop(head, None)
        for head, idxs in drop_items.items():
            if isinstance(out.get(head), list):
                out[head] = [v for i, v in enumerate(out[head]) if i not in idxs]
    return out


def force_complete(startup: Startup, user: User, key: str) -> dict[str, Any]:
    if key not in ps.BY_KEY:
        raise DomainError("not_found", "Not found.", 404)
    session = get_or_create_session(startup)
    state = _step_state(session, key)
    if state["status"] != "current" or state["followups"] < FORCE_AFTER_FOLLOWUPS:
        raise DomainError(
            "force_complete_too_early",
            "Answer two follow-up questions before skipping this step.",
            409,
            {"followups": state["followups"]},
        )
    draft = dict((session.answers.get(key) or {}).get("draft") or {})
    if key in ps.STRUCTURED_ONLY and ps.validate(key, {**draft, "gaps": []}):
        raise DomainError("step_requires_value", "This step needs a valid value before it can be skipped.", 409)
    draft = _salvage_draft(key, draft)
    draft["gaps"] = ps.missing_required(key, draft)
    with transaction.atomic():
        locked = PitchSession.objects.select_for_update().get(pk=session.pk)
        fresh = Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        old = locked.answers.get(key) or {}
        locked.answers = {
            **locked.answers,
            key: {
                **old,
                "text": _step_text(locked, key),
                "structured": draft,
                "draft": None,
                "forced": True,
                "updated_at": _now(),
            },
        }
        _complete_step(locked, key, forced=True)
        _sync_startup_facts(fresh, key, draft)
        if fresh.status == StartupStatus.DRAFT:
            startups.set_status(fresh, StartupStatus.PITCHING, actor=user)
        _finish_if_all_done(locked, fresh, user)
        locked.save_with_version(locked.version)
    return _view(locked)


def sse_chunks(reply: str, size: int = 40) -> list[str]:
    chunks: list[str] = []
    current = ""
    for word in reply.split(" "):
        candidate = f"{current} {word}" if current else word
        if len(candidate) > size and current:
            chunks.append(current + " ")
            current = word
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks
