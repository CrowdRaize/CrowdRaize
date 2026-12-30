"""Startup team membership access helpers and member management services (POC-F03)."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When

from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.auth.permissions import FORBIDDEN_ROLE_MESSAGE
from crowdraise.events import services as events
from crowdraise.notifications.services import notify
from crowdraise.platform.errors import DomainError
from crowdraise.poc.models import StartupMember, StartupMemberRole
from crowdraise.startups.models import Startup, StartupStatus

MAX_EDITORS = 10
INVITE_ACCEPTED_MESSAGE = "If that person has an active CrowdRaise account, they have been invited."


def _is_uuid(value: Any) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, TypeError):
        return False
    return True


def ensure_owner(startup: Startup) -> StartupMember | None:
    """Lazily create the owner StartupMember row if missing."""
    if not startup.pk or not startup.owner_id:
        return None
    existing = StartupMember.objects.filter(startup=startup, user_id=startup.owner_id).first()
    if existing is not None:
        if existing.role != StartupMemberRole.OWNER:
            existing.role = StartupMemberRole.OWNER
            existing.save(update_fields=["role", "updated_at"])
        return existing
    try:
        with transaction.atomic():
            member, _ = StartupMember.objects.get_or_create(
                startup=startup,
                user_id=startup.owner_id,
                defaults={"role": StartupMemberRole.OWNER, "invited_by": None},
            )
            return member
    except IntegrityError:
        return StartupMember.objects.filter(startup=startup, user_id=startup.owner_id).first()


def is_owner(user: User | Any, startup: Startup) -> bool:
    """Return True if `user` is an active user and the owner of `startup`."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    ensure_owner(startup)
    return bool(startup.owner_id == user.pk)


def is_team_member(user: User | Any, startup: Startup) -> bool:
    """Return True if `user` is active and either the owner or an editor of `startup`."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "status", None) != UserStatus.ACTIVE:
        return False
    ensure_owner(startup)
    if startup.owner_id == user.pk:
        return True
    return StartupMember.objects.filter(startup=startup, user_id=user.pk).exists()


def team_ids(startup: Startup) -> list[UUID]:
    """Return active user UUIDs of all team members (owner + active editors) of `startup`."""
    ensure_owner(startup)
    ids = list(
        StartupMember.objects.filter(startup=startup, user__status=UserStatus.ACTIVE)
        .order_by("created_at", "id")
        .values_list("user_id", flat=True)
    )
    if startup.owner_id not in ids and User.objects.filter(pk=startup.owner_id, status=UserStatus.ACTIVE).exists():
        ids.insert(0, startup.owner_id)
    return ids


def studio_startups(user: User | Any) -> QuerySet[Startup]:
    """Return startups where an active `user` is owner or editor (for dashboard Studio links)."""
    if user is None or not getattr(user, "is_authenticated", False):
        return Startup.objects.none()
    if getattr(user, "status", None) != UserStatus.ACTIVE:
        return Startup.objects.none()
    return Startup.objects.filter(Q(owner_id=user.pk) | Q(poc_members__user_id=user.pk)).distinct()


def get_startup_for_team(user: User, startup_id: Any) -> Startup:
    """Return `Startup` if `user` is an active team member; else raise 404 `not_found`."""
    startup = Startup.objects.filter(pk=startup_id).first() if _is_uuid(startup_id) else None
    if startup is None or not is_team_member(user, startup):
        raise DomainError("not_found", "Not found.", 404)
    return startup


def list_members(user: User, startup_id: Any) -> list[dict[str, Any]]:
    """List startup team members; includes email addresses only when caller is the owner."""
    startup = get_startup_for_team(user, startup_id)
    caller_is_owner = is_owner(user, startup)
    rows = (
        StartupMember.objects.filter(startup=startup)
        .select_related("user")
        .annotate(
            role_order=Case(
                When(role=StartupMemberRole.OWNER, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by("role_order", "created_at", "id")
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = {
            "user_id": str(row.user_id),
            "full_name": row.user.full_name,
            "role": row.role,
            "joined_at": row.created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if caller_is_owner:
            item["email"] = row.user.email
        results.append(item)
    return results


def invite_member(actor: User, startup_id: Any, email: str) -> dict[str, str]:
    """Invite an active user by email as a PoC Studio editor (owner only, no email enumeration)."""
    startup = get_startup_for_team(actor, startup_id)
    if not is_owner(actor, startup):
        raise DomainError("forbidden_role", FORBIDDEN_ROLE_MESSAGE, 403)
    if startup.status == StartupStatus.CLOSED:
        raise DomainError("illegal_transition", "Cannot invite members to a closed startup.", 409)

    normalized_email = email.strip().lower()

    with transaction.atomic():
        locked_startup = Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        ensure_owner(locked_startup)

        # Always perform both user lookup and existing-team lookup so timing does not leak existence.
        candidate = User.objects.filter(email=normalized_email).first()
        existing_members = list(StartupMember.objects.filter(startup=locked_startup).select_related("user"))
        already_member = any(m.user.email.lower() == normalized_email for m in existing_members)
        editor_count = sum(1 for m in existing_members if m.role == StartupMemberRole.EDITOR)

        if not already_member and editor_count >= MAX_EDITORS:
            raise DomainError(
                "member_limit_reached",
                f"A startup can have at most {MAX_EDITORS} editors.",
                409,
                {"max_editors": MAX_EDITORS},
            )

        if (
            candidate is not None
            and candidate.status == UserStatus.ACTIVE
            and candidate.pk != locked_startup.owner_id
            and not already_member
        ):
            member = StartupMember.objects.create(
                startup=locked_startup,
                user=candidate,
                role=StartupMemberRole.EDITOR,
                invited_by=actor,
            )
            owner_name = actor.full_name or "A founder"
            notify(
                candidate.pk,
                "startup.member_invited",
                body=(
                    f"{owner_name} added you as an editor of {locked_startup.name} on CrowdRaise. "
                    "Open the PoC Studio to start editing."
                ),
                path=f"/startups/{locked_startup.pk}/poc",
                dedupe_key=f"member:{locked_startup.pk}:{candidate.pk}",
            )
            audit.record(
                actor=actor,
                action="poc.member_added",
                target_type="startup",
                target_id=locked_startup.pk,
                data={"user_id": str(candidate.pk)},
            )
            events.emit(
                "poc.member_added",
                {"startup_id": str(locked_startup.pk), "user_id": str(candidate.pk)},
                dedupe_key=f"poc-member-added:{member.pk}",
            )

    return {"message": INVITE_ACCEPTED_MESSAGE}


def remove_member(actor: User, startup_id: Any, target_user_id: Any) -> None:
    """Remove an editor from the startup team (owner, or the editor removing themselves)."""
    startup = get_startup_for_team(actor, startup_id)
    if not _is_uuid(target_user_id):
        if not is_owner(actor, startup):
            raise DomainError("forbidden_role", FORBIDDEN_ROLE_MESSAGE, 403)
        raise DomainError("not_found", "Not found.", 404)

    target_uuid = UUID(str(target_user_id))
    caller_is_owner = is_owner(actor, startup)

    if not caller_is_owner and target_uuid != actor.pk:
        raise DomainError("forbidden_role", FORBIDDEN_ROLE_MESSAGE, 403)

    if target_uuid == startup.owner_id:
        raise DomainError("cannot_remove_owner", "The startup owner cannot be removed from the team.", 409)

    with transaction.atomic():
        member = StartupMember.objects.select_for_update().filter(startup=startup, user_id=target_uuid).first()
        if member is None:
            raise DomainError("not_found", "Not found.", 404)
        if member.role == StartupMemberRole.OWNER:
            raise DomainError("cannot_remove_owner", "The startup owner cannot be removed from the team.", 409)
        member_pk = member.pk
        member.delete()
        audit.record(
            actor=actor,
            action="poc.member_removed",
            target_type="startup",
            target_id=startup.pk,
            data={"user_id": str(target_uuid)},
        )
        events.emit(
            "poc.member_removed",
            {"startup_id": str(startup.pk), "user_id": str(target_uuid)},
            dedupe_key=f"poc-member-removed:{member_pk}",
        )
