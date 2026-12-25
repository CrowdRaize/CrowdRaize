"""AUTH-F11 tests (test README section 3.4): authenticator-app enrolment, two-step admin sign-in, recovery codes, the
2FA lock, web-only admin sessions and the `RequiresMfa` rule."""

import time
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.db import connection
from django.utils import timezone

from crowdraise.auth import mfa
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
from crowdraise.auth.tests.test_access import concrete, real_routes

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.urls("crowdraise.auth.tests.urls"),
]

AUDIT = "/api/v1/admin/audit"
ME = url("me")
FAR = 3600.0  # seconds; a code from this far away is outside the ±1 step window
RECOVERY_FORMAT = r"^[abcdefghjkmnpqrstuvwxyz23456789]{4}-[abcdefghjkmnpqrstuvwxyz23456789]{4}$"


def wrong_code(admin: Any) -> str:
    return totp_now(admin, now=time.time() + FAR)


def step_one(email: str, *, client: str = "web") -> Any:
    return login(make_api(client), email, PASSWORD)


def step_two(token: str, code: str, *, client: str | None = "web") -> Any:
    return make_api(client).post(url("login/mfa"), {"mfa_token": token, "code": code}, format="json")


def challenge(admin: Any) -> str:
    response = step_one(admin.email)
    assert response.status_code == 200 and response.json()["mfa_required"] is True, response.content
    return str(response.json()["mfa_token"])


def enrol(admin: Any) -> tuple[Any, list[str]]:
    """Sign in (unenrolled), set up the authenticator app and return the upgraded client and the recovery codes."""
    client, _ = signed_in(admin.email, PASSWORD)
    assert client.post(url("mfa/enroll"), {}, format="json").status_code == 200
    confirmed = client.post(url("mfa/enroll/confirm"), {"code": totp_now(admin)}, format="json")
    assert confirmed.status_code == 200, confirmed.content
    return client, list(confirmed.json()["recovery_codes"])


# --- T47 ------------------------------------------------------------------------------------------------------------


def test_auth_t47_an_unenrolled_admin_gets_a_session_without_the_second_factor() -> None:
    admin = AdminFactory(super=True, enrolled=False)
    response = step_one(admin.email)
    assert response.status_code == 200 and "mfa_required" not in response.json()
    assert not RefreshToken.objects.get(user=admin).mfa
    client, _ = signed_in(admin.email, PASSWORD)
    me = client.get(ME).json()
    assert me["admin"]["mfa_enrolled"] is False and me["admin"]["mfa_session"] is False


def test_auth_t47_every_admin_route_needs_an_mfa_session() -> None:
    admin = AdminFactory(super=True, enrolled=False)
    client, _ = signed_in(admin.email, PASSWORD)
    checked = []
    for route, pattern in real_routes():
        if not route.startswith("api/v1/admin/"):
            continue
        view_class = pattern.callback.cls  # type: ignore[attr-defined]
        method = next(m for m in ("get", "post", "patch", "delete") if hasattr(view_class, m))
        response = getattr(client, method)(concrete(route), {}, format="json")
        assert response.status_code == 403 and error_code(response) == "mfa_required", f"{method.upper()} /{route}"
        checked.append(route)
    assert len(checked) >= 8, checked


def test_auth_t47_a_user_who_is_not_an_admin_still_hears_forbidden_role() -> None:
    client, _ = signed_in(UserFactory().email, PASSWORD)
    response = client.get(AUDIT)
    assert response.status_code == 403 and error_code(response) == "forbidden_role"


def test_auth_t47_the_restricted_session_can_enrol_and_sign_out() -> None:
    admin = AdminFactory(enrolled=False)
    client, _ = signed_in(admin.email, PASSWORD)
    assert client.get(ME).status_code == 200
    assert client.post(url("mfa/enroll"), {}, format="json").status_code == 200
    assert client.get(url("sessions")).status_code == 200
    changed = client.post(
        url("password/change"),
        {"current_password": PASSWORD, "new_password": "a brand new admin passphrase 2026"},
        format="json",
    )
    assert changed.status_code == 200, changed.content
    bearer(
        client, changed.json()["access_token"]
    )  # a password change signs the other sessions out and issues a new one
    assert client.post(url("logout-all"), {}, format="json").status_code == 204


# --- T48 ------------------------------------------------------------------------------------------------------------


def test_auth_t48_enrolment() -> None:
    admin = AdminFactory(super=True, enrolled=False)
    client, _ = signed_in(admin.email, PASSWORD)
    started = client.post(url("mfa/enroll"), {}, format="json")
    assert started.status_code == 200
    body = started.json()
    uri = body["otpauth_uri"]
    assert uri.startswith("otpauth://totp/CrowdRaise:") and f"secret={body['secret']}" in uri
    assert "issuer=CrowdRaise" in uri and "digits=6" in uri and "period=30" in uri
    assert len(body["secret"]) == 32  # 160 bits in base32
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT totp_secret FROM {AdminProfile._meta.db_table} WHERE user_id = %s", [admin.pk])  # noqa: S608 - a table name from the model
        stored = cursor.fetchone()[0]
    assert stored.startswith("v1:") and body["secret"] not in stored

    wrong = client.post(url("mfa/enroll/confirm"), {"code": wrong_code(admin)}, format="json")
    assert wrong.status_code == 400 and error_code(wrong) == "mfa_invalid_code"
    assert wrong.json()["error"]["details"]["attempts_left"] == 4
    assert not AdminProfile.objects.get(user=admin).totp_confirmed_at

    confirmed = client.post(url("mfa/enroll/confirm"), {"code": totp_now(admin)}, format="json")
    assert confirmed.status_code == 200
    codes = confirmed.json()["recovery_codes"]
    assert len(codes) == len(set(codes)) == 10
    import re

    assert all(re.fullmatch(RECOVERY_FORMAT, code) for code in codes)
    profile = AdminProfile.objects.get(user=admin)
    assert profile.totp_confirmed_at is not None and len(profile.recovery_codes) == 10
    assert all(code not in str(profile.recovery_codes) for code in codes)  # only hashes are stored
    assert all(entry.startswith("argon2") for entry in profile.recovery_codes)
    assert RefreshToken.objects.get(user=admin).mfa is True  # the current session now counts as MFA
    assert client.get(AUDIT).status_code == 200
    me = client.get(ME).json()["admin"]
    assert me["mfa_enrolled"] is True and me["mfa_session"] is True

    again = client.post(url("mfa/enroll"), {}, format="json")
    assert again.status_code == 409 and error_code(again) == "mfa_already_enrolled"


def test_auth_t48_enrolling_twice_replaces_an_unconfirmed_secret_and_needs_a_started_enrolment() -> None:
    admin = AdminFactory(enrolled=False)
    client, _ = signed_in(admin.email, PASSWORD)
    early = client.post(url("mfa/enroll/confirm"), {"code": "123456"}, format="json")
    assert early.status_code == 409
    first = client.post(url("mfa/enroll"), {}, format="json").json()["secret"]
    second = client.post(url("mfa/enroll"), {}, format="json").json()["secret"]
    assert first != second and AdminProfile.objects.get(user=admin).totp_secret == second


def test_auth_t48_only_admins_can_use_the_enrolment_endpoints() -> None:
    client, _ = signed_in(UserFactory().email, PASSWORD)
    for path in ("mfa/enroll", "mfa/enroll/confirm", "mfa/recovery-codes"):
        response = client.post(url(path), {}, format="json")
        assert response.status_code == 403 and error_code(response) == "forbidden_role", path
    assert make_api().post(url("mfa/enroll"), {}, format="json").status_code == 401


# --- T49 ------------------------------------------------------------------------------------------------------------


def test_auth_t49_two_step_login() -> None:
    admin = AdminFactory(super=True)
    first = step_one(admin.email)
    assert first.status_code == 200
    body = first.json()
    assert body["mfa_required"] is True and body["expires_in"] == 300 and "access_token" not in body
    assert "cr_refresh" not in first.cookies and not RefreshToken.objects.filter(user=admin).exists()

    second = step_two(body["mfa_token"], totp_now(admin))
    assert second.status_code == 200, second.content
    assert second.json()["access_token"] and "cr_refresh" in second.cookies
    assert second.json()["user"]["admin"]["mfa_session"] is True
    assert RefreshToken.objects.get(user=admin).mfa is True

    reused = step_two(body["mfa_token"], totp_now(admin, now=time.time() + 30))
    assert reused.status_code == 401 and error_code(reused) == "mfa_token_invalid"


def test_auth_t49_wrong_code_keeps_the_challenge_and_counts() -> None:
    admin = AdminFactory()
    token = challenge(admin)
    wrong = step_two(token, wrong_code(admin))
    assert wrong.status_code == 400 and error_code(wrong) == "mfa_invalid_code"
    assert wrong.json()["error"]["details"]["attempts_left"] == 4
    assert AdminProfile.objects.get(user=admin).failed_2fa_count == 1  # committed although the request failed
    assert step_two(token, totp_now(admin)).status_code == 200  # the same challenge still works


def test_auth_t49_the_challenge_expires_and_unknown_tokens_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    admin = AdminFactory()
    assert mfa.CHALLENGE_TTL_S == 300
    monkeypatch.setattr(mfa, "CHALLENGE_TTL_S", 1)
    token = challenge(admin)
    time.sleep(1.5)
    expired = step_two(token, totp_now(admin))
    assert expired.status_code == 401 and error_code(expired) == "mfa_token_invalid"
    unknown = step_two("not-a-token", "123456")
    assert unknown.status_code == 401 and error_code(unknown) == "mfa_token_invalid"


def test_auth_t49_step_two_validation_and_client_header() -> None:
    admin = AdminFactory()
    token = challenge(admin)
    assert step_two(token, "", client="web").status_code == 400
    missing = step_two(token, totp_now(admin), client=None)
    assert missing.status_code == 400 and error_code(missing) == "validation_error"
    assert step_two(token, totp_now(admin)).status_code == 200


def test_auth_t49_an_admin_suspended_between_the_steps_is_refused() -> None:
    admin = AdminFactory()
    token = challenge(admin)
    AdminProfile.objects.filter(user=admin).update(deactivated_at=timezone.now())
    refused = step_two(token, totp_now(admin))
    assert refused.status_code == 401 and error_code(refused) == "mfa_token_invalid"


# --- T50 ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("offset", "accepted"), [(-30, True), (30, True), (0, True), (-90, False), (90, False)], ids=lambda v: str(v)
)
def test_auth_t50_totp_window(offset: int, accepted: bool) -> None:
    admin = AdminFactory()
    token = challenge(admin)
    response = step_two(token, totp_now(admin, now=time.time() + offset))
    assert (response.status_code == 200) is accepted, response.content


def test_auth_t50_a_used_code_cannot_be_used_again() -> None:
    admin = AdminFactory()
    code = totp_now(admin)
    assert step_two(challenge(admin), code).status_code == 200
    replay = step_two(challenge(admin), code)
    assert replay.status_code == 400 and error_code(replay) == "mfa_invalid_code"
    older = step_two(challenge(admin), totp_now(admin, now=time.time() - 30))  # an earlier step than the used one
    assert older.status_code == 400
    assert step_two(challenge(admin), totp_now(admin, now=time.time() + 30)).status_code == 200  # a later one is fine


def test_auth_t50_enrolment_confirmation_cannot_be_replayed_to_sign_in() -> None:
    admin = AdminFactory(enrolled=False)
    client, _ = signed_in(admin.email, PASSWORD)
    client.post(url("mfa/enroll"), {}, format="json")
    code = totp_now(admin)
    assert client.post(url("mfa/enroll/confirm"), {"code": code}, format="json").status_code == 200
    assert step_two(challenge(admin), code).status_code == 400  # the code that confirmed the enrolment is spent


# --- T51 ------------------------------------------------------------------------------------------------------------


def test_auth_t51_recovery_codes_work_once_in_any_casing() -> None:
    admin = AdminFactory(super=True, enrolled=False)
    _, codes = enrol(admin)
    first = step_two(challenge(admin), codes[0].upper().replace("-", ""))
    assert first.status_code == 200 and "recovery_codes_left" not in first.json()
    assert len(AdminProfile.objects.get(user=admin).recovery_codes) == 9
    again = step_two(challenge(admin), codes[0])
    assert again.status_code == 400 and error_code(again) == "mfa_invalid_code"
    assert step_two(challenge(admin), codes[1]).status_code == 200


def test_auth_t51_a_warning_appears_when_two_or_fewer_are_left(audit_rows: Any) -> None:
    admin = AdminFactory(super=True, enrolled=False)
    _, codes = enrol(admin)
    AdminProfile.objects.filter(user=admin).update(
        recovery_codes=AdminProfile.objects.get(user=admin).recovery_codes[:4]
    )
    left = []
    for code in codes[:4]:
        response = step_two(challenge(admin), code)
        assert response.status_code == 200, response.content
        left.append(response.json().get("recovery_codes_left"))
    assert left == [None, 2, 1, 0]
    assert [row.data["codes_left"] for row in audit_rows("admin.recovery_code_used")] == [3, 2, 1, 0]


def test_auth_t51_regenerating_needs_an_mfa_session_and_replaces_every_code() -> None:
    admin = AdminFactory(super=True, enrolled=False)
    restricted, _ = signed_in(admin.email, PASSWORD)
    denied = restricted.post(url("mfa/recovery-codes"), {}, format="json")
    assert denied.status_code == 403 and error_code(denied) == "mfa_required"
    upgraded, old = enrol(admin)
    fresh = upgraded.post(url("mfa/recovery-codes"), {}, format="json")
    assert fresh.status_code == 200
    new = fresh.json()["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(old)
    assert step_two(challenge(admin), old[0]).status_code == 400
    assert step_two(challenge(admin), new[0]).status_code == 200


def test_auth_t51_a_malformed_recovery_code_is_just_a_wrong_code() -> None:
    admin = AdminFactory()
    for bad in ("hello", "abcd-efgh-ijkl", "0000-0000", "12345"):
        response = step_two(challenge(admin), bad)
        assert response.status_code == 400 and error_code(response) == "mfa_invalid_code", bad


# --- T52 ------------------------------------------------------------------------------------------------------------


def test_auth_t52_five_wrong_codes_lock_the_account_and_alert_every_super_admin(
    mailbox: Any, drain: Any, outbox_types: Any, audit_rows: Any
) -> None:
    target = AdminFactory(permissions=["audit"], email="target@example.com")
    first = AdminFactory(super=True, email="sa1@example.com")
    second = AdminFactory(super=True, email="sa2@example.com")
    gone = AdminFactory(super=True, email="sa3@example.com")
    AdminProfile.objects.filter(user=gone).update(deactivated_at=timezone.now())
    token = challenge(target)
    for left in (4, 3, 2, 1):
        response = step_two(token, wrong_code(target))
        assert response.status_code == 400 and response.json()["error"]["details"]["attempts_left"] == left
    fifth = step_two(token, wrong_code(target))
    assert fifth.status_code == 423 and error_code(fifth) == "account_locked"
    assert 0 < fifth.json()["error"]["details"]["retry_after_s"] <= 900
    profile = AdminProfile.objects.get(user=target)
    assert profile.failed_2fa_count == 5 and profile.locked_until is not None

    drain()
    for admin in (first, second):
        assert any("locked" in subject.lower() for subject in mailbox.subjects(admin.email)), admin.email
    assert not mailbox.to(gone.email) and not mailbox.to(target.email)
    assert "admin.2fa_locked" in outbox_types()
    assert len(audit_rows("admin.2fa_failed")) == 5 and len(audit_rows("admin.2fa_locked")) == 1

    during = step_two(token, totp_now(target))  # the right code does not help while locked
    assert during.status_code == 423
    assert step_one(target.email).status_code == 423  # nor does signing in again


def test_auth_t52_the_lock_ends_after_fifteen_minutes_and_a_success_resets_the_counter() -> None:
    admin = AdminFactory(email="lock@example.com")
    token = challenge(admin)
    for _ in range(5):
        step_two(token, wrong_code(admin))
    later = timezone.now() + timedelta(minutes=15, seconds=5)
    with time_machine.travel(later, tick=False):
        response = step_two(token, totp_now(admin, now=later.timestamp()))
        assert response.status_code == 200, response.content
    profile = AdminProfile.objects.get(user=admin)
    assert profile.failed_2fa_count == 0 and profile.locked_until is None


def test_auth_t52_failures_before_a_success_do_not_carry_over() -> None:
    admin = AdminFactory()
    token = challenge(admin)
    for _ in range(3):
        step_two(token, wrong_code(admin))
    assert step_two(token, totp_now(admin)).status_code == 200
    assert AdminProfile.objects.get(user=admin).failed_2fa_count == 0
    again = challenge(admin)
    for left in (4, 3, 2, 1):
        assert step_two(again, wrong_code(admin)).json()["error"]["details"]["attempts_left"] == left


def test_auth_t52_old_failures_are_forgotten_after_a_quiet_period() -> None:
    admin = AdminFactory()
    token = challenge(admin)
    for _ in range(4):
        step_two(token, wrong_code(admin))
    later = timezone.now() + timedelta(minutes=16)
    with time_machine.travel(later, tick=False):
        response = step_two(token, wrong_code(admin))
    assert response.status_code == 400 and response.json()["error"]["details"]["attempts_left"] == 4


# --- T53 ------------------------------------------------------------------------------------------------------------


def test_auth_t53_admins_cannot_sign_in_on_mobile() -> None:
    for enrolled in (True, False):
        admin = AdminFactory(enrolled=enrolled)
        response = step_one(admin.email, client="mobile")
        assert response.status_code == 403 and error_code(response) == "admin_web_only"
        assert not RefreshToken.objects.filter(user=admin).exists()
    admin = AdminFactory()
    wrong_password = login(make_api("mobile"), admin.email, "not the password at all")
    assert wrong_password.status_code == 401  # the password is checked before the client is
    second = step_two(challenge(admin), totp_now(admin), client="mobile")
    assert second.status_code == 403 and error_code(second) == "admin_web_only"


def test_auth_t53_admin_refresh_is_web_only_and_ends_twelve_hours_after_sign_in() -> None:
    admin = AdminFactory(super=True)
    client, _ = signed_in(admin.email, PASSWORD)
    raw = client.cookies["cr_refresh"].value
    mobile = make_api("mobile").post(url("token/refresh"), {"refresh_token": raw}, format="json")
    assert mobile.status_code == 403 and error_code(mobile) == "admin_web_only"

    refreshed = make_api("web")
    refreshed.cookies["cr_refresh"] = raw
    ok = refreshed.post(url("token/refresh"), {}, format="json")
    assert ok.status_code == 200 and ok.json()["user"]["admin"]["mfa_session"] is True
    row = RefreshToken.objects.filter(user=admin, revoked_at__isnull=True).get()
    assert row.expires_at <= row.family_started_at + timedelta(hours=12)

    RefreshToken.objects.filter(user=admin).update(family_started_at=timezone.now() - timedelta(hours=12, seconds=1))
    late = make_api("web")
    late.cookies["cr_refresh"] = ok.cookies["cr_refresh"].value
    expired = late.post(url("token/refresh"), {}, format="json")
    assert expired.status_code == 401 and error_code(expired) == "invalid_refresh_token"


def test_auth_t53_ordinary_users_are_not_capped_at_twelve_hours() -> None:
    user = UserFactory()
    client, _ = signed_in(user.email, PASSWORD)
    RefreshToken.objects.filter(user=user).update(family_started_at=timezone.now() - timedelta(hours=13))
    fresh = make_api("web")
    fresh.cookies["cr_refresh"] = client.cookies["cr_refresh"].value
    assert fresh.post(url("token/refresh"), {}, format="json").status_code == 200


# --- T54 ------------------------------------------------------------------------------------------------------------


def test_auth_t54_ending_the_session_ends_admin_access() -> None:
    admin = AdminFactory(super=True)
    client, _ = signed_in(admin.email, PASSWORD)
    assert client.get(AUDIT).status_code == 200
    family = RefreshToken.objects.get(user=admin).family_id
    assert client.delete(url(f"sessions/{family}")).status_code == 204
    after = client.get(AUDIT)
    assert after.status_code == 403 and error_code(after) == "mfa_required"


def test_auth_t54_a_second_session_without_mfa_has_no_admin_access() -> None:
    admin = AdminFactory(super=True, enrolled=False)
    full, _ = enrol(admin)
    started = step_one(admin.email).json()  # now enrolled: both steps; the next 30 s step, as the first is spent
    second = step_two(started["mfa_token"], totp_now(admin, now=time.time() + 30))
    assert second.status_code == 200, second.content
    restricted = make_api("web")
    bearer(restricted, second.json()["access_token"])
    assert restricted.get(AUDIT).status_code == 200
    stray = RefreshToken.objects.filter(user=admin).order_by("created_at").last()
    assert stray is not None
    RefreshToken.objects.filter(family_id=stray.family_id).update(mfa=False)
    assert restricted.get(AUDIT).status_code == 403
    assert full.get(AUDIT).status_code == 200


def test_auth_t54_the_mfa_check_costs_one_query(django_assert_num_queries: Any) -> None:
    admin = AdminFactory(super=True)
    client, _ = signed_in(admin.email, PASSWORD)
    with django_assert_num_queries(2):  # the user and profile in one query, then the session
        assert client.get(ME).status_code == 200


# --- T55 ------------------------------------------------------------------------------------------------------------


def test_auth_t55_no_secret_code_or_token_is_logged_or_audited(caplog: Any, json_logs: list[dict[str, Any]]) -> None:
    from crowdraise.audit.models import AuditLog

    admin = AdminFactory(super=True, enrolled=False)
    client, _ = signed_in(admin.email, PASSWORD)
    started = client.post(url("mfa/enroll"), {}, format="json").json()
    code = totp_now(admin)
    codes = client.post(url("mfa/enroll/confirm"), {"code": code}, format="json").json()["recovery_codes"]
    token = challenge(admin)
    wrong = wrong_code(admin)
    step_two(token, wrong)
    step_two(token, wrong)
    step_two(token, codes[0])
    for _ in range(5):
        step_two(challenge(admin), wrong)  # the lock, with its audit entries and notifications
    secrets = [started["secret"], code, wrong, token, *codes]
    assert_no_secrets(caplog, json_logs, *secrets)
    audit_text = "\n".join(str(row.data) for row in AuditLog.objects.all())
    for secret in secrets:
        assert secret not in audit_text


def test_auth_t51_step_two_with_the_worst_case_recovery_code_stays_under_500_ms() -> None:
    """The last of ten codes costs ten Argon2 checks; the non-functional target is p95 < 500 ms (AUTH-F11)."""
    admin = AdminFactory(super=True, enrolled=False)
    _, codes = enrol(admin)
    durations = []
    for _ in range(10):
        token = challenge(admin)
        AdminProfile.objects.filter(user=admin).update(failed_2fa_count=0, last_failed_2fa_at=None, locked_until=None)
        started = time.perf_counter()
        wrong = step_two(token, "zzzz-zzzz")  # a wrong recovery code checks every hash: the worst case
        durations.append(time.perf_counter() - started)
        assert wrong.status_code == 400
    durations.sort()
    p95 = durations[int(len(durations) * 0.95) - 1]
    median = durations[len(durations) // 2]
    print(f"\nstep 2, ten Argon2 checks: median {median * 1000:.0f} ms, p95 {p95 * 1000:.0f} ms")  # noqa: T201
    assert p95 < 0.5
    right = step_two(challenge(admin), codes[0])
    assert right.status_code == 200
