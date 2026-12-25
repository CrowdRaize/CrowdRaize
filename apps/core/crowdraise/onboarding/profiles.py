"""Role profiles: read, validated update, completeness and investor preferences (ONBD-F01, ONBD-F05).

Fields are flat across `User`, `PersonalDetails` and the role profile row; this module maps each name to its storage.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from django.db import transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User
from crowdraise.onboarding import completeness
from crowdraise.onboarding.models import EngineerProfile, FounderProfile, InvestorProfile, PersonalDetails
from crowdraise.onboarding.validation import PREFERENCE_FIELDS, ROLE_FIELDS, validate_fields
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

__all__ = [
    "InvestorPreferences",
    "ProfileView",
    "completeness_of",
    "get_investor_preferences",
    "get_profile",
    "preferences_context",
    "update_profile",
    "validate_fields",
]

_MODELS: dict[str, Any] = {Role.FOUNDER: FounderProfile, Role.INVESTOR: InvestorProfile, Role.ENGINEER: EngineerProfile}
_USER_FIELDS = ("full_name", "country")
_DETAIL_FIELDS = ("state", "phone", "date_of_birth")
SOURCES = ("user", "interview", "cv")


@dataclass(frozen=True)
class ProfileView:
    role: str
    profile: dict[str, Any]
    completeness_pct: int
    missing_fields: list[str]


def role_of(user: User) -> str:
    if user.role not in _MODELS:
        raise DomainError("forbidden_role", "Your account type can't do this.", 403)
    return str(user.role)


def _profile_row(user: User, *, lock: bool = False) -> Any:
    model = _MODELS[role_of(user)]
    manager = model.objects.select_for_update() if lock else model.objects
    row = manager.filter(user=user).first()
    if row is None:
        row, _ = model.objects.get_or_create(user=user)
        if lock:
            row = model.objects.select_for_update().get(pk=row.pk)
    return row


def _details_row(user: User, *, lock: bool = False) -> PersonalDetails:
    manager = PersonalDetails.objects.select_for_update() if lock else PersonalDetails.objects
    row = manager.filter(user=user).first()
    if row is None:
        row, _ = PersonalDetails.objects.get_or_create(user=user)
    return row


def _values(user: User, details: PersonalDetails, row: Any) -> dict[str, Any]:
    role = role_of(user)
    values: dict[str, Any] = {}
    for name in ROLE_FIELDS[role]:
        if name in _USER_FIELDS:
            values[name] = getattr(user, name) or ("" if name == "full_name" else None)
        elif name in _DETAIL_FIELDS:
            values[name] = getattr(details, name)
        else:
            value = getattr(row, name)
            values[name] = list(value) if isinstance(value, list) else dict(value) if isinstance(value, dict) else value
    return values


def _view(user: User, values: dict[str, Any]) -> ProfileView:
    role = role_of(user)
    pct, missing = completeness.compute(role, values)
    return ProfileView(role=role, profile=values, completeness_pct=pct, missing_fields=missing)


def get_profile(user: User) -> ProfileView:
    """The caller's profile (created on first use) with completeness and the fields still missing."""
    row = _profile_row(user)
    return _view(user, _values(user, _details_row(user), row))


def completeness_of(user: User) -> tuple[int, list[str]]:
    view = get_profile(user)
    return view.completeness_pct, view.missing_fields


def _apply(user: User, details: PersonalDetails, row: Any, cleaned: dict[str, Any]) -> None:
    user_changed = [n for n in _USER_FIELDS if n in cleaned]
    for name, value in cleaned.items():
        if name in _USER_FIELDS:
            setattr(user, name, value)
        elif name in _DETAIL_FIELDS:
            setattr(details, name, value)
        else:
            setattr(row, name, value)
    if user_changed:
        user.save(update_fields=[*user_changed, "updated_at"])


def update_profile(user: User, data: dict[str, Any], *, actor: User | None, source: str = "user") -> ProfileView:
    """Validate every field, then write in one transaction. Emits `profile.updated` after a real change,
    `profile.completed` the first time the profile reaches 100 % and `profile.preferences_changed` for investors."""
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")
    role = role_of(user)
    current = get_profile(user).profile
    cleaned = validate_fields(role, data, current=current)  # before the row lock
    with transaction.atomic():
        row = _profile_row(user, lock=True)
        details = _details_row(user, lock=True)
        before = _values(user, details, row)
        changed = [name for name, value in cleaned.items() if before.get(name) != value]
        if changed:
            _apply(user, details, row, {name: cleaned[name] for name in changed})
            details.save()
        after = _values(user, details, row)
        pct, missing = completeness.compute(role, after)
        row.completeness_pct = pct
        first_complete = pct == 100 and row.completed_at is None
        if first_complete:
            row.completed_at = timezone.now()
        row.save()
        if changed:
            events.emit(
                "profile.updated",
                {"user_id": str(user.pk), "role": role, "changed_fields": changed, "source": source},
            )
            preferences = [name for name in changed if name in PREFERENCE_FIELDS]
            if role == Role.INVESTOR and preferences:
                events.emit("profile.preferences_changed", {"user_id": str(user.pk), "changed_fields": preferences})
            logger.info("onboarding.profile_updated", user_id=str(user.pk), changed_fields=changed)
        if first_complete:
            events.emit(
                "profile.completed", {"user_id": str(user.pk), "role": role}, dedupe_key=f"profile.completed:{user.pk}"
            )
    return _view(user, after)


# --- Investor preferences (ONBD-F05) -------------------------------------------------------------------------------


@dataclass(frozen=True)
class InvestorPreferences:
    user_id: UUID
    industries: tuple[str, ...]
    stages: tuple[str, ...]
    ticket_min_minor: int | None
    ticket_max_minor: int | None
    currency: str
    risk_appetite: str | None
    updated_at: datetime


def get_investor_preferences(user: User) -> InvestorPreferences | None:
    """The investor's stated preferences, or None for non-investors and investors who set none of the six fields."""
    if user.role != Role.INVESTOR:
        return None
    row = InvestorProfile.objects.filter(user=user).first()
    if row is None:
        return None
    if not (
        row.industries
        or row.stages
        or row.ticket_min_minor is not None
        or row.ticket_max_minor is not None
        or row.risk_appetite
    ):
        return None
    return InvestorPreferences(
        user_id=user.pk,
        industries=tuple(row.industries),
        stages=tuple(row.stages),
        ticket_min_minor=row.ticket_min_minor,
        ticket_max_minor=row.ticket_max_minor,
        currency=row.currency,
        risk_appetite=row.risk_appetite or None,
        updated_at=row.updated_at,
    )


def _money(minor: int, currency: str) -> str:
    return f"{currency} {minor / 100:,.0f}"


def preferences_context(user: User) -> str | None:
    """A short neutral sentence about what the investor said they are interested in, for AI prompts.

    Context only: later modules pass it inside a `<data>` block so a panel can sort and explain. It must never be used
    to tell the investor what to invest in (LI-11)."""
    prefs = get_investor_preferences(user)
    if prefs is None:
        return None
    parts = []
    if prefs.industries:
        parts.append(f"interests: {', '.join(prefs.industries)}")
    if prefs.stages:
        parts.append(f"stages: {', '.join(s.replace('_', ' ') for s in prefs.stages)}")
    if prefs.ticket_min_minor is not None and prefs.ticket_max_minor is not None:
        low, high = _money(prefs.ticket_min_minor, prefs.currency), _money(prefs.ticket_max_minor, prefs.currency)
        parts.append(f"typical cheque {low}–{high.split(' ', 1)[1]}")
    if prefs.risk_appetite:
        parts.append(f"risk appetite: {prefs.risk_appetite}")
    return f"Stated {'; '.join(parts)}." if parts else None


def get_public_founder_profile(viewer: User, user_id: Any) -> dict[str, Any]:
    """Public founder profile for investors and peers, including their published marketplace startups (no PII)."""
    from crowdraise.startups.models import ModerationState, Startup, StartupStatus

    try:
        uid = UUID(str(user_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None

    founder = User.objects.filter(pk=uid, role=Role.FOUNDER).first()
    if founder is None:
        raise DomainError("not_found", "Not found.", 404)

    public_statuses = (StartupStatus.PUBLISHED, StartupStatus.FUNDED)
    listed = list(
        Startup.objects.filter(
            owner=founder,
            status__in=public_statuses,
            moderation_state=ModerationState.VISIBLE,
        ).order_by("-published_at", "-created_at")
    )
    if viewer.pk != founder.pk and not listed:
        raise DomainError("not_found", "Not found.", 404)

    fp = FounderProfile.objects.filter(user=founder).first()
    details = PersonalDetails.objects.filter(user=founder).first()
    return {
        "id": str(founder.pk),
        "full_name": founder.full_name,
        "role": str(founder.role),
        "country": founder.country,
        "state": details.state if details else "",
        "headline": fp.headline if fp else "",
        "background": fp.background if fp else "",
        "skills": list(fp.skills) if fp else [],
        "education": list(fp.education) if fp else [],
        "startup_history": list(fp.startup_history) if fp and fp.startup_history else [],
        "links": dict(fp.links) if fp and fp.links else {},
        "startups": [
            {
                "id": str(s.pk),
                "name": s.name,
                "tagline": s.tagline,
                "industry": s.industry,
                "stage": s.stage,
                "status": s.status,
                "funding_ask_minor": s.funding_ask_minor,
                "currency": s.currency,
                "equity_offered_pct": None if s.equity_offered_pct is None else f"{s.equity_offered_pct:.2f}",
                "has_live_poc": bool(s.live_demo_url),
                "published_at": s.published_at.isoformat().replace("+00:00", "Z") if s.published_at else None,
            }
            for s in listed
        ],
    }
