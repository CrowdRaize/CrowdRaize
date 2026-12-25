"""Permission classes: authentication, the access gate and role checks. Roles and status are read from the database."""

from typing import TYPE_CHECKING
from uuid import UUID

from django.core.exceptions import ObjectDoesNotExist
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.auth.mfa import mfa_required
from crowdraise.auth.models import PERMISSION_AREAS, AdminProfile, effective_permissions
from crowdraise.auth.next_step import resolve_next_step
from crowdraise.auth.sessions import family_has_mfa
from crowdraise.platform.errors import DomainError

if TYPE_CHECKING:  # importing DRF views here would be circular: DRF imports this module for its default permissions
    from rest_framework.views import APIView

API_PREFIX = "/api/v1"
GATE_ALLOWED_PREFIXES = ("/auth/", "/onboarding/", "/files/", "/notifications/", "/mobile/", "/jobs/")
NOT_ACTIVE_MESSAGE = "Finish setting up your account to use this."
FORBIDDEN_ROLE_MESSAGE = "Your account type can't do this."


def _signed_in_user(request: Request) -> User:
    user = request.user
    if user is None or not user.is_authenticated:
        raise NotAuthenticated()
    return user


def _gate_allows(request: Request, view: "APIView") -> bool:
    if getattr(view, "gate_exempt", False):
        return True
    path = request.path_info
    path = path[len(API_PREFIX) :] if path.startswith(API_PREFIX) else path
    return path.startswith(GATE_ALLOWED_PREFIXES)


class IsAuthenticatedAnyStatus(BasePermission):
    """A signed-in user of any status (no access gate)."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        _signed_in_user(request)
        return True


class IsActiveUser(BasePermission):
    """Signed in (else 401) and, unless the view or path is open to unfinished accounts, `active` (else 403)."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        user = _signed_in_user(request)
        if user.status == UserStatus.ACTIVE or _gate_allows(request, view):
            return True
        raise DomainError(
            "account_not_active",
            NOT_ACTIVE_MESSAGE,
            403,
            {"status": user.status, "next_step": resolve_next_step(user)},
        )


def HasRole(*roles: str) -> type[BasePermission]:  # noqa: N802 - a class factory, used like a class
    """A permission class that needs the user's role (from the database) to be one of `roles`."""
    allowed = frozenset(str(role) for role in roles)

    class _HasRole(BasePermission):
        def has_permission(self, request: Request, view: "APIView") -> bool:
            user = _signed_in_user(request)
            if user.role not in allowed:
                raise DomainError("forbidden_role", FORBIDDEN_ROLE_MESSAGE, 403)
            return True

    _HasRole.__name__ = _HasRole.__qualname__ = f"HasRole({', '.join(sorted(allowed))})"
    return _HasRole


def admin_profile_of(user: User) -> AdminProfile | None:
    """The user's admin profile when they are an admin with one, else None."""
    if user.role != Role.ADMIN:
        return None
    try:
        return user.admin_profile
    except ObjectDoesNotExist:
        return None


def _forbidden(message: str = FORBIDDEN_ROLE_MESSAGE) -> DomainError:
    return DomainError("forbidden_role", message, 403)


class IsAdmin(BasePermission):
    """An admin with an active profile; any permission area. Endpoints of one area use `HasAdminPermission(area)`."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        user = _signed_in_user(request)
        profile = admin_profile_of(user)
        if profile is None or profile.deactivated_at is not None:
            raise _forbidden()
        return True


def HasAdminPermission(area: str) -> type[BasePermission]:  # noqa: N802 - a class factory, used like a class
    """An admin whose profile grants `area` (a Super Admin has every area)."""
    if area not in PERMISSION_AREAS:
        raise ValueError(f"unknown admin permission area {area!r}")

    class _HasAdminPermission(BasePermission):
        def has_permission(self, request: Request, view: "APIView") -> bool:
            user = _signed_in_user(request)
            profile = admin_profile_of(user)
            if profile is None or area not in effective_permissions(profile):
                raise _forbidden(f"You don't have the {area} permission.")
            return True

    _HasAdminPermission.__name__ = _HasAdminPermission.__qualname__ = f"HasAdminPermission({area})"
    return _HasAdminPermission


class IsSuperAdmin(BasePermission):
    """An active Super Admin."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        user = _signed_in_user(request)
        profile = admin_profile_of(user)
        if profile is None or profile.deactivated_at is not None or not profile.is_super_admin:
            raise _forbidden()
        return True


class RequiresMfa(BasePermission):
    """The request's session (refresh family) passed the second factor, and is still live. Checked in the database on
    every request, so a revoked session loses admin access at once; one query, remembered on the request."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        _signed_in_user(request)
        passed = getattr(request, "_mfa_session", None)
        if passed is None:
            claims = request.auth if isinstance(request.auth, dict) else {}
            passed = bool(claims.get("fam")) and family_has_mfa(UUID(str(claims["fam"])))
            request._mfa_session = passed  # type: ignore[attr-defined]
        if not passed:
            raise mfa_required()
        return True


# Every admin endpoint uses these (AUTH-F10 areas are added per view): a signed-in active admin whose session passed
# the second factor. The order matters: a non-admin must hear `forbidden_role`, not `mfa_required`.
ADMIN_BASE_PERMISSIONS: tuple[type[BasePermission], ...] = (IsActiveUser, IsAdmin, RequiresMfa)
