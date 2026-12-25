"""AUTH module pipeline checks P01-P10 (`auth.module.prompt.md` section 4): whole journeys that chain the features the
README tests check one at a time. Real Postgres and Redis, fake providers, the in-memory mailbox.

Each journey is a plain function that returns the secrets it handled, so P08 can run them all again under log capture
and look for those secrets everywhere."""

import io
import re
import time
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.core.management import call_command
from django.utils import timezone
from openapi_spec_validator import validate

from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.auth.models import AdminProfile, RefreshToken
from crowdraise.auth.tests.conftest import (
    assert_no_secrets,
    bearer,
    error_code,
    login,
    make_api,
    signed_in,
    totp_now,
    url,
)
from crowdraise.auth.tests.factories import PASSWORD, AdminFactory, UserFactory
from crowdraise.auth.tests.test_social import complete, social
from crowdraise.events.models import OutboxEvent
from crowdraise.notifications.models import Notification

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.urls("crowdraise.auth.tests.urls")]

ADMIN_PASSWORD = "a long admin passphrase 2026"
ADMINS = "/api/v1/admin/admins"
AUDIT = "/api/v1/admin/audit"


def register_and_verify(api: Any, mailbox: Any, email: str) -> None:
    body = {"email": email, "password": PASSWORD, "full_name": "Pipe Line", "role": "founder"}
    assert api.post(url("register"), body, format="json").status_code == 202
    token = mailbox.last_token(email, "/verify-email")
    assert api.post(url("verify-email"), {"token": token}, format="json").status_code == 200


def set_up_authenticator(client: Any, admin: User) -> tuple[list[str], str]:
    """Enrol an admin through the API; returns the recovery codes and the secret."""
    secret = client.post(url("mfa/enroll"), {}, format="json").json()["secret"]
    confirmed = client.post(url("mfa/enroll/confirm"), {"code": totp_now(admin)}, format="json")
    assert confirmed.status_code == 200, confirmed.content
    return list(confirmed.json()["recovery_codes"]), str(secret)


# --- P01 / P02 --------------------------------------------------------------------------------------------------------


def journey_p01(mailbox: Any, email: str = "p01@example.com") -> list[str]:
    api = make_api("web")
    register_and_verify(api, mailbox, email)
    user = User.objects.get(email=email)
    assert user.status == UserStatus.PENDING_ONBOARDING
    signed = login(api, email, PASSWORD)
    assert signed.status_code == 200 and "refresh_token" not in signed.json()
    refresh_cookie = signed.cookies["cr_refresh"].value
    bearer(api, signed.json()["access_token"])
    assert api.get(url("me")).json()["email"] == email
    refreshed = api.post(url("token/refresh"), {}, format="json")  # the cookie is sent by the client
    assert refreshed.status_code == 200 and refreshed.cookies["cr_refresh"].value != refresh_cookie
    assert api.post(url("logout"), {}, format="json").status_code == 204
    after = api.post(url("token/refresh"), {}, format="json")
    assert after.status_code == 401 and error_code(after) == "invalid_refresh_token"
    assert RefreshToken.objects.filter(user=user).values("family_id").distinct().count() == 1
    assert not RefreshToken.objects.filter(user=user, revoked_at__isnull=True).exists()
    return [PASSWORD, refresh_cookie, refreshed.cookies["cr_refresh"].value]


def test_p01_web_journey(mailbox: Any, outbox_types: Any, audit_rows: Any) -> None:
    secrets = journey_p01(mailbox)
    assert secrets
    for action in ("auth.registered", "auth.email_verified", "auth.login_succeeded", "auth.logout"):
        rows = audit_rows(action)
        assert len(rows) == 1, action
        for row in rows:
            assert_no_pii(row.data)
    assert {"user.registered", "user.email_verified"} <= set(outbox_types())


def journey_p02(mailbox: Any, email: str = "p02@example.com") -> list[str]:
    api = make_api("mobile")
    register_and_verify(api, mailbox, email)
    signed = login(api, email, PASSWORD)
    assert signed.status_code == 200 and not signed.cookies
    body = signed.json()
    bearer(api, body["access_token"])
    assert api.get(url("me")).json()["email"] == email
    refreshed = api.post(url("token/refresh"), {"refresh_token": body["refresh_token"]}, format="json")
    assert refreshed.status_code == 200 and not refreshed.cookies
    stale = api.post(url("token/refresh"), {"refresh_token": body["refresh_token"]}, format="json")
    assert stale.status_code == 401 and error_code(stale) == "refresh_reuse_detected"  # the old token was rotated out
    again = api.post(url("token/refresh"), {"refresh_token": refreshed.json()["refresh_token"]}, format="json")
    assert again.status_code == 401  # reuse detection revoked the whole family
    return [PASSWORD, body["refresh_token"], refreshed.json()["refresh_token"]]


def test_p02_mobile_journey(mailbox: Any) -> None:
    journey_p02(mailbox)
    user = User.objects.get(email="p02@example.com")
    assert not RefreshToken.objects.filter(user=user, revoked_at__isnull=True).exists()


# --- P03 --------------------------------------------------------------------------------------------------------------


def journey_p03(mailbox: Any, email: str = "p03@example.com") -> list[str]:
    code = f"fake:li-3:{email}:1:Pipe Social"
    api = make_api("mobile")
    first = social(api, "linkedin", code)
    assert first.status_code == 200 and first.json()["needs_role"] is True
    done = complete(api, first.json()["signup_token"], "investor")
    assert done.status_code == 200 and done.json()["user"]["has_password"] is False
    bearer(api, done.json()["access_token"])
    assert api.get(url("me")).json()["has_password"] is False
    assert login(make_api("web"), email, PASSWORD).status_code == 401  # no password yet

    anon = make_api("web")
    assert anon.post(url("password/reset"), {"email": email}, format="json").status_code == 202
    token = mailbox.last_token(email, "/reset-password")
    body = {"token": token, "new_password": PASSWORD}
    assert anon.post(url("password/reset/confirm"), body, format="json").status_code == 200
    password_login = login(make_api("mobile"), email, PASSWORD)
    assert password_login.status_code == 200
    me = bearer(make_api("mobile"), password_login.json()["access_token"]).get(url("me"))
    assert me.json()["has_password"] is True
    again = social(make_api("mobile"), "linkedin", code)
    assert again.status_code == 200 and "access_token" in again.json()  # both ways in work for the same user
    assert User.objects.filter(email=email).count() == 1
    return [PASSWORD, token, first.json()["signup_token"]]


def test_p03_social_user_gets_a_password_later(mailbox: Any) -> None:
    journey_p03(mailbox)


# --- P04 --------------------------------------------------------------------------------------------------------------


def journey_p04(realtime: Any, email: str = "p04@example.com") -> list[str]:
    user = UserFactory(email=email)
    one, body_one = signed_in(email, PASSWORD, "mobile")
    two, body_two = signed_in(email, PASSWORD, "mobile")
    changed = one.post(
        url("password/change"),
        {"current_password": PASSWORD, "new_password": "a fresh passphrase for 2026"},
        format="json",
    )
    assert changed.status_code == 200
    assert two.get(url("me")).status_code == 401  # device 2's access token
    gone = make_api("mobile").post(url("token/refresh"), {"refresh_token": body_two["refresh_token"]}, format="json")
    assert gone.status_code == 401  # and its refresh token
    bearer(one, changed.json()["access_token"])
    assert one.get(url("me")).status_code == 200  # device 1 continues on the new session
    revoked = [c for c in realtime.call_args_list if c.args[:2] == (f"user:{user.pk}", "session.revoked")]
    assert len(revoked) == 1
    return [PASSWORD, body_one["refresh_token"], body_two["refresh_token"], "a fresh passphrase for 2026"]


def test_p04_password_change_ends_the_other_device(realtime: Any) -> None:
    journey_p04(realtime)


# --- P05 --------------------------------------------------------------------------------------------------------------


def journey_p05(mailbox: Any, realtime: Any, drain: Any) -> list[str]:
    secrets = [ADMIN_PASSWORD]
    import sys

    stdin, sys.stdin = sys.stdin, io.StringIO(ADMIN_PASSWORD + "\n")
    try:
        call_command(
            "createadmin", email="p05root@crowdraise.test", super=True, password_stdin=True, stdout=io.StringIO()
        )
    finally:
        sys.stdin = stdin
    root = User.objects.get(email="p05root@crowdraise.test")
    boss, body = signed_in(root.email, ADMIN_PASSWORD)  # first login: restricted session
    assert boss.get(AUDIT).status_code == 403 and error_code(boss.get(AUDIT)) == "mfa_required"
    codes, secret = set_up_authenticator(boss, root)
    secrets += [secret, *codes]
    assert boss.get(AUDIT).status_code == 200

    invited = boss.post(
        ADMINS,
        {
            "email": "p05kyc@example.com",
            "full_name": "Kay Why",
            "is_super_admin": False,
            "permissions": ["kyc"],
            "reason": "KYC cover",
        },
        format="json",
    )
    assert invited.status_code == 201
    invite_token = mailbox.last_token("p05kyc@example.com", "/admin/accept-invite")
    secrets.append(invite_token)
    accepted = make_api("web").post(
        url("admin-invite/accept"), {"token": invite_token, "password": ADMIN_PASSWORD}, format="json"
    )
    assert accepted.status_code == 200
    kyc = User.objects.get(email="p05kyc@example.com")
    ops, _ = signed_in(kyc.email, ADMIN_PASSWORD)
    kyc_codes, kyc_secret = set_up_authenticator(ops, kyc)
    secrets += [kyc_secret, *kyc_codes]
    founder = UserFactory(email="p05founder@example.com")
    denied = ops.post(f"/api/v1/admin/users/{founder.pk}/suspend", {"reason": "not yet allowed"}, format="json")
    assert denied.status_code == 403 and error_code(denied) == "forbidden_role"  # no `accounts` area yet

    granted = boss.patch(
        f"{ADMINS}/{kyc.pk}", {"permissions": ["kyc", "accounts"], "reason": "Cover suspensions"}, format="json"
    )
    assert granted.status_code == 200
    suspended = ops.post(f"/api/v1/admin/users/{founder.pk}/suspend", {"reason": "Pipeline check"}, format="json")
    assert suspended.status_code == 200
    founder.refresh_from_db()
    assert founder.status == UserStatus.SUSPENDED
    assert any(c.args[:2] == (f"user:{founder.pk}", "session.revoked") for c in realtime.call_args_list)
    refused = login(make_api("web"), founder.email, PASSWORD)
    assert refused.status_code == 403 and error_code(refused) == "account_suspended"
    drain()
    assert Notification.objects.filter(user=founder).exists()

    assert (
        ops.post(f"/api/v1/admin/users/{founder.pk}/reactivate", {"reason": "Cleared"}, format="json").status_code
        == 200
    )
    founder.refresh_from_db()
    assert founder.status == UserStatus.ACTIVE

    roles = dict(
        AuditLog.objects.filter(action__in=["admin.created", "user.status_changed"]).values_list("action", "actor_role")
    )
    assert roles["admin.created"] == "super_admin"
    suspension = AuditLog.objects.filter(action="user.status_changed", actor_id=kyc.pk).order_by("seq").first()
    assert suspension is not None and suspension.actor_role == "admin"
    assert suspension.data["before"] and suspension.data["after"] and suspension.data["reason"] == "Pipeline check"
    assert AuditLog.objects.filter(action="admin.updated").exists()
    return secrets


def test_p05_admin_journey(mailbox: Any, realtime: Any, drain: Any) -> None:
    journey_p05(mailbox, realtime, drain)
    assert audit.verify().valid


# --- P06 --------------------------------------------------------------------------------------------------------------


def journey_p06(mailbox: Any, drain: Any) -> list[str]:
    first = AdminFactory(super=True, enrolled=False, email="p06a@example.com")
    second = AdminFactory(super=True, email="p06b@example.com")
    client, _ = signed_in(first.email, PASSWORD)
    codes, secret = set_up_authenticator(client, first)
    token = login(make_api("web"), first.email, PASSWORD).json()["mfa_token"]
    wrong = totp_now(first, now=time.time() + 3600)
    outcomes = []
    for _ in range(5):
        response = make_api("web").post(url("login/mfa"), {"mfa_token": token, "code": wrong}, format="json")
        outcomes.append(response.status_code)
    assert outcomes == [400, 400, 400, 400, 423]
    drain()
    for admin in (first, second):
        assert any("locked" in s.lower() for s in mailbox.subjects(admin.email)), admin.email
    later = timezone.now() + timedelta(minutes=16)
    with time_machine.travel(later, tick=False):
        fresh = login(make_api("web"), first.email, PASSWORD).json()["mfa_token"]
        done = make_api("web").post(url("login/mfa"), {"mfa_token": fresh, "code": codes[0]}, format="json")
    assert done.status_code == 200 and "recovery_codes_left" not in done.json()
    assert len(AdminProfile.objects.get(user=first).recovery_codes) == 9
    return [secret, *codes, token, wrong]


def test_p06_two_factor_lock_and_recovery(mailbox: Any, drain: Any) -> None:
    journey_p06(mailbox, drain)


# --- P07 --------------------------------------------------------------------------------------------------------------


def journey_p07(realtime: Any, email: str = "p07@example.com") -> list[str]:
    user = UserFactory(email=email)
    client, body = signed_in(email, PASSWORD, "mobile")
    signed_in(email, PASSWORD, "mobile")  # a second open session
    done = client.post(url("deactivate"), {"password": PASSWORD, "confirm": "DEACTIVATE"}, format="json")
    assert done.status_code == 200, done.content
    user.refresh_from_db()
    assert user.status == UserStatus.DEACTIVATED and user.email != email and user.deleted_at is not None
    assert not RefreshToken.objects.filter(user=user, revoked_at__isnull=True).exists()
    assert any(c.args[:2] == (f"user:{user.pk}", "session.revoked") for c in realtime.call_args_list)  # sockets close
    assert not User.objects.filter(email=email).exists()  # the address is free again
    again = UserFactory(email=email)
    assert again.pk != user.pk
    assert audit.verify().valid
    return [PASSWORD, body["refresh_token"]]


def test_p07_self_deactivation(realtime: Any) -> None:
    journey_p07(realtime)


# --- P08 --------------------------------------------------------------------------------------------------------------


def test_p08_no_secrets_anywhere(
    mailbox: Any, realtime: Any, drain: Any, caplog: Any, json_logs: list[dict[str, Any]]
) -> None:
    secrets: list[str] = []
    secrets += journey_p01(mailbox, "p08a@example.com")
    secrets += journey_p02(mailbox, "p08b@example.com")
    secrets += journey_p03(mailbox, "p08c@example.com")
    secrets += journey_p04(realtime, "p08d@example.com")
    secrets += journey_p07(realtime, "p08e@example.com")
    drain()
    secrets = [secret for secret in secrets if len(secret) >= 8]
    assert_no_secrets(caplog, json_logs, *secrets)
    haystack = {
        "audit": "\n".join(str(row.data) for row in AuditLog.objects.all()),
        "events": "\n".join(str(row.payload) for row in OutboxEvent.objects.all()),
        "notifications": "\n".join(f"{n.body} {n.path} {n.payload}" for n in Notification.objects.all()),
    }
    for where, text in haystack.items():
        for secret in secrets:
            assert secret not in text, f"a secret reached the {where}"
    for row in AuditLog.objects.all():
        assert_no_pii(row.data)
    for event in OutboxEvent.objects.all():
        assert_no_pii(event.payload)
    assert not re.search(r"p08[a-e]@example\.com", haystack["audit"] + haystack["events"])


def test_p08_admin_secrets_stay_out_of_logs_and_audit(
    mailbox: Any, realtime: Any, drain: Any, caplog: Any, json_logs: list[dict[str, Any]]
) -> None:
    secrets = journey_p05(mailbox, realtime, drain) + journey_p06(mailbox, drain)
    secrets = [
        secret for secret in secrets if len(secret) >= 8 and secret != ADMIN_PASSWORD or secret == ADMIN_PASSWORD
    ]
    drain()
    assert_no_secrets(caplog, json_logs, *secrets)
    audit_text = "\n".join(str(row.data) for row in AuditLog.objects.all())
    events_text = "\n".join(str(row.payload) for row in OutboxEvent.objects.all())
    notes = "\n".join(f"{n.body} {n.path} {n.payload}" for n in Notification.objects.all())
    for secret in secrets:
        assert secret not in audit_text + events_text + notes


# --- P09 --------------------------------------------------------------------------------------------------------------

ENDPOINTS = {
    ("/api/v1/auth/register", "post"),
    ("/api/v1/auth/verify-email", "post"),
    ("/api/v1/auth/verify-email/resend", "post"),
    ("/api/v1/auth/login", "post"),
    ("/api/v1/auth/login/mfa", "post"),
    ("/api/v1/auth/token/refresh", "post"),
    ("/api/v1/auth/logout", "post"),
    ("/api/v1/auth/logout-all", "post"),
    ("/api/v1/auth/password/reset", "post"),
    ("/api/v1/auth/password/reset/confirm", "post"),
    ("/api/v1/auth/password/change", "post"),
    ("/api/v1/auth/social/{provider}", "post"),
    ("/api/v1/auth/social/complete-role", "post"),
    ("/api/v1/auth/admin-invite/accept", "post"),
    ("/api/v1/auth/me", "get"),
    ("/api/v1/auth/sessions", "get"),
    ("/api/v1/auth/sessions/{family_id}", "delete"),
    ("/api/v1/auth/deactivate", "post"),
    ("/api/v1/auth/mfa/enroll", "post"),
    ("/api/v1/auth/mfa/enroll/confirm", "post"),
    ("/api/v1/auth/mfa/recovery-codes", "post"),
    ("/api/v1/admin/users/{user_id}/suspend", "post"),
    ("/api/v1/admin/users/{user_id}/reactivate", "post"),
    ("/api/v1/admin/admins", "get"),
    ("/api/v1/admin/admins", "post"),
    ("/api/v1/admin/admins/{user_id}", "patch"),
    ("/api/v1/admin/admins/{user_id}/deactivate", "post"),
    ("/api/v1/admin/admins/{user_id}/resend-invite", "post"),
}


def test_p09_openapi_contract() -> None:
    response = make_api(None).get("/api/v1/schema?format=json")
    assert response.status_code == 200
    schema = response.json()
    validate(schema)  # a valid OpenAPI document
    paths = schema["paths"]
    missing = sorted((p, m) for p, m in ENDPOINTS if m not in paths.get(p, {}))
    assert not missing, f"endpoints missing from the schema: {missing}"
    for path, method in ENDPOINTS:
        operation = paths[path][method]
        assert operation.get("operationId") and operation.get("responses"), (path, method)
        assert any(code.startswith("2") for code in operation["responses"]), (path, method)
    login_codes = paths["/api/v1/auth/login"]["post"]["responses"]
    assert {"200", "400", "401", "403", "423", "429"} <= set(login_codes)
    login_examples = login_codes["200"]["content"]["application/json"]["examples"]
    assert any("mfa" in name.lower() for name in login_examples), list(login_examples)
    error_examples = {  # spectacular writes example names in CamelCase
        name.lower()
        for operation in (paths["/api/v1/auth/login/mfa"]["post"], paths["/api/v1/auth/mfa/enroll"]["post"])
        for response in operation["responses"].values()
        for content in response.get("content", {}).values()
        for name in content.get("examples", {})
    }
    wanted = {"mfainvalidcode", "mfatokeninvalid", "adminwebonly", "mfaalreadyenrolled", "accountlocked"}
    assert wanted <= error_examples, sorted(error_examples)


# --- P10 is `make test`: every PLAT and AUTH test passing together. ------------------------------------------------
