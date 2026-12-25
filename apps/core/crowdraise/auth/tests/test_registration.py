"""AUTH-F01 tests (test README section 2): registration, email verification and resend."""

from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.core.cache import cache
from django.utils import timezone

from crowdraise.accounts.models import User, UserStatus
from crowdraise.auth import registration, tokens
from crowdraise.auth.models import EmailToken
from crowdraise.auth.tests.conftest import assert_rows_have_no_pii, error_code, url
from crowdraise.auth.tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db(transaction=True)  # link emails and notifications fire on commit

REGISTER = url("register")
VERIFY = url("verify-email")
RESEND = url("verify-email/resend")


def register(api: Any, email: str = "ada@example.com", **over: Any) -> Any:
    body = {"email": email, "password": PASSWORD, "full_name": "Ada Lovelace", **over}
    return api.post(REGISTER, body, format="json")


def test_auth_t01_register_creates_an_unassigned_account(
    api: Any, mailbox: Any, outbox_types: Any, audit_rows: Any
) -> None:
    response = register(api)
    assert response.status_code == 202
    assert response.json() == {"message": registration.REGISTER_MESSAGE}
    user = User.objects.get(email="ada@example.com")
    assert user.status == UserStatus.PENDING_EMAIL
    assert user.role == "unassigned"  # the role is chosen during onboarding, not at sign-up
    assert user.password.startswith("argon2")
    assert mailbox.link_tokens("ada@example.com", "/verify-email")
    assert "user.registered" in outbox_types()
    rows = audit_rows("auth.registered")
    assert len(rows) == 1
    assert_rows_have_no_pii(rows)


@pytest.mark.parametrize("role", ["admin", "super_admin", "founder"])
def test_auth_t02_a_role_sent_at_sign_up_is_ignored(api: Any, role: str) -> None:
    assert register(api, role=role).status_code == 202
    assert User.objects.get(email="ada@example.com").role == "unassigned"


@pytest.mark.parametrize(
    "password",
    ["a" * 11, "a1" * 65, "ADA@example.com", "password1234", "q1w2e3r4t5y6"],
    ids=["11-chars", "130-chars", "equals-email", "common-1", "common-2"],
)
def test_auth_t03_weak_passwords(api: Any, password: str) -> None:
    response = register(api, password=password)
    assert response.status_code == 400
    assert error_code(response) == "weak_password"
    assert response.json()["error"]["details"]["fields"]["password"]
    assert not User.objects.exists()


def test_auth_t03_129_chars_is_rejected_and_128_is_accepted(api: Any) -> None:
    too_long = register(api, "long@example.com", password="x7Qz" * 32 + "k")  # 129 characters
    assert too_long.status_code == 400
    assert error_code(too_long) == "weak_password"
    exactly_max = register(api, "max@example.com", password="x7Qz" * 32)  # 128 characters
    assert exactly_max.status_code == 202


def test_auth_t04_existing_active_email_looks_like_a_new_one(api: Any, mailbox: Any, drain: Any) -> None:
    fresh = register(api, "new@example.com")
    owner = UserFactory(email="taken@example.com")
    again = register(api, "taken@example.com")
    assert again.status_code == fresh.status_code == 202
    assert again.json() == fresh.json()
    assert User.objects.filter(email="taken@example.com").count() == 1
    drain()
    assert mailbox.link_tokens("taken@example.com", "/verify-email") == []
    assert mailbox.subjects("taken@example.com") == ["You already have a CrowdRaise account"]
    owner.refresh_from_db()
    assert owner.status == UserStatus.ACTIVE


def test_auth_t04_pending_email_gets_a_fresh_link_and_the_old_one_dies(api: Any, mailbox: Any) -> None:
    register(api, "late@example.com")
    first = mailbox.last_token("late@example.com", "/verify-email")
    again = register(api, "late@example.com")
    assert again.status_code == 202
    assert User.objects.filter(email="late@example.com").count() == 1
    second = mailbox.last_token("late@example.com", "/verify-email")
    assert second != first
    old = api.post(VERIFY, {"token": first}, format="json")
    assert old.status_code == 400
    assert error_code(old) == "token_invalid"
    assert api.post(VERIFY, {"token": second}, format="json").status_code == 200


def test_auth_t05_verify_valid_then_reused(api: Any, mailbox: Any, outbox_types: Any, audit_rows: Any) -> None:
    register(api)
    token = mailbox.last_token("ada@example.com", "/verify-email")
    ok = api.post(VERIFY, {"token": token}, format="json")
    assert ok.status_code == 200
    assert ok.json()["user"]["status"] == UserStatus.PENDING_ONBOARDING
    user = User.objects.get(email="ada@example.com")
    assert user.status == UserStatus.PENDING_ONBOARDING
    assert user.email_verified_at is not None
    assert "user.email_verified" in outbox_types()
    assert len(audit_rows("auth.email_verified")) == 1
    reused = api.post(VERIFY, {"token": token}, format="json")
    assert reused.status_code == 400
    assert error_code(reused) == "token_invalid"
    assert reused.json()["error"]["details"]["resend_url"] == "/api/v1/auth/verify-email/resend"


def test_auth_t05_verify_expiry_boundary(api: Any, mailbox: Any) -> None:
    register(api)
    token = mailbox.last_token("ada@example.com", "/verify-email")
    with time_machine.travel(timezone.now() + timedelta(hours=24, seconds=1), tick=False):
        expired = api.post(VERIFY, {"token": token}, format="json")
    assert expired.status_code == 400
    assert error_code(expired) == "token_invalid"
    assert User.objects.get(email="ada@example.com").status == UserStatus.PENDING_EMAIL


def test_auth_t05_verify_just_inside_expiry_works(api: Any, mailbox: Any) -> None:
    register(api)
    token = mailbox.last_token("ada@example.com", "/verify-email")
    with time_machine.travel(timezone.now() + timedelta(hours=23, minutes=59), tick=False):
        assert api.post(VERIFY, {"token": token}, format="json").status_code == 200


def test_auth_t05_wrong_purpose_and_random_tokens(api: Any) -> None:
    user = UserFactory(pending_email=True)
    reset = tokens.issue_email_token(user, EmailToken.Purpose.RESET_PASSWORD, timedelta(hours=1))
    for bad in (reset, "not-a-real-token", "x"):
        response = api.post(VERIFY, {"token": bad}, format="json")
        assert response.status_code == 400
        assert error_code(response) == "token_invalid"
        assert response.json()["error"]["details"]["resend_url"]
    user.refresh_from_db()
    assert user.status == UserStatus.PENDING_EMAIL
    # the reset token was not consumed by the failed verify attempt
    assert EmailToken.objects.get(user=user, purpose=EmailToken.Purpose.RESET_PASSWORD).used_at is None


def test_auth_t06_resend_is_limited_to_three_an_hour(api: Any, mailbox: Any) -> None:
    UserFactory(email="wait@example.com", pending_email=True)
    for _ in range(4):
        response = api.post(RESEND, {"email": "wait@example.com"}, format="json")
        assert response.status_code == 202
        assert response.json() == {"message": registration.RESEND_MESSAGE}
    assert len(mailbox.link_tokens("wait@example.com", "/verify-email")) == 3
    # The counter lives in Redis with a one-hour TTL; clearing it is the same as the hour passing.
    cache.clear()
    api.post(RESEND, {"email": "wait@example.com"}, format="json")
    assert len(mailbox.link_tokens("wait@example.com", "/verify-email")) == 4


def test_auth_t06_resend_sends_nothing_for_unknown_or_active_emails(api: Any, mailbox: Any) -> None:
    UserFactory(email="active@example.com")
    for email in ("nobody@example.com", "active@example.com"):
        response = api.post(RESEND, {"email": email}, format="json")
        assert response.status_code == 202
        assert response.json() == {"message": registration.RESEND_MESSAGE}
    assert mailbox.sent == []
