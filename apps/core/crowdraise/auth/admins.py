"""Admin accounts: invitation, permissions, deactivation, and the "always one Super Admin" rule (AUTH-F10)."""

import uuid
from datetime import timedelta
from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus, normalize_email_address
from crowdraise.audit import services as audit
from crowdraise.auth import mail, me, sessions, tokens
from crowdraise.auth.models import PERMISSION_AREAS, AdminProfile, EmailToken, effective_permissions
from crowdraise.auth.passwords import validate_password
from crowdraise.platform import seed
from crowdraise.platform.errors import DomainError

INVITE_TTL = timedelta(hours=72)
ACCEPTED_MESSAGE = "Your password is set. Sign in to set up your authenticator app."
STATUSES = ("active", "invited", "deactivated")


def not_found() -> DomainError:
    return DomainError("not_found", "Admin not found.", 404)


def cannot_modify_self() -> DomainError:
    return DomainError("cannot_modify_self", "You can't change your own admin account.", 403)


def last_super_admin() -> DomainError:
    return DomainError("last_super_admin", "CrowdRaise needs at least one active Super Admin.", 409)


def validate_permissions(permissions: list[str]) -> list[str]:
    unknown = sorted(set(permissions) - set(PERMISSION_AREAS))
    if unknown:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"permissions": [f"Unknown areas: {unknown}."]}}
        )
    return sorted(set(permissions))


def status_of(profile: AdminProfile) -> str:
    if profile.deactivated_at is not None:
        return "deactivated"
    return "active" if profile.user.has_usable_password() else "invited"


def describe(profile: AdminProfile) -> dict[str, Any]:
    user = profile.user
    return {
        "id": user.pk,
        "email": user.email,
        "full_name": user.full_name,
        "is_super_admin": profile.is_super_admin,
        "permissions": sorted(effective_permissions(profile))
        if profile.is_super_admin
        else sorted(profile.permissions),
        "mfa_enrolled": profile.totp_confirmed_at is not None,
        "status": status_of(profile),
        "created_by": profile.created_by_id,
        "created_at": profile.created_at,
        "deactivated_at": profile.deactivated_at,
    }


def admin_queryset(status: str | None = None) -> QuerySet[AdminProfile]:
    queryset = AdminProfile.objects.select_related("user")
    unusable: dict[str, Any] = {"user__password__startswith": "!"}  # Django marks an unusable password with "!"
    if status == "deactivated":
        queryset = queryset.filter(deactivated_at__isnull=False)
    elif status == "invited":
        queryset = queryset.filter(deactivated_at__isnull=True, **unusable)
    elif status == "active":
        queryset = queryset.filter(deactivated_at__isnull=True).exclude(**unusable)
    return queryset


def _profile(user_id: uuid.UUID, *, lock: bool = False) -> AdminProfile:
    queryset = AdminProfile.objects.select_related("user")
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    try:
        return queryset.get(user_id=user_id)
    except ObjectDoesNotExist:
        raise not_found() from None


def _lock_active_super_admins() -> list[AdminProfile]:
    """Lock every active Super Admin row, always in the same order, so two parallel changes take turns."""
    return list(
        AdminProfile.objects.select_for_update(of=("self",))
        .filter(is_super_admin=True, deactivated_at__isnull=True)
        .order_by("pk")
    )


def create_profile_for(user: User, *, is_super: bool, created_by: User | None) -> AdminProfile:
    return AdminProfile.objects.create(user=user, is_super_admin=is_super, permissions=[], created_by=created_by)


def _on_admin_created(user: User, is_super: bool) -> None:
    """`createadmin` hook (PLAT-F19)."""
    create_profile_for(user, is_super=is_super, created_by=None)


def register() -> None:
    if _on_admin_created not in seed.admin_created_hooks:
        seed.admin_created_hooks.append(_on_admin_created)


def invite(
    caller: User, *, email: str, full_name: str, is_super_admin: bool, permissions: list[str], reason: str
) -> AdminProfile:
    areas = validate_permissions(permissions)
    email = normalize_email_address(email)
    with transaction.atomic():
        if User.objects.filter(email=email).exists():
            raise DomainError("email_in_use", "This email already belongs to an account.", 409)
        user = User.objects.create_user(
            email, None, role=Role.ADMIN, status=UserStatus.ACTIVE, full_name=full_name.strip(), is_staff=False
        )
        profile = AdminProfile.objects.create(
            user=user, is_super_admin=is_super_admin, permissions=areas, created_by=caller
        )
        raw = tokens.issue_email_token(user, EmailToken.Purpose.ADMIN_INVITE, INVITE_TTL)
        mail.send_token_email(user, EmailToken.Purpose.ADMIN_INVITE, raw)
        events.emit(
            "admin.created",
            {"user_id": str(user.pk), "super": is_super_admin, "via": "invite"},
            dedupe_key=f"admin.created:{user.pk}",
        )
        audit.record(
            actor=caller,
            action="admin.created",
            target_type="user",
            target_id=user.pk,
            data={"user_id": str(user.pk), "super": is_super_admin, "via": "invite"},
            after={"is_super_admin": is_super_admin, "permissions": areas},
            reason=reason,
        )
    return profile


def resend_invite(caller: User, user_id: uuid.UUID, reason: str) -> AdminProfile:
    with transaction.atomic():
        profile = _profile(user_id, lock=True)
        if profile.deactivated_at is not None or profile.user.has_usable_password():
            raise DomainError("already_accepted", "This invitation was already accepted.", 409)
        raw = tokens.issue_email_token(profile.user, EmailToken.Purpose.ADMIN_INVITE, INVITE_TTL)
        mail.send_token_email(profile.user, EmailToken.Purpose.ADMIN_INVITE, raw)
        audit.record(actor=caller, action="admin.invite_resent", target_type="user", target_id=user_id, reason=reason)
    return profile


def update(
    caller: User, user_id: uuid.UUID, *, permissions: list[str] | None, is_super_admin: bool | None, reason: str
) -> AdminProfile:
    if caller.pk == user_id:
        raise cannot_modify_self()
    areas = validate_permissions(permissions) if permissions is not None else None
    with transaction.atomic():
        supers = _lock_active_super_admins()
        profile = _profile(user_id, lock=True)
        if profile.deactivated_at is not None:
            raise DomainError("admin_deactivated", "This admin is deactivated.", 409)
        before = {"is_super_admin": profile.is_super_admin, "permissions": sorted(profile.permissions)}
        demoting = profile.is_super_admin and is_super_admin is False
        if demoting and len(supers) <= 1:
            raise last_super_admin()
        if areas is not None:
            profile.permissions = areas
        if is_super_admin is not None:
            profile.is_super_admin = is_super_admin
        profile.save(update_fields=["permissions", "is_super_admin", "updated_at"])
        audit.record(
            actor=caller,
            action="admin.updated",
            target_type="user",
            target_id=user_id,
            before=before,
            after={"is_super_admin": profile.is_super_admin, "permissions": sorted(profile.permissions)},
            reason=reason,
        )
    return profile


def deactivate(caller: User, user_id: uuid.UUID, reason: str) -> AdminProfile:
    if caller.pk == user_id:
        raise cannot_modify_self()
    with transaction.atomic():
        supers = _lock_active_super_admins()
        profile = _profile(user_id, lock=True)
        if profile.deactivated_at is not None:
            raise DomainError("admin_deactivated", "This admin is already deactivated.", 409)
        if profile.is_super_admin and len(supers) <= 1:
            raise last_super_admin()
        profile.deactivated_at = timezone.now()
        profile.save(update_fields=["deactivated_at", "updated_at"])
        sessions.revoke_all(profile.user, "admin_deactivated")
        audit.record(
            actor=caller,
            action="admin.deactivated",
            target_type="user",
            target_id=user_id,
            before={"status": status_of_before(profile)},
            after={"status": "deactivated"},
            reason=reason,
        )
    return profile


def status_of_before(profile: AdminProfile) -> str:
    return "active" if profile.user.has_usable_password() else "invited"


def accept_invite(raw_token: str, password: str) -> None:
    with transaction.atomic():
        user = tokens.consume_email_token(raw_token, EmailToken.Purpose.ADMIN_INVITE)
        profile = AdminProfile.objects.filter(user=user).first()
        if profile is None or profile.deactivated_at is not None or user.role != Role.ADMIN:
            raise tokens.token_invalid(EmailToken.Purpose.ADMIN_INVITE)
        validate_password(password, email=user.email)
        user.set_password(password)
        user.email_verified_at = timezone.now()
        user.save(update_fields=["password", "email_verified_at", "updated_at"])
        audit.record(actor=user, action="admin.invite_accepted", target_type="user", target_id=user.pk)


def me_block(user: User) -> dict[str, Any]:
    """The `admin` part of `GET /auth/me`; empty for everyone else."""
    try:
        profile = user.admin_profile if user.role == Role.ADMIN else None
    except ObjectDoesNotExist:
        profile = None
    if profile is None:
        return {}
    return {
        "admin": {
            "is_super_admin": profile.is_super_admin,
            "permissions": sorted(effective_permissions(profile)),
            "mfa_enrolled": profile.totp_confirmed_at is not None,
            "mfa_session": me.mfa_session_of(user),
        }
    }
