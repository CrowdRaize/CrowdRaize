"""AUTH-F03 tests (test README section 2): refresh rotation, reuse detection, sessions, logout and the purge task."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.db import connection, connections
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.auth import tasks
from crowdraise.auth.models import RefreshToken
from crowdraise.auth.tests.conftest import bearer, error_code, login, make_api, signed_in, url
from crowdraise.auth.tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db(transaction=True)

REFRESH = url("token/refresh")
LOGOUT = url("logout")
LOGOUT_ALL = url("logout-all")
SESSIONS = url("sessions")
ME = url("me")


def refresh_mobile(token: str) -> Any:
    return make_api("mobile").post(REFRESH, {"refresh_token": token}, format="json")


def mobile_login(user: User) -> str:
    return str(login(make_api("mobile"), user.email, PASSWORD).json()["refresh_token"])


def row_for(user: User) -> list[RefreshToken]:
    return list(RefreshToken.objects.filter(user=user).order_by("created_at"))


def test_auth_t15_rotation_chain() -> None:
    user = UserFactory()
    t1 = mobile_login(user)
    first = refresh_mobile(t1)
    assert first.status_code == 200
    t2 = first.json()["refresh_token"]
    second = refresh_mobile(t2)
    assert second.status_code == 200
    t3 = second.json()["refresh_token"]
    assert len({t1, t2, t3}) == 3
    assert first.json()["access_token"] and second.json()["token_type"] == "Bearer"
    rows = row_for(user)
    assert len(rows) == 3
    assert len({r.family_id for r in rows}) == 1
    old1, old2, live = rows
    assert old1.revoked_reason == old2.revoked_reason == "rotated"
    assert old1.replaced_by_id == old2.pk
    assert old2.replaced_by_id == live.pk
    assert live.revoked_at is None
    assert live.family_started_at == old1.family_started_at


def test_auth_t16_reuse_revokes_the_family_and_alerts(
    mailbox: Any, drain: Any, outbox_types: Any, audit_rows: Any
) -> None:
    user = UserFactory()
    t1 = mobile_login(user)
    t2 = refresh_mobile(t1).json()["refresh_token"]
    t3 = refresh_mobile(t2).json()["refresh_token"]
    reuse = refresh_mobile(t1)
    assert reuse.status_code == 401
    assert error_code(reuse) == "refresh_reuse_detected"
    assert all(r.revoked_at is not None for r in row_for(user))  # committed: read through a plain query
    assert row_for(user)[-1].revoked_reason == "reuse_detected"
    after = refresh_mobile(t3)
    assert after.status_code == 401
    assert error_code(after) == "invalid_refresh_token"
    assert outbox_types().count("auth.refresh_reuse_detected") == 1
    assert len(audit_rows("auth.refresh_reuse_detected")) == 1
    drain()
    assert mailbox.subjects(user.email) == ["Security alert: session reuse"]


def test_auth_t17_two_concurrent_refreshes_with_one_token() -> None:
    user = UserFactory()
    token = mobile_login(user)
    barrier = threading.Barrier(2)

    def attempt() -> int:
        try:
            barrier.wait(timeout=10)
            return int(refresh_mobile(token).status_code)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(f.result() for f in [pool.submit(attempt), pool.submit(attempt)])
    assert statuses == [200, 401]
    assert all(r.revoked_at is not None for r in row_for(user))


def test_auth_t18_web_refresh_uses_the_cookie(api: Any) -> None:
    user = UserFactory()
    login(api, user.email, PASSWORD)
    old_cookie = api.cookies["cr_refresh"].value
    response = api.post(REFRESH, {}, format="json")
    assert response.status_code == 200
    assert "refresh_token" not in response.json()
    new_cookie = response.cookies["cr_refresh"]
    assert new_cookie.value and new_cookie.value != old_cookie
    assert new_cookie["httponly"]


def test_auth_t18_web_refresh_without_the_client_header_is_a_400() -> None:
    user = UserFactory()
    web = make_api("web")
    login(web, user.email, PASSWORD)
    bare = make_api(None)
    bare.cookies = web.cookies
    response = bare.post(REFRESH, {}, format="json")
    assert response.status_code == 400
    assert error_code(response) == "validation_error"


def test_auth_t18_expired_refresh_token_clears_the_cookie(api: Any) -> None:
    user = UserFactory()
    login(api, user.email, PASSWORD)
    with time_machine.travel(timezone.now() + timedelta(days=14, seconds=1), tick=False):
        response = api.post(REFRESH, {}, format="json")
    assert response.status_code == 401
    assert error_code(response) == "invalid_refresh_token"
    cleared = response.cookies["cr_refresh"]
    assert cleared.value == ""
    assert cleared["max-age"] == 0


@pytest.mark.parametrize("body", [{}, {"refresh_token": "nope"}, {"refresh_token": ""}])
def test_auth_t18_unknown_or_missing_token_is_invalid(body: dict[str, Any]) -> None:
    response = make_api("mobile").post(REFRESH, body, format="json")
    assert response.status_code == 401
    assert error_code(response) == "invalid_refresh_token"


def test_auth_t19_session_list_and_revoke() -> None:
    user = UserFactory()
    first, first_body = signed_in(user.email, PASSWORD, "web")
    second, second_body = signed_in(user.email, PASSWORD, "mobile")
    listing = first.get(SESSIONS)
    assert listing.status_code == 200
    results = listing.json()["results"]
    assert len(results) == 2
    assert sorted(r["current"] for r in results) == [False, True]
    other = next(r for r in results if not r["current"])
    assert set(other) >= {"id", "user_agent", "ip", "created_at", "last_used_at", "current", "mfa"}
    assert first.delete(f"{SESSIONS}/{other['id']}").status_code == 204
    assert refresh_mobile(second_body["refresh_token"]).status_code == 401
    assert len(first.get(SESSIONS).json()["results"]) == 1
    assert first.delete(f"{SESSIONS}/{uuid.uuid4()}").status_code == 404
    stranger = UserFactory()
    _, _ = signed_in(stranger.email, PASSWORD, "mobile")
    stranger_family = RefreshToken.objects.get(user=stranger).family_id
    foreign = first.delete(f"{SESSIONS}/{stranger_family}")
    assert foreign.status_code == 404
    assert error_code(foreign) == "not_found"
    assert RefreshToken.objects.get(user=stranger).revoked_at is None
    assert first_body["access_token"]


def test_auth_t19_sessions_need_a_token() -> None:
    assert make_api().get(SESSIONS).status_code == 401
    assert make_api().delete(f"{SESSIONS}/{uuid.uuid4()}").status_code == 401


def test_auth_t20_logout(api: Any) -> None:
    user = UserFactory()
    login(api, user.email, PASSWORD)
    family = RefreshToken.objects.get(user=user).family_id
    response = api.post(LOGOUT, {}, format="json")
    assert response.status_code == 204
    assert response.cookies["cr_refresh"]["max-age"] == 0
    assert all(r.revoked_at is not None for r in RefreshToken.objects.filter(family_id=family))
    assert api.post(REFRESH, {}, format="json").status_code == 401
    unknown = make_api("mobile").post(LOGOUT, {"refresh_token": "never-issued"}, format="json")
    assert unknown.status_code == 204


def test_auth_t20_logout_all(realtime: Any, audit_rows: Any) -> None:
    user = UserFactory()
    first, body = signed_in(user.email, PASSWORD, "web")
    mobile_token = mobile_login(user)
    before = User.objects.get(pk=user.pk).token_version
    response = first.post(LOGOUT_ALL, {}, format="json")
    assert response.status_code == 204
    assert User.objects.get(pk=user.pk).token_version == before + 1
    assert all(r.revoked_at is not None for r in row_for(user))
    old_access = bearer(make_api(), body["access_token"]).get(ME)
    assert old_access.status_code == 401
    assert error_code(old_access) == "token_revoked"
    assert refresh_mobile(mobile_token).status_code == 401
    realtime.assert_any_call(f"user:{user.pk}", "session.revoked", {"reason": "logout_all"})
    assert len(audit_rows("auth.logout_all")) == 1


def test_auth_t20_logout_all_needs_a_token() -> None:
    assert make_api().post(LOGOUT_ALL, {}, format="json").status_code == 401


def test_auth_t21_purge_task() -> None:
    user = UserFactory()
    now = timezone.now()
    ancient_revoked = RefreshToken.objects.create(
        user=user,
        family_id=uuid.uuid4(),
        token_hash="a" * 64,
        family_started_at=now,
        expires_at=now + timedelta(days=5),
        revoked_at=now - timedelta(days=31),
        revoked_reason="logout",
    )
    ancient_expired = RefreshToken.objects.create(
        user=user,
        family_id=uuid.uuid4(),
        token_hash="b" * 64,
        family_started_at=now,
        expires_at=now - timedelta(days=31),
    )
    recent_revoked = RefreshToken.objects.create(
        user=user,
        family_id=uuid.uuid4(),
        token_hash="c" * 64,
        family_started_at=now,
        expires_at=now + timedelta(days=5),
        revoked_at=now - timedelta(days=29),
        revoked_reason="logout",
    )
    live = RefreshToken.objects.create(
        user=user,
        family_id=uuid.uuid4(),
        token_hash="d" * 64,
        family_started_at=now,
        expires_at=now + timedelta(days=5),
    )
    assert tasks.purge_refresh_tokens() == 2
    remaining = set(RefreshToken.objects.values_list("pk", flat=True))
    assert remaining == {recent_revoked.pk, live.pk}
    assert ancient_revoked.pk not in remaining and ancient_expired.pk not in remaining
    assert connection.vendor == "postgresql"
