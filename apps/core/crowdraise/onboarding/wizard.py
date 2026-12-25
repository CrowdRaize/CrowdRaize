"""Onboarding wizard state: role steps, completion checks and the move to `pending_verification` (ONBD-F02)."""

from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone

from crowdraise.accounts import status as accounts
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.onboarding import profiles
from crowdraise.onboarding.models import OnboardingState
from crowdraise.platform.errors import DomainError

STEPS: dict[str, tuple[str, ...]] = {
    "founder": ("basics", "background", "startup_history", "cv", "identity"),
    "investor": ("basics", "background", "preferences", "cv", "identity"),
    "engineer": ("basics", "background", "identity"),
}
OPTIONAL_STEPS = frozenset({"cv"})
PENDING, COMPLETED, SKIPPED = "pending", "completed", "skipped"
STATUSES = (PENDING, COMPLETED, SKIPPED)

_BACKGROUND = {
    "founder": ("headline", "background", "skills"),
    "engineer": ("headline", "background", "skills"),
    "investor": ("background", "investor_type"),
}
_PREFERENCES = ("industries", "stages", "ticket_min_minor", "ticket_max_minor", "risk_appetite")


@dataclass(frozen=True)
class WizardState:
    steps: list[dict[str, Any]]
    current_step: str
    progress_pct: int


def steps_for(role: str) -> tuple[str, ...]:
    if role not in STEPS:
        raise DomainError("forbidden_role", "Your account type can't do this.", 403)
    return STEPS[role]


def _blank(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def missing_fields(user: User, key: str) -> list[str]:
    """Fields still empty for `key`, checked against the stored profile."""
    values = profiles.get_profile(user).profile
    if key == "basics":
        missing = [n for n in ("full_name", "country", "date_of_birth") if _blank(values.get(n))]
        if values.get("country") == "US" and _blank(values.get("state")):
            missing.append("state")
        return missing
    if key == "background":
        return [n for n in _BACKGROUND[profiles.role_of(user)] if _blank(values.get(n))]
    if key == "startup_history":
        return [] if values.get("startup_history") is not None else ["startup_history"]
    if key == "preferences":
        return [n for n in _PREFERENCES if _blank(values.get(n))]
    return []


def fresh_steps(role: str) -> list[dict[str, Any]]:
    return [{"key": key, "status": PENDING, "updated_at": None} for key in steps_for(role)]


def _current(steps: list[dict[str, Any]]) -> str:
    for step in steps:
        if step["status"] == PENDING:
            return str(step["key"])
    return ""


def _progress(steps: list[dict[str, Any]]) -> int:
    done = sum(1 for s in steps if s["status"] in (COMPLETED, SKIPPED))
    return int(done * 100 / len(steps) + 0.5)


def _view(steps: list[dict[str, Any]]) -> WizardState:
    return WizardState(
        steps=[{"key": s["key"], "status": s["status"]} for s in steps],
        current_step=_current(steps),
        progress_pct=_progress(steps),
    )


def _state_row(user: User) -> OnboardingState:
    role = profiles.role_of(user)
    row, _ = OnboardingState.objects.get_or_create(
        user=user, defaults={"role": role, "steps": fresh_steps(role), "current_step": steps_for(role)[0]}
    )
    return row


ROLE_STEP = [{"key": "role", "status": "pending", "updated_at": None}]


def state(user: User) -> WizardState:
    if user.role == Role.UNASSIGNED:  # the first question: what the person is here to do (see `roles`)
        return _view(ROLE_STEP)
    return _view(_state_row(user).steps)


def _peek(user: User) -> list[dict[str, Any]]:
    """The steps without creating a row (used where a read must not write, such as `next_step`)."""
    row = OnboardingState.objects.filter(user=user).first()
    return row.steps if row is not None else fresh_steps(profiles.role_of(user))


def _set(row: OnboardingState, key: str, status: str) -> None:
    for step in row.steps:
        if step["key"] == key:
            step["status"] = status
            step["updated_at"] = timezone.now().isoformat()
            break
    row.current_step = _current(row.steps)


def _locked(user: User) -> OnboardingState:
    _state_row(user)
    return OnboardingState.objects.select_for_update().get(user=user)


def mark_step(user: User, key: str, status: str) -> WizardState:
    """Internal: set a step's status with no validation and no status move (F06 and F07 use it for `identity`)."""
    if key not in steps_for(profiles.role_of(user)) or status not in STATUSES:
        raise ValueError(f"cannot mark step {key!r} as {status!r}")
    with transaction.atomic():
        row = _locked(user)
        _set(row, key, status)
        row.save(update_fields=["steps", "current_step", "updated_at"])
    return _view(row.steps)


def _required_done(steps: list[dict[str, Any]]) -> bool:
    return all(s["status"] == COMPLETED for s in steps if s["key"] != "identity" and s["key"] not in OPTIONAL_STEPS)


def _after_change(user: User, row: OnboardingState, actor: User) -> None:
    if _required_done(row.steps) and user.status == UserStatus.PENDING_ONBOARDING:
        accounts.set_status(user, UserStatus.PENDING_VERIFICATION, actor=actor, reason="onboarding steps completed")
        row.completed_at = timezone.now()
    row.save(update_fields=["steps", "current_step", "completed_at", "updated_at"])


def _check_key(user: User, key: str) -> None:
    if key not in steps_for(profiles.role_of(user)):
        raise DomainError("not_found", "Not found.", 404)


def complete_step(user: User, key: str, *, actor: User) -> WizardState:
    _check_key(user, key)
    if key == "identity":
        raise DomainError("step_not_manual", "Identity is completed by submitting your documents.", 400)
    missing = missing_fields(user, key)
    if missing:
        raise DomainError("step_incomplete", "Complete the highlighted fields to continue.", 400, {"missing": missing})
    with transaction.atomic():
        row = _locked(user)
        _set(row, key, COMPLETED)
        _after_change(user, row, actor)
    return _view(row.steps)


def skip_step(user: User, key: str, *, actor: User) -> WizardState:
    _check_key(user, key)
    if key not in OPTIONAL_STEPS:
        raise DomainError("step_not_skippable", "This step can't be skipped.", 400)
    with transaction.atomic():
        row = _locked(user)
        if next(s for s in row.steps if s["key"] == key)["status"] != COMPLETED:
            _set(row, key, SKIPPED)
        _after_change(user, row, actor)
    return _view(row.steps)


def resolve_next_step(user: User) -> str | None:
    """The `next_step` AUTH returns in `/auth/me` for onboarding statuses (registered in `OnboardingConfig.ready`)."""
    if user.role == Role.UNASSIGNED:
        return "choose_role" if user.status == UserStatus.PENDING_ONBOARDING else None
    if user.role not in STEPS:
        return None
    if user.status == UserStatus.PENDING_ONBOARDING:
        return _current(_peek(user)) or None
    if user.status == UserStatus.PENDING_VERIFICATION:
        identity = next((s for s in _peek(user) if s["key"] == "identity"), None)
        return "identity" if identity and identity["status"] == PENDING else "await_verification"
    if user.status == UserStatus.REJECTED:
        return "identity"
    return None
