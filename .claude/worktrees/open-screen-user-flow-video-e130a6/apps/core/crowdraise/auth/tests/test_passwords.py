"""AUTH-F05 tests (test README section 3): password reset and change."""

from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.core.cache import cache
from django.utils import timezone

from crowdraise.accounts.models import User, UserStatus
from crowdraise.auth import credentials
from crowdraise.auth.models import EmailToken, RefreshToken
from crowdraise.auth.tests.conftest import (
    assert_no_secrets,
    bearer,
    error_code,
    login,
    make_api,
    signed_in,
    url,
)
from crowdraise.auth.tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db(transaction=True)

RESET = url("password/reset")
CONFIRM = url("password/reset/confirm")
CHANGE = url("password/change")
REFRESH = url("token/refresh")
ME = url("me")
NEW_PASSWORD = "a brand new passphrase 42"
LINK = "/reset-password"


def request_reset(api: Any, email: str) -> Any:
    return api.post(RESET, {"email": email}, format="json")


def confirm(api: Any, token: str, password: str = NEW_PASSWORD) -> Any:
    return api.post(CONFIRM, {"token": token, "new_password": password}, format="json")


def test_auth_t27_reset_request_answers_the_same_for_everyone(api: Any, mailbox: Any) -> None:
    known = UserFactory(email="known@example.com")
    UserFactory(email="frozen@example.com", suspended=True)
    UserFactory(email="gone@example.com", deactivated=True)
    answers = [
        request_reset(api, email)
        for email in ("known@example.com", "nobody@example.com", "frozen@example.com", "gone@example.com")
    ]
    assert {r.status_code for r in answers} == {202}
    assert {r.content for r in answers} == {answers[0].content}
    assert answers[0].json() == {"message": credentials.RESET_MESSAGE}
    assert len(mailbox.link_tokens(known.email, LINK)) == 1
    for silent in ("nobody@example.com", "frozen@example.com", "gone@example.com"):
        assert mailbox.to(silent) == []


def test_auth_t27_at_most_three_reset_emails_an_hour(api: Any, mailbox: Any) -> None:
    UserFactory(email="busy@example.com")
    for _ in range(4):
        assert request_reset(api, "busy@example.com").status_code == 202
    assert len(mailbox.link_tokens("busy@example.com", LINK)) == 3
    cache.clear()  # the hourly counter lives in Redis; clearing it is the hour passing
    request_reset(api, "busy@example.com")
    assert len(mailbox.link_tokens("busy@example.com", LINK)) == 4


def test_auth_t27_a_new_link_kills_the_previous_one(api: Any, mailbox: Any) -> None:
    UserFactory(email="twice@example.com")
    request_reset(api, "twice@example.com")
    request_reset(api, "twice@example.com")
    first, second = mailbox.link_tokens("twice@example.com", LINK)
    assert confirm(api, first).status_code == 400
    assert confirm(api, second).status_code == 200


def test_auth_t27_the_token_is_stored_hashed_and_never_logged(
    api: Any, mailbox: Any, caplog: Any, json_logs: list[dict[str, Any]]
) -> None:
    UserFactory(email="quiet@example.com")
    caplog.set_level("DEBUG")
    request_reset(api, "quiet@example.com")
    token = mailbox.last_token("quiet@example.com", LINK)
    assert not EmailToken.objects.filter(token_hash=token).exists()
    assert EmailToken.objects.filter(purpose="reset_password").count() == 1
    confirm(api, token, "weak")
    confirm(api, token)
    assert_no_secrets(caplog, json_logs, token, NEW_PASSWORD)


def test_auth_t28_weak_password_keeps_the_link_alive_then_a_strong_one_works(
    api: Any, mailbox: Any, drain: Any, audit_rows: Any
) -> None:
    user = UserFactory(email="reset@example.com")
    _, first = signed_in(user.email, PASSWORD, "mobile")
    User.objects.filter(pk=user.pk).update(failed_login_count=4, locked_until=timezone.now() + timedelta(minutes=10))
    request_reset(api, user.email)
    token = mailbox.last_token(user.email, LINK)
    weak = confirm(api, token, "short")
    assert weak.status_code == 400
    assert error_code(weak) == "weak_password"
    assert weak.json()["error"]["details"]["fields"]["new_password"]
    assert EmailToken.objects.get(purpose="reset_password").used_at is None
    ok = confirm(api, token)
    assert ok.status_code == 200
    assert ok.json() == {"message": credentials.RESET_DONE_MESSAGE}
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert user.failed_login_count == 0
    assert user.locked_until is None
    assert user.token_version == 1
    assert all(r.revoked_at is not None for r in RefreshToken.objects.filter(user=user))
    assert make_api("mobile").post(REFRESH, {"refresh_token": first["refresh_token"]}, format="json").status_code == 401
    assert login(make_api(), user.email, NEW_PASSWORD).status_code == 200
    assert login(make_api(), user.email, PASSWORD).status_code == 401
    drain()
    assert "Your password was changed" in mailbox.subjects(user.email)
    assert len(audit_rows("auth.password_reset")) == 1


def test_auth_t28_a_used_link_cannot_be_used_again(api: Any, mailbox: Any) -> None:
    user = UserFactory()
    request_reset(api, user.email)
    token = mailbox.last_token(user.email, LINK)
    assert confirm(api, token).status_code == 200
    again = confirm(api, token, "yet another passphrase 7")
    assert again.status_code == 400
    assert error_code(again) == "token_invalid"
    assert again.json()["error"]["details"]["resend_url"] == "/api/v1/auth/password/reset"


def test_auth_t28_expiry_boundary(api: Any, mailbox: Any) -> None:
    user = UserFactory()
    request_reset(api, user.email)
    token = mailbox.last_token(user.email, LINK)
    with time_machine.travel(timezone.now() + timedelta(minutes=60, seconds=1), tick=False):
        expired = confirm(api, token)
    assert expired.status_code == 400
    assert error_code(expired) == "token_invalid"
    with time_machine.travel(timezone.now() + timedelta(minutes=59), tick=False):
        assert confirm(api, token).status_code == 200


@pytest.mark.parametrize("garbage", ["nope", "x" * 43])
def test_auth_t28_unknown_tokens(api: Any, garbage: str) -> None:
    response = confirm(api, garbage)
    assert response.status_code == 400
    assert error_code(response) == "token_invalid"


def test_auth_t28_a_suspended_users_link_is_dead(api: Any, mailbox: Any) -> None:
    user = UserFactory()
    request_reset(api, user.email)
    token = mailbox.last_token(user.email, LINK)
    User.objects.filter(pk=user.pk).update(status=UserStatus.SUSPENDED)
    assert confirm(api, token).status_code == 400
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


def test_auth_t29_reset_verifies_a_pending_email_user(api: Any, mailbox: Any, outbox_types: Any) -> None:
    user = UserFactory(pending_email=True)
    request_reset(api, user.email)
    assert confirm(api, mailbox.last_token(user.email, LINK)).status_code == 200
    user.refresh_from_db()
    assert user.status == UserStatus.PENDING_ONBOARDING
    assert user.email_verified_at is not None
    assert "user.email_verified" in outbox_types()
    assert login(make_api(), user.email, NEW_PASSWORD).status_code == 200


def test_auth_t30_change_keeps_this_session_and_ends_the_others(
    mailbox: Any, drain: Any, audit_rows: Any, realtime: Any
) -> None:
    user = UserFactory()
    session_a, a = signed_in(user.email, PASSWORD, "mobile")
    session_b, b = signed_in(user.email, PASSWORD, "mobile")
    response = session_a.post(CHANGE, {"current_password": PASSWORD, "new_password": NEW_PASSWORD}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900
    new_access = body["access_token"]
    assert new_access != a["access_token"]
    assert bearer(make_api(), new_access).get(ME).status_code == 200
    kept = make_api("mobile").post(REFRESH, {"refresh_token": a["refresh_token"]}, format="json")
    assert kept.status_code == 200
    ended = make_api("mobile").post(REFRESH, {"refresh_token": b["refresh_token"]}, format="json")
    assert ended.status_code == 401
    other_access = session_b.get(ME)
    assert other_access.status_code == 401
    assert error_code(other_access) == "token_revoked"
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    drain()
    assert "Your password was changed" in mailbox.subjects(user.email)
    assert len(audit_rows("auth.password_changed")) == 1
    realtime.assert_any_call(f"user:{user.pk}", "session.revoked", {"reason": "password_changed"})


def test_auth_t30_change_needs_a_token_and_a_valid_body(api: Any) -> None:
    assert (
        api.post(CHANGE, {"current_password": PASSWORD, "new_password": NEW_PASSWORD}, format="json").status_code == 401
    )
    user = UserFactory()
    client, _ = signed_in(user.email, PASSWORD)
    assert client.post(CHANGE, {}, format="json").status_code == 400
    weak = client.post(CHANGE, {"current_password": PASSWORD, "new_password": "short"}, format="json")
    assert weak.status_code == 400
    assert error_code(weak) == "weak_password"
    assert "new_password" in weak.json()["error"]["details"]["fields"]
    user.refresh_from_db()
    assert user.check_password(PASSWORD)  # nothing changed


def test_auth_t31_wrong_current_password_five_times_locks_the_account() -> None:
    user = UserFactory()
    client, _ = signed_in(user.email, PASSWORD)
    for _ in range(4):
        response = client.post(
            CHANGE, {"current_password": "wrong wrong wrong", "new_password": NEW_PASSWORD}, format="json"
        )
        assert response.status_code == 400
        assert error_code(response) == "validation_error"
        assert "current_password" in response.json()["error"]["details"]["fields"]
    fifth = client.post(CHANGE, {"current_password": "wrong wrong wrong", "new_password": NEW_PASSWORD}, format="json")
    assert fifth.status_code == 423
    assert error_code(fifth) == "account_locked"
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
    assert login(make_api(), user.email, PASSWORD).status_code == 423  # the lock covers sign-in too


def test_auth_t31_social_only_user_has_no_password_to_change() -> None:
    user = UserFactory(social_only=True)
    import uuid

    from crowdraise.auth import jwt

    token, _ = jwt.mint_access(user, family_id=uuid.uuid4())
    response = bearer(make_api(), token).post(
        CHANGE, {"current_password": "anything at all", "new_password": NEW_PASSWORD}, format="json"
    )
    assert response.status_code == 400
    assert error_code(response) == "no_password_set"


def test_auth_t31_new_password_must_differ_from_the_current_one() -> None:
    user = UserFactory()
    client, _ = signed_in(user.email, PASSWORD)
    response = client.post(CHANGE, {"current_password": PASSWORD, "new_password": PASSWORD}, format="json")
    assert response.status_code == 400
    assert "new_password" in response.json()["error"]["details"]["fields"]
