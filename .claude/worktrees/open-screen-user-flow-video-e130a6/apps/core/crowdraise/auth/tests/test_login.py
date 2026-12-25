"""AUTH-F02 tests (test README section 2): password login, lockout, token claims and the JWT authentication class."""

import statistics
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt as pyjwt
import pytest
import time_machine
from django.conf import settings
from django.utils import timezone

from crowdraise.accounts.models import User, UserStatus
from crowdraise.auth.tests.conftest import bearer, error_code, login, make_api, url
from crowdraise.auth.tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db(transaction=True)

ME = url("me")
WRONG = "this is the wrong password"


def now() -> datetime:
    return timezone.now()


def test_auth_t07_lockout_after_five_failures(api: Any) -> None:
    user = UserFactory()
    for _ in range(4):
        response = login(api, user.email, WRONG)
        assert response.status_code == 401
        assert error_code(response) == "invalid_credentials"
    fifth = login(api, user.email, WRONG)
    assert fifth.status_code == 423
    assert error_code(fifth) == "account_locked"
    assert 0 < fifth.json()["error"]["details"]["retry_after_s"] <= 900
    during = login(api, user.email, PASSWORD)  # even the right password is refused while locked
    assert during.status_code == 423
    assert error_code(during) == "account_locked"
    with time_machine.travel(now() + timedelta(minutes=15, seconds=1), tick=False):
        after = login(api, user.email, PASSWORD)
    assert after.status_code == 200
    user.refresh_from_db()
    assert user.failed_login_count == 0
    assert user.locked_until is None


def test_auth_t07_the_lock_is_audited(api: Any, audit_rows: Any) -> None:
    user = UserFactory()
    for _ in range(5):
        login(api, user.email, WRONG)
    assert len(audit_rows("auth.locked")) == 1
    assert len(audit_rows("auth.login_failed")) == 5


def test_auth_t07_a_success_resets_the_counter(api: Any) -> None:
    user = UserFactory()
    for _ in range(3):
        login(api, user.email, WRONG)
    assert login(api, user.email, PASSWORD).status_code == 200
    user.refresh_from_db()
    assert user.failed_login_count == 0
    for _ in range(4):  # four more failures are still below the threshold
        assert login(api, user.email, WRONG).status_code == 401


def test_auth_t08_the_failure_window_resets(api: Any) -> None:
    user = UserFactory()
    for _ in range(4):
        login(api, user.email, WRONG)
    with time_machine.travel(now() + timedelta(minutes=16), tick=False):
        response = login(api, user.email, WRONG)
    assert response.status_code == 401
    user.refresh_from_db()
    assert user.failed_login_count == 1
    assert user.locked_until is None


@pytest.mark.parametrize(
    ("factory_args", "status", "code"),
    [
        ({"pending_email": True}, 403, "email_unverified"),
        ({"suspended": True}, 403, "account_suspended"),
        ({"deactivated": True}, 401, "invalid_credentials"),
        ({"pending_onboarding": True}, 200, None),
        ({"rejected": True}, 200, None),
        ({}, 200, None),
    ],
    ids=["pending_email", "suspended", "deactivated", "pending_onboarding", "rejected", "active"],
)
def test_auth_t09_login_by_status(api: Any, factory_args: dict[str, Any], status: int, code: str | None) -> None:
    user = UserFactory(**factory_args)
    response = login(api, user.email, PASSWORD)
    assert response.status_code == status
    if code:
        assert error_code(response) == code
    if code == "email_unverified":
        assert response.json()["error"]["details"]["resend_url"] == "/api/v1/auth/verify-email/resend"
        assert "access_token" not in response.json()


def test_auth_t09_statuses_are_only_revealed_after_the_password_is_right(api: Any) -> None:
    for kwargs in ({"pending_email": True}, {"suspended": True}):
        user = UserFactory(**kwargs)
        response = login(api, user.email, WRONG)
        assert response.status_code == 401
        assert error_code(response) == "invalid_credentials"


def test_auth_t10_unknown_email(api: Any, audit_rows: Any) -> None:
    response = login(api, "ghost@example.com", PASSWORD)
    assert response.status_code == 401
    assert error_code(response) == "invalid_credentials"
    rows = audit_rows("auth.login_failed")
    assert len(rows) == 1
    assert rows[0].target_id == "unknown"
    assert "ghost@example.com" not in str(rows[0].data)


def test_auth_t10_unknown_and_wrong_password_answer_identically(api: Any) -> None:
    user = UserFactory()
    unknown = login(api, "ghost@example.com", WRONG)
    wrong = login(api, user.email, WRONG)
    assert unknown.status_code == wrong.status_code == 401
    a, b = unknown.json()["error"], wrong.json()["error"]
    assert (a["code"], a["message"], a["details"]) == (b["code"], b["message"], b["details"])


def test_auth_t11_web_login_sets_an_httponly_cookie(api: Any, settings: Any) -> None:
    settings.AUTH_COOKIE_SECURE = True
    user = UserFactory()
    response = login(api, user.email, PASSWORD)
    assert response.status_code == 200
    body = response.json()
    assert "refresh_token" not in body
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900
    assert body["user"]["email"] == user.email
    cookie = response.cookies["cr_refresh"]
    assert cookie.value
    assert cookie["httponly"]
    assert cookie["secure"]  # AUTH_COOKIE_SECURE defaults to true
    assert cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/v1/auth"


def test_auth_t11_mobile_login_returns_the_token_in_the_body(mobile: Any) -> None:
    user = UserFactory()
    response = login(mobile, user.email, PASSWORD)
    assert response.status_code == 200
    assert response.json()["refresh_token"]
    assert "cr_refresh" not in response.cookies


@pytest.mark.parametrize("header", [None, "desktop", ""])
def test_auth_t11_missing_or_unknown_client_header(header: str | None) -> None:
    user = UserFactory()
    client = make_api(None)
    if header is not None:
        client.defaults["HTTP_X_CLIENT"] = header
    response = login(client, user.email, PASSWORD)
    assert response.status_code == 400
    assert error_code(response) == "validation_error"
    assert "x_client" in response.json()["error"]["details"]["fields"]


def test_auth_t12_access_token_claims(api: Any) -> None:
    user = UserFactory()
    token = login(api, user.email, PASSWORD).json()["access_token"]
    claims = pyjwt.decode(token, settings.JWT_SIGNING_KEY, algorithms=["HS256"])
    assert set(claims) == {"sub", "jti", "tv", "fam", "typ", "iat", "exp"}
    assert claims["typ"] == "access"
    assert claims["sub"] == str(user.pk)
    assert claims["tv"] == user.token_version
    assert claims["exp"] - claims["iat"] == 900
    uuid.UUID(claims["jti"])
    uuid.UUID(claims["fam"])
    assert pyjwt.get_unverified_header(token)["alg"] == "HS256"


def mint(claims: dict[str, Any], key: str | None = None, **over: Any) -> str:
    issued = int(datetime.now(UTC).timestamp())
    base = {
        "sub": str(uuid.uuid4()),
        "jti": str(uuid.uuid4()),
        "tv": 0,
        "fam": str(uuid.uuid4()),
        "typ": "access",
        "iat": issued,
        "exp": issued + 900,
    }
    base.update(claims)
    base.update(over)
    return pyjwt.encode(base, key or settings.JWT_SIGNING_KEY, algorithm="HS256")


def test_auth_t13_valid_token_reaches_a_protected_route(api: Any) -> None:
    user = UserFactory()
    token = login(api, user.email, PASSWORD).json()["access_token"]
    response = bearer(make_api(), token).get(ME)
    assert response.status_code == 200
    assert response.json()["id"] == str(user.pk)


@pytest.mark.parametrize(
    "case",
    ["no_header", "bad_signature", "wrong_type", "garbage", "missing_claim", "alg_none", "empty_bearer"],
)
def test_auth_t13_bad_tokens_are_unauthenticated(case: str) -> None:
    user = UserFactory()
    client = make_api()
    token = {
        "bad_signature": mint({"sub": str(user.pk)}, key="x" * 40),
        "wrong_type": mint({"sub": str(user.pk), "typ": "refresh"}),
        "garbage": "not.a.jwt",
        "missing_claim": pyjwt.encode({"sub": str(user.pk)}, settings.JWT_SIGNING_KEY, algorithm="HS256"),
        "alg_none": pyjwt.encode({"sub": str(user.pk)}, None, algorithm="none"),  # type: ignore[arg-type]
    }.get(case)
    if case == "empty_bearer":
        client.credentials(HTTP_AUTHORIZATION="Bearer ")
    elif token:
        bearer(client, token)
    response = client.get(ME)
    assert response.status_code == 401
    assert error_code(response) == "unauthenticated"
    assert response["WWW-Authenticate"] == "Bearer"


def test_auth_t13_expired_token(api: Any) -> None:
    user = UserFactory()
    token = login(api, user.email, PASSWORD).json()["access_token"]
    with time_machine.travel(now() + timedelta(seconds=900 + 11), tick=False):  # 10 s leeway
        response = bearer(make_api(), token).get(ME)
    assert response.status_code == 401
    assert error_code(response) == "token_expired"
    assert response["WWW-Authenticate"] == "Bearer"
    with time_machine.travel(now() + timedelta(seconds=900 + 5), tick=False):  # inside the leeway
        assert bearer(make_api(), token).get(ME).status_code == 200


def test_auth_t13_deleted_user_and_stale_token_version(api: Any) -> None:
    user = UserFactory()
    token = login(api, user.email, PASSWORD).json()["access_token"]
    User.objects.filter(pk=user.pk).update(token_version=user.token_version + 1)
    stale = bearer(make_api(), token).get(ME)
    assert stale.status_code == 401
    assert error_code(stale) == "token_revoked"
    assert stale["WWW-Authenticate"] == "Bearer"
    User.objects.filter(pk=user.pk).delete()
    gone = bearer(make_api(), token).get(ME)
    assert gone.status_code == 401
    assert error_code(gone) == "unauthenticated"


def test_auth_t13_role_and_status_come_from_the_database_not_the_token(api: Any) -> None:
    user = UserFactory()
    token = login(api, user.email, PASSWORD).json()["access_token"]
    User.objects.filter(pk=user.pk).update(status=UserStatus.PENDING_ONBOARDING)
    body = bearer(make_api(), token).get(ME).json()
    assert body["status"] == UserStatus.PENDING_ONBOARDING


def test_auth_t14_login_timing_does_not_reveal_whether_an_email_exists(api: Any) -> None:
    user = UserFactory()
    login(api, user.email, WRONG)  # warm both paths (imports, the dummy hash)
    login(api, "ghost@example.com", WRONG)
    unknown: list[float] = []
    known: list[float] = []
    for _ in range(20):
        started = time.perf_counter()
        login(api, "ghost@example.com", WRONG)
        unknown.append(time.perf_counter() - started)
        User.objects.filter(pk=user.pk).update(failed_login_count=0, locked_until=None, last_failed_login_at=None)
        started = time.perf_counter()
        login(api, user.email, WRONG)
        known.append(time.perf_counter() - started)
    ratio = statistics.median(unknown) / statistics.median(known)
    assert 0.7 <= ratio <= 1.3, f"median unknown/known = {ratio:.2f}"
