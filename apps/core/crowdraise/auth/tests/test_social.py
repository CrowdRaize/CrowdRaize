"""AUTH-F06 tests (test README section 3): social sign-in with the fake provider, and the real adapters over mocked
HTTP."""

import json
import time
import uuid
from datetime import timedelta
from typing import Any

import httpx
import jwt
import pytest
import respx
import time_machine
from cryptography.hazmat.primitives.asymmetric import rsa
from django.utils import timezone
from jwt.algorithms import RSAAlgorithm

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.auth.models import EmailToken, RefreshToken, SocialAccount
from crowdraise.auth.oauth import OAuthInvalid
from crowdraise.auth.oauth.oidc import OidcOAuth, clear_jwks_cache
from crowdraise.auth.tests.conftest import bearer, error_code, login, make_api, url
from crowdraise.auth.tests.factories import PASSWORD, UserFactory

pytestmark = pytest.mark.django_db(transaction=True)

VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
REDIRECT = "http://localhost:5173/auth/callback/google"


def social(client: Any, provider: str, code: str, **extra: Any) -> Any:
    body = {"code": code, "code_verifier": VERIFIER, "redirect_uri": REDIRECT, **extra}
    return client.post(url(f"social/{provider}"), body, format="json")


def complete(client: Any, token: str, role: str = "investor", **extra: Any) -> Any:
    return client.post(url("social/complete-role"), {"signup_token": token, "role": role, **extra}, format="json")


def test_auth_t32_new_social_user_picks_a_role(outbox_types: Any, audit_rows: Any) -> None:
    client = make_api("mobile")
    first = social(client, "google", "fake:g-1:new@example.com:1:New Person")
    assert first.status_code == 200
    body = first.json()
    assert body["needs_role"] is True and body["email"] == "new@example.com" and body["full_name"] == "New Person"
    assert not User.objects.filter(email="new@example.com").exists()  # nothing is created before the role step
    done = complete(client, body["signup_token"], "investor")
    assert done.status_code == 200
    user = User.objects.get(email="new@example.com")
    assert (user.status, user.role, user.full_name) == (
        UserStatus.PENDING_ONBOARDING,
        "unassigned",
        "New Person",
    )  # role is chosen in onboarding
    assert not user.has_usable_password() and user.email_verified_at is not None
    me = done.json()["user"]
    assert me["status"] == "pending_onboarding" and me["has_password"] is False
    assert "refresh_token" in done.json()
    account = SocialAccount.objects.get(user=user)
    assert (account.provider, account.subject) == ("google", "g-1") and account.last_login_at is not None
    assert {"user.registered", "user.email_verified"} <= set(outbox_types())
    registered = audit_rows("auth.registered")[0]
    assert registered.data == {"role": "unassigned", "method": "google"}
    assert audit_rows("auth.login_succeeded")[0].data["method"] == "google"
    again = complete(client, body["signup_token"], "investor")
    assert again.status_code == 400 and error_code(again) == "token_invalid"
    assert again.json()["error"]["details"]["resend_url"] is None


def test_auth_t32_name_override_and_role_validation() -> None:
    client = make_api("web")
    token = social(client, "linkedin", "fake:l-1:lin@example.com:1").json()["signup_token"]
    bad = complete(client, token, "admin")
    assert bad.status_code == 400 and error_code(bad) == "validation_error"
    ok = complete(client, token, "engineer", full_name="Linus Override")
    assert ok.status_code == 200
    assert User.objects.get(email="lin@example.com").full_name == "Linus Override"
    assert "cr_refresh" in ok.cookies


def test_auth_t33_returning_social_user_signs_in_directly() -> None:
    client = make_api("mobile")
    token = social(client, "google", "fake:g-9:back@example.com:1:Back Again").json()["signup_token"]
    complete(client, token)
    second = social(client, "google", "fake:g-9:back@example.com:1:Back Again")
    assert second.status_code == 200 and "access_token" in second.json()
    assert User.objects.filter(email="back@example.com").count() == 1


def test_auth_t33_links_an_existing_verified_user(audit_rows: Any) -> None:
    ada = UserFactory(email="ada@example.com")
    response = social(make_api("mobile"), "google", "fake:g-2:ada@example.com:1")
    assert response.status_code == 200 and response.json()["user"]["id"] == str(ada.pk)
    assert SocialAccount.objects.filter(user=ada, provider="google", subject="g-2").exists()
    assert audit_rows("auth.social_linked")[0].data == {"provider": "google"}
    ada.refresh_from_db()
    assert ada.has_usable_password()  # a verified account keeps its password
    assert login(make_api("web"), "ada@example.com", PASSWORD).status_code == 200


def test_auth_t33_pending_email_user_is_verified_and_loses_the_password(outbox_types: Any) -> None:
    pending = UserFactory(email="early@example.com", pending_email=True)
    old = make_api("mobile")
    assert login(old, pending.email, PASSWORD).status_code == 403  # cannot sign in yet
    EmailToken.objects.create(
        user=pending,
        purpose=EmailToken.Purpose.VERIFY_EMAIL,
        token_hash="a" * 64,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    response = social(make_api("mobile"), "google", "fake:g-5:early@example.com:1")
    assert response.status_code == 200
    pending.refresh_from_db()
    assert pending.status == UserStatus.PENDING_ONBOARDING and pending.email_verified_at is not None
    assert not pending.has_usable_password()
    assert login(make_api("mobile"), pending.email, PASSWORD).status_code == 401  # the old password is gone
    assert not EmailToken.objects.filter(user=pending, used_at__isnull=True).exists()
    assert "user.email_verified" in outbox_types()


def test_auth_t33_pending_user_sessions_are_revoked() -> None:
    pending = UserFactory(email="sess@example.com", pending_email=True)
    RefreshToken.objects.create(
        user=pending,
        family_id=uuid.uuid4(),
        token_hash="b" * 64,
        family_started_at=timezone.now(),
        expires_at=timezone.now() + timedelta(days=1),
    )
    social(make_api("mobile"), "google", "fake:g-6:sess@example.com:1")
    assert (
        not RefreshToken.objects.filter(
            user=pending, revoked_at__isnull=True, revoked_reason="", family_id__isnull=False
        )
        .filter(token_hash="b" * 64)
        .exists()
    )


def test_auth_t34_errors() -> None:
    client = make_api("mobile")
    unverified = social(client, "google", "fake:g-3:x@example.com:0")
    assert unverified.status_code == 400 and error_code(unverified) == "social_email_unverified"
    assert "Google" in unverified.json()["error"]["message"]
    assert social(client, "github", "fake:g-3:x@example.com:1").status_code == 404
    outage = social(client, "google", "fake:error")
    assert outage.status_code == 503 and error_code(outage) == "provider_unavailable"
    junk = social(client, "google", "not-a-fake-code")
    assert junk.status_code == 400 and error_code(junk) == "social_auth_failed"
    evil = social(client, "google", "fake:g-3:x@example.com:1", redirect_uri="https://evil.example/cb")
    assert evil.status_code == 400 and error_code(evil) == "validation_error"
    short = social(client, "google", "fake:g-3:x@example.com:1", code_verifier="too-short")
    assert short.status_code == 400
    assert make_api(None).post(url("social/google"), {}, format="json").status_code == 400  # X-Client required


def test_auth_t34_expired_signup_token() -> None:
    client = make_api("mobile")
    token = social(client, "google", "fake:g-4:late@example.com:1").json()["signup_token"]
    with time_machine.travel(timezone.now() + timedelta(minutes=15, seconds=30), tick=False):
        late = complete(client, token)
    assert late.status_code == 400 and error_code(late) == "token_invalid"
    assert not User.objects.filter(email="late@example.com").exists()


def test_auth_t34_other_kinds_of_token_are_refused() -> None:
    client = make_api("mobile")
    user = UserFactory()
    access = login(client, user.email, PASSWORD).json()["access_token"]
    assert complete(client, access).status_code == 400
    assert complete(client, "garbage").status_code == 400


def test_auth_t34_admin_and_suspended_users() -> None:
    UserFactory(email="root@example.com", role=Role.ADMIN)
    UserFactory(email="banned@example.com", suspended=True)
    client = make_api("mobile")
    admin = social(client, "google", "fake:g-7:root@example.com:1")
    assert admin.status_code == 403 and error_code(admin) == "admin_password_only"
    assert not SocialAccount.objects.filter(subject="g-7").exists()  # nothing was linked
    banned = social(client, "google", "fake:g-8:banned@example.com:1")
    assert banned.status_code == 403 and error_code(banned) == "account_suspended"


def test_auth_t34_a_second_identity_of_one_provider_is_not_linked() -> None:
    UserFactory(email="two@example.com")
    client = make_api("mobile")
    assert social(client, "google", "fake:g-10:two@example.com:1").status_code == 200
    other = social(client, "google", "fake:g-11:two@example.com:1")
    assert other.status_code == 400 and error_code(other) == "social_auth_failed"


def test_auth_t34_the_session_works_with_me() -> None:
    client = make_api("mobile")
    token = social(client, "google", "fake:g-12:me@example.com:1").json()["signup_token"]
    body = complete(client, token).json()
    me = bearer(make_api("mobile"), body["access_token"]).get(url("me"))
    assert me.status_code == 200 and me.json()["email"] == "me@example.com"


# --- AUTH-T35: the real adapters, with the provider's HTTP mocked ---------------------------------------------------

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
KID = "test-key-1"
CLIENT_ID = "client-123"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - a URL
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"  # noqa: S105 - a URL
LINKEDIN_JWKS_URL = "https://www.linkedin.com/oauth/openid/jwks"


def jwks() -> dict[str, Any]:
    jwk = json.loads(RSAAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**jwk, "kid": KID, "alg": "RS256", "use": "sig"}]}


def id_token(*, iss: str, aud: str = CLIENT_ID, key: Any = KEY, exp_in: int = 600, **claims: Any) -> str:
    now = int(time.time())
    payload = {
        "iss": iss,
        "aud": aud,
        "sub": "sub-1",
        "email": "Real@Example.com",
        "email_verified": True,
        "name": "Real Person",
        "iat": now,
        "exp": now + exp_in,
        **claims,
    }
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": KID})


@pytest.fixture(autouse=True)
def _oauth_settings(settings: Any) -> None:
    settings.GOOGLE_CLIENT_ID = CLIENT_ID
    settings.GOOGLE_CLIENT_SECRET = "google-secret"  # noqa: S105 - a test value
    settings.LINKEDIN_CLIENT_ID = CLIENT_ID
    settings.LINKEDIN_CLIENT_SECRET = "linkedin-secret"  # noqa: S105 - a test value
    clear_jwks_cache()


def exchange(provider: str, token: str, nonce: str | None = None) -> Any:
    urls = {"google": (GOOGLE_TOKEN_URL, GOOGLE_JWKS_URL), "linkedin": (LINKEDIN_TOKEN_URL, LINKEDIN_JWKS_URL)}
    token_url, jwks_url = urls[provider]
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(token_url).mock(return_value=httpx.Response(200, json={"id_token": token}))
        keys = mock.get(jwks_url).mock(return_value=httpx.Response(200, json=jwks()))
        identity = OidcOAuth(provider).exchange_code(
            code="auth-code", code_verifier=VERIFIER, redirect_uri=REDIRECT, nonce=nonce
        )
    return identity, route, keys


def test_auth_t35_google_exchange_and_request_body() -> None:
    token = id_token(iss="https://accounts.google.com", nonce="n-1")
    identity, route, _ = exchange("google", token, nonce="n-1")
    assert (identity.subject, identity.email, identity.email_verified, identity.full_name) == (
        "sub-1",
        "real@example.com",
        True,
        "Real Person",
    )
    form = dict(httpx.QueryParams(route.calls.last.request.content.decode()))
    assert form == {
        "grant_type": "authorization_code",
        "code": "auth-code",
        "redirect_uri": REDIRECT,
        "client_id": CLIENT_ID,
        "client_secret": "google-secret",
        "code_verifier": VERIFIER,
    }


def test_auth_t35_linkedin_exchange_omits_the_code_verifier() -> None:
    token = id_token(iss="https://www.linkedin.com/oauth")
    identity, route, _ = exchange("linkedin", token, nonce="n-2")  # LinkedIn's token carries no nonce: not checked
    assert identity.email == "real@example.com"
    form = dict(httpx.QueryParams(route.calls.last.request.content.decode()))
    assert "code_verifier" not in form and form["client_secret"] == "linkedin-secret"


@pytest.mark.parametrize(
    "case",
    ["wrong_aud", "wrong_iss", "expired", "bad_signature", "wrong_nonce", "no_email"],
)
def test_auth_t35_bad_google_tokens_are_refused(case: str) -> None:
    iss = "https://accounts.google.com"
    tokens = {
        "wrong_aud": id_token(iss=iss, aud="someone-else", nonce="n"),
        "wrong_iss": id_token(iss="https://evil.example", nonce="n"),
        "expired": id_token(iss=iss, exp_in=-600, nonce="n"),
        "bad_signature": id_token(iss=iss, key=OTHER_KEY, nonce="n"),
        "wrong_nonce": id_token(iss=iss, nonce="other"),
        "no_email": id_token(iss=iss, nonce="n", email=None),
    }
    with pytest.raises(OAuthInvalid) as caught:
        exchange("google", tokens[case], nonce="n")
    assert caught.value.code == "social_auth_failed" and caught.value.status == 400


def test_auth_t35_google_requires_the_nonce_to_be_echoed() -> None:
    with pytest.raises(OAuthInvalid):
        exchange("google", id_token(iss="https://accounts.google.com"), nonce="n")  # token has no nonce


def test_auth_t35_the_key_set_is_fetched_once_for_two_calls() -> None:
    clear_jwks_cache()
    token = id_token(iss="https://accounts.google.com")
    with respx.mock(assert_all_called=False) as mock:
        mock.post(GOOGLE_TOKEN_URL).mock(return_value=httpx.Response(200, json={"id_token": token}))
        keys = mock.get(GOOGLE_JWKS_URL).mock(return_value=httpx.Response(200, json=jwks()))
        adapter = OidcOAuth("google")
        for _ in range(2):
            adapter.exchange_code(code="c", code_verifier=VERIFIER, redirect_uri=REDIRECT, nonce=None)
    assert keys.call_count == 1


def test_auth_t35_http_failures() -> None:
    from crowdraise.platform.providers import ProviderError

    with respx.mock(assert_all_called=False) as mock:
        mock.post(GOOGLE_TOKEN_URL).mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))
        with pytest.raises(OAuthInvalid):
            OidcOAuth("google").exchange_code(code="c", code_verifier=VERIFIER, redirect_uri=REDIRECT, nonce=None)
        mock.post(GOOGLE_TOKEN_URL).mock(return_value=httpx.Response(503))
        with pytest.raises(ProviderError):
            OidcOAuth("google").exchange_code(code="c", code_verifier=VERIFIER, redirect_uri=REDIRECT, nonce=None)
        mock.post(GOOGLE_TOKEN_URL).mock(side_effect=httpx.ConnectError("down"))
        with pytest.raises(ProviderError):
            OidcOAuth("google").exchange_code(code="c", code_verifier=VERIFIER, redirect_uri=REDIRECT, nonce=None)
