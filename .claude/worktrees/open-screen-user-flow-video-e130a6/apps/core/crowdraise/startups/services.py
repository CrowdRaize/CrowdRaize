"""Startup services (PITCH-F01). Import as `from crowdraise.startups import services as startups`."""

import uuid
from typing import Any
from urllib.parse import urlparse

from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.utils.text import slugify

from crowdraise.accounts.models import Role, User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.notifications.services import notify
from crowdraise.onboarding.constants import INDUSTRIES, STAGES
from crowdraise.platform.errors import DomainError
from crowdraise.startups.models import PUBLIC_STATUSES, ModerationState, ProjectContext, Startup, StartupStatus

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    StartupStatus.DRAFT: frozenset({StartupStatus.PITCHING}),
    StartupStatus.PITCHING: frozenset({StartupStatus.READY}),
    StartupStatus.READY: frozenset({StartupStatus.PUBLISHED}),
    StartupStatus.PUBLISHED: frozenset({StartupStatus.FUNDED, StartupStatus.CLOSED}),
    StartupStatus.FUNDED: frozenset({StartupStatus.CLOSED}),
    StartupStatus.CLOSED: frozenset(),
}
EDITABLE_FIELDS = ("name", "tagline", "industry", "stage")
SLUG_ATTEMPTS = 5


def _validation(field: str, message: str) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": {field: [message]}})


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    out = dict(data)
    if "name" in out:
        out["name"] = str(out["name"]).strip()
        if not 2 <= len(out["name"]) <= 80:
            raise _validation("name", "Must be 2 to 80 characters.")
    if "tagline" in out:
        out["tagline"] = str(out["tagline"] or "").strip()
        if len(out["tagline"]) > 140:
            raise _validation("tagline", "Must be at most 140 characters.")
    if "industry" in out and out["industry"] not in INDUSTRIES:
        raise _validation("industry", "Not a valid industry.")
    if "stage" in out and out["stage"] not in STAGES:
        raise _validation("stage", "Not a valid stage.")
    return out


def _slug_for(name: str, attempt: int) -> str:
    base = slugify(name)[:90] or "startup"
    return base if attempt == 0 else f"{base}-{attempt + 1}"


def _free_slug(name: str, *, exclude: uuid.UUID | None = None) -> str:
    base = _slug_for(name, 0)
    rows = Startup.objects.filter(Q(slug=base) | Q(slug__regex=rf"^{base}-[0-9]+$"))
    if exclude is not None:
        rows = rows.exclude(pk=exclude)
    taken = set(rows.values_list("slug", flat=True))
    n = 0
    while _slug_for(name, n) in taken:
        n += 1
    return _slug_for(name, n)


def create_startup(owner: User, data: dict[str, Any]) -> Startup:
    clean = _clean(data)
    if clean.get("currency", "USD") != "USD":
        raise _validation("currency", "Only USD is supported.")
    for attempt in range(SLUG_ATTEMPTS):
        try:
            with transaction.atomic():
                startup = Startup.objects.create(
                    owner=owner,
                    name=clean["name"],
                    slug=_free_slug(clean["name"]),
                    tagline=clean.get("tagline", ""),
                    industry=clean["industry"],
                    stage=clean["stage"],
                )
                audit.record(
                    actor=owner,
                    action="startup.created",
                    target_type="startup",
                    target_id=startup.pk,
                    data={"industry": startup.industry, "stage": startup.stage},
                )
            return startup
        except IntegrityError:
            if attempt == SLUG_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def update_startup(startup: Startup, data: dict[str, Any], *, version: int, actor: User) -> Startup:
    clean = _clean(data)
    changed = [f for f in EDITABLE_FIELDS if f in clean and clean[f] != getattr(startup, f)]
    with transaction.atomic():
        for field in changed:
            setattr(startup, field, clean[field])
        if "name" in changed and startup.published_at is None:
            startup.slug = _free_slug(startup.name, exclude=startup.pk)
            changed.append("slug")
        startup.save_with_version(version, update_fields=changed or ["name"])
        if changed:
            events.emit(
                "startup.updated",
                {"startup_id": str(startup.pk), "changed_fields": [f for f in changed if f != "slug"]},
            )
    return startup


def delete_startup(startup: Startup, *, actor: User) -> None:
    if startup.status != StartupStatus.DRAFT:
        raise DomainError("startup_not_draft", "Only a draft startup can be deleted.", 409)
    with transaction.atomic():
        audit.record(actor=actor, action="startup.deleted", target_type="startup", target_id=startup.pk)
        startup.delete()


def set_status(startup: Startup, to: str, *, actor: Any, reason: str = "") -> Startup:
    current = startup.status
    if to not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise DomainError("illegal_transition", "That status change is not allowed.", 409, {"from": current, "to": to})
    with transaction.atomic():
        startup.status = to
        startup.save_with_version(startup.version, update_fields=["status"])
        audit.record(
            actor=actor,
            action="startup.status_changed",
            target_type="startup",
            target_id=startup.pk,
            before={"status": current},
            after={"status": to},
            reason=reason or None,
        )
        events.emit(
            "startup.status_changed",
            {"startup_id": str(startup.pk), "from": current, "to": to},
            dedupe_key=f"startup-status:{startup.pk}:{startup.version}",
        )
    return startup


def set_moderation(
    startup: Startup, state: str, *, actor: Any, reason: str, case_id: uuid.UUID | None = None
) -> Startup:
    if state not in ModerationState.values:
        raise _validation("state", "Must be visible, hidden or removed.")
    if not 10 <= len(reason or "") <= 500:
        raise _validation("reason", "Must be 10 to 500 characters.")
    before = startup.moderation_state
    with transaction.atomic():
        startup.moderation_state = state
        startup.moderation_case_id = case_id
        startup.save_with_version(startup.version, update_fields=["moderation_state", "moderation_case_id"])
        audit.record(
            actor=actor,
            action="startup.moderation_changed",
            target_type="startup",
            target_id=startup.pk,
            before={"moderation_state": before},
            after={"moderation_state": state},
            reason=reason,
            data={"case_id": str(case_id) if case_id else None},
        )
        notify(
            startup.owner_id,
            "moderation.decided",
            body=f"An admin changed the visibility of your startup {startup.name} to {state}.",
            payload={"startup_id": str(startup.pk), "state": state},
            path=f"/startups/{startup.pk}/edit",
            dedupe_key=f"startup-moderation:{startup.pk}:{startup.version}",
        )
        events.emit(
            "startup.moderation_changed",
            {"startup_id": str(startup.pk), "from": before, "to": state},
            dedupe_key=f"startup-moderation-evt:{startup.pk}:{startup.version}",
        )
    return startup


def set_live_demo_url(startup: Startup, url: str | None, *, actor: Any = None) -> Startup:
    if url is not None:
        parsed = urlparse(url)
        is_local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}
        if len(url) > 500 or not parsed.netloc or (parsed.scheme != "https" and not is_local_http):
            raise _validation("live_demo_url", "Must be an https URL of at most 500 characters.")
    with transaction.atomic():
        startup.live_demo_url = url
        startup.save_with_version(startup.version, update_fields=["live_demo_url"])
        events.emit(
            "startup.updated",
            {"startup_id": str(startup.pk), "changed_fields": ["live_demo_url"]},
            dedupe_key=f"startup-demo:{startup.pk}:{startup.version}",
        )
    return startup


def visible_to(user: User) -> QuerySet[Startup]:
    if user.role == Role.ADMIN:
        return Startup.objects.all()
    public = Q(status__in=PUBLIC_STATUSES, moderation_state=ModerationState.VISIBLE)
    return Startup.objects.filter(Q(owner=user) | public)


def get_for_viewer(user: User, startup_id: Any) -> Startup:
    startup = visible_to(user).filter(pk=startup_id).first() if _is_uuid(startup_id) else None
    if startup is None:
        raise DomainError("not_found", "Not found.", 404)
    return startup


def get_owned(user: User, startup_id: Any) -> Startup:
    startup = Startup.objects.filter(pk=startup_id, owner=user).first() if _is_uuid(startup_id) else None
    if startup is None:
        raise DomainError("not_found", "Not found.", 404)
    return startup


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def get_context(startup_id: Any, version: int | None = None) -> "ProjectContext | None":
    from crowdraise.startups import context

    return context.get_context(startup_id, version)


def get_public_view(user: User, startup_id: Any) -> dict[str, Any]:
    from crowdraise.startups import public

    return public.get_public_view(user, startup_id)


def is_team_member(user: User, startup: Startup) -> bool:
    from crowdraise.poc.members import is_team_member as _poc_is_team_member

    return _poc_is_team_member(user, startup)
