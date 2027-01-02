"""AUTH-F04 tests (test README section 3): secure-by-default routes, the access gate, next step, roles, /auth/me."""

import re
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.permissions import AllowAny

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.auth import jwt
from crowdraise.auth.access import get_object_for_user
from crowdraise.auth.models import AdminProfile, RefreshToken
from crowdraise.auth.next_step import register_next_step_resolver, resolve_next_step, unregister_next_step_resolver
from crowdraise.auth.tests.conftest import bearer, error_code, make_api, url
from crowdraise.auth.tests.factories import AdminFactory, UserFactory
from crowdraise.platform.errors import DomainError

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.urls("crowdraise.auth.tests.urls"),
]

ME = url("me")
NOT_ACTIVE = [
    UserStatus.PENDING_EMAIL,
    UserStatus.PENDING_ONBOARDING,
    UserStatus.PENDING_VERIFICATION,
    UserStatus.REJECTED,
    UserStatus.SUSPENDED,
    UserStatus.DEACTIVATED,
]

# Every route that may be called without a token. Social sign-in, MFA and the admin invitation arrive with F06 and F11.
PUBLIC_ROUTES = {
    "mobile-config",  # the app asks whether it is too old before anyone signs in
    "health-live",
    "health-ready",
    "config",
    "webhook-accreditation",
    "webhook-payments",
    "legal-esign-webhook",  # Provider signature authentication, rather than a user bearer token.
    "schema",
    "auth-register",
    "integration-oauth-callback",
    "auth-login",
    "auth-login-mfa",
    "auth-verify-email",
    "auth-verify-email-resend",
    "auth-password-reset",
    "auth-password-reset-confirm",
    "auth-token-refresh",
    "auth-social",
    "auth-social-complete-role",
    "auth-admin-invite-accept",
    "auth-logout",
}


def client_for(user: User) -> Any:
    token, _ = jwt.mint_access(user, family_id=uuid.uuid4())
    return bearer(make_api(), token)


def walk(patterns: list[Any], prefix: str = "") -> Iterator[tuple[str, URLPattern]]:
    for item in patterns:
        if isinstance(item, URLResolver):
            yield from walk(item.url_patterns, prefix + str(item.pattern))
        elif isinstance(item, URLPattern):
            yield prefix + str(item.pattern), item


def real_routes() -> list[tuple[str, URLPattern]]:
    """The product's routes, without this test module's probes, the internal service routes and the 404 catch-all."""
    return [
        (route, pattern)
        for route, pattern in walk(get_resolver().url_patterns)
        if pattern.name and not route.startswith(("api/v1/_", "api/v1/auth/_", "internal/"))
    ]


def is_public(pattern: URLPattern) -> bool:
    view_class = getattr(pattern.callback, "cls", None)
    if view_class is None:  # plain Django view (health checks)
        return True
    return AllowAny in tuple(view_class.permission_classes)


def concrete(route: str) -> str:
    """Fill every `<uuid:name>` with a random id and every `<int:name>` with 1 so the route can be called."""
    route = re.sub(r"<uuid:\w+>", lambda _m: str(uuid.uuid4()), route)
    route = re.sub(r"<int:\w+>", "1", route)
    return "/" + route


def test_auth_t22_the_public_routes_are_exactly_the_expected_ones() -> None:
    routes = real_routes()
    assert routes, "route discovery found nothing"
    public = {pattern.name for _, pattern in routes if is_public(pattern)}
    assert public == PUBLIC_ROUTES


def test_auth_t22_every_other_route_rejects_anonymous_callers() -> None:
    client = make_api()
    checked = 0
    for route, pattern in real_routes():
        if is_public(pattern):
            continue
        view_class = pattern.callback.cls  # type: ignore[attr-defined]
        method = next(m for m in ("get", "post", "delete", "put", "patch") if hasattr(view_class, m))
        response = getattr(client, method)(concrete(route))
        assert response.status_code == 401, f"{method.upper()} /{route} answered {response.status_code}"
        assert error_code(response) == "unauthenticated", route
        assert response["WWW-Authenticate"] == "Bearer", route
        checked += 1
    assert checked >= 15


@pytest.mark.parametrize("status", NOT_ACTIVE)
def test_auth_t23_gate_blocks_unfinished_accounts(status: str) -> None:
    user = UserFactory(status=status)
    response = client_for(user).get("/api/v1/_gate-check")
    assert response.status_code == 403
    assert error_code(response) == "account_not_active"
    details = response.json()["error"]["details"]
    assert details["status"] == status
    assert "next_step" in details


@pytest.mark.parametrize("status", NOT_ACTIVE)
def test_auth_t23_gate_lets_allowed_prefixes_and_exempt_views_through(status: str) -> None:
    user = UserFactory(status=status)
    client = client_for(user)
    assert client.get("/api/v1/auth/_prefix-check").status_code == 200  # `/auth/` prefix
    assert client.get("/api/v1/_gate-exempt").status_code == 200  # gate_exempt = True
    assert client.get(ME).status_code == 200
    assert client.get("/api/v1/notifications").status_code == 200  # notification views are gate-exempt
    assert client.get("/api/v1/notifications/unread-count").status_code == 200
    assert client.get(f"/api/v1/files/{uuid.uuid4()}").status_code == 404  # reaches the view; the gate did not stop it
    assert client.get(f"/api/v1/jobs/{uuid.uuid4()}").status_code == 404


def test_auth_t23_an_active_user_passes_the_gate() -> None:
    client = client_for(UserFactory())
    assert client.get("/api/v1/_gate-check").status_code == 200


def test_auth_t23_gate_details_carry_the_next_step() -> None:
    response = client_for(UserFactory(pending_email=True)).get("/api/v1/_gate-check")
    assert response.json()["error"]["details"] == {"status": "pending_email", "next_step": "verify_email"}
    response = client_for(UserFactory(suspended=True)).get("/api/v1/_gate-check")
    assert response.json()["error"]["details"] == {"status": "suspended", "next_step": "suspended"}
    response = client_for(UserFactory(pending_onboarding=True)).get("/api/v1/_gate-check")
    assert response.json()["error"]["details"] == {
        "status": "pending_onboarding",
        "next_step": "basics",
    }  # ONBD resolver


def test_auth_t24_next_step_resolver() -> None:
    assert resolve_next_step(UserFactory(pending_email=True)) == "verify_email"
    assert resolve_next_step(UserFactory(suspended=True)) == "suspended"
    assert resolve_next_step(UserFactory()) is None
    onboarding = UserFactory(pending_onboarding=True)
    assert resolve_next_step(onboarding) == "basics"  # the ONBD wizard resolver

    def onboarding_step(user: User) -> str | None:
        return "onboarding_profile" if user.status == UserStatus.PENDING_ONBOARDING else None

    def override_everything(user: User) -> str | None:
        return "override"

    register_next_step_resolver(onboarding_step, priority=50)
    try:
        assert resolve_next_step(onboarding) == "onboarding_profile"
        assert resolve_next_step(UserFactory(pending_email=True)) == "verify_email"  # built-in (priority 0) still first
        register_next_step_resolver(override_everything, priority=-1)
        try:
            assert resolve_next_step(UserFactory(pending_email=True)) == "override"
            assert resolve_next_step(UserFactory()) == "override"
        finally:
            unregister_next_step_resolver(override_everything)
        assert resolve_next_step(UserFactory()) is None
    finally:
        unregister_next_step_resolver(onboarding_step)


def test_auth_t25_has_role() -> None:
    assert client_for(UserFactory(role=Role.FOUNDER)).get("/api/v1/_founder-only").status_code == 200
    assert client_for(UserFactory(role=Role.INVESTOR)).get("/api/v1/_founder-only").status_code == 200
    wrong = client_for(UserFactory(role=Role.ENGINEER)).get("/api/v1/_founder-only")
    assert wrong.status_code == 403
    assert error_code(wrong) == "forbidden_role"
    assert make_api().get("/api/v1/_founder-only").status_code == 401


def test_auth_t25_is_admin() -> None:
    admin = AdminFactory()
    assert client_for(admin).get("/api/v1/_admin-only").status_code == 200
    denied = client_for(UserFactory(role=Role.FOUNDER)).get("/api/v1/_admin-only")
    assert denied.status_code == 403
    assert error_code(denied) == "forbidden_role"


def test_auth_t25_role_comes_from_the_database_not_the_token() -> None:
    user = UserFactory(role=Role.FOUNDER)
    client = client_for(user)
    assert client.get("/api/v1/_admin-only").status_code == 403
    User.objects.filter(pk=user.pk).update(role=Role.ADMIN)
    assert client.get("/api/v1/_admin-only").status_code == 403  # an admin role without an admin profile is nothing
    AdminProfile.objects.create(user=user)
    assert client.get("/api/v1/_admin-only").status_code == 200  # same token, new role


def test_auth_t25_get_object_for_user_hides_other_peoples_objects() -> None:
    mine, theirs = UserFactory(), UserFactory()
    from django.utils import timezone

    def token_for(owner: User, seed: str) -> RefreshToken:
        now = timezone.now()
        return RefreshToken.objects.create(
            user=owner, family_id=uuid.uuid4(), token_hash=seed * 64, family_started_at=now, expires_at=now
        )

    own, foreign = token_for(mine, "a"), token_for(theirs, "b")
    queryset = RefreshToken.objects.all()
    assert get_object_for_user(queryset, mine, owner_field="user", pk=own.pk) == own
    for missing in (foreign.pk, uuid.uuid4()):
        with pytest.raises(DomainError) as excinfo:
            get_object_for_user(queryset, mine, owner_field="user", pk=missing)
        assert (excinfo.value.code, excinfo.value.status) == ("not_found", 404)  # the same answer for both
    scoped = RefreshToken.objects.filter(user=mine)
    assert get_object_for_user(scoped, mine, owner_field="", pk=own.pk) == own


def test_auth_t26_me_payload_and_query_count(django_assert_num_queries: Any) -> None:
    user = UserFactory(country="DE")
    client = client_for(user)
    with django_assert_num_queries(1):  # the user row, once, for authentication and the payload
        response = client.get(ME)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "id", "email", "full_name", "role", "status", "country", "email_verified_at", "next_step", "has_password",
    }  # fmt: skip
    assert body["id"] == str(user.pk)
    assert body["has_password"] is True
    assert body["next_step"] is None
    assert body["country"] == "DE"


def test_auth_t26_me_for_a_social_only_and_a_pending_user() -> None:
    social = client_for(UserFactory(social_only=True)).get(ME).json()
    assert social["has_password"] is False
    pending = client_for(UserFactory(pending_email=True)).get(ME).json()
    assert pending["next_step"] == "verify_email"
    assert pending["email_verified_at"] is None
