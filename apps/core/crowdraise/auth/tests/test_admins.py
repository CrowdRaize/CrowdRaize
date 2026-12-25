"""AUTH-F10 tests (test README section 4): admin profiles, invitations, permissions and the Super Admin rules."""

import io
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from crowdraise.accounts.models import Role, User
from crowdraise.audit.models import AuditLog
from crowdraise.auth.models import PERMISSION_AREAS, AdminProfile, RefreshToken
from crowdraise.auth.tests.conftest import assert_rows_have_no_pii, error_code, login, make_api, signed_in, url
from crowdraise.auth.tests.factories import PASSWORD, AdminFactory, UserFactory

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.urls("crowdraise.auth.tests.urls")]

ADMINS = "/api/v1/admin/admins"
STRONG = "an admin passphrase for 2026"


def super_client() -> tuple[User, Any]:
    admin = AdminFactory(super=True, email="root@example.com")
    client, _ = signed_in(admin.email, PASSWORD)
    return admin, client


def invite(client: Any, email: str = "ops@example.com", **over: Any) -> Any:
    body = {
        "email": email,
        "full_name": "Ops Admin",
        "is_super_admin": False,
        "permissions": ["kyc"],
        "reason": "New KYC reviewer",
        **over,
    }
    return client.post(ADMINS, body, format="json")


def test_auth_t41_createadmin_super_makes_a_profile(monkeypatch: pytest.MonkeyPatch, audit_rows: Any) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("a long admin passphrase 2026\n"))
    out = io.StringIO()
    call_command("createadmin", email="root@crowdraise.test", super=True, password_stdin=True, stdout=out)
    user = User.objects.get(email="root@crowdraise.test")
    profile = AdminProfile.objects.get(user=user)
    assert profile.is_super_admin and profile.permissions == [] and profile.created_by is None
    assert "/admin/login" in out.getvalue() and "authenticator" in out.getvalue()
    assert audit_rows("admin.created")[0].data["via"] == "createadmin"
    client, _ = signed_in(user.email, "a long admin passphrase 2026")
    me = client.get(url("me")).json()
    assert me["admin"] == {
        "is_super_admin": True,
        "permissions": sorted(PERMISSION_AREAS),
        "mfa_enrolled": False,
        "mfa_session": False,
    }
    assert len(me["admin"]["permissions"]) == 10


def test_auth_t41_a_normal_admin_has_only_its_areas() -> None:
    admin = AdminFactory(permissions=["kyc", "audit"])
    client, _ = signed_in(admin.email, PASSWORD)
    assert client.get(url("me")).json()["admin"]["permissions"] == ["audit", "kyc"]
    founder, _ = signed_in(UserFactory().email, PASSWORD)
    assert "admin" not in founder.get(url("me")).json()


def test_auth_t42_invite_and_accept(mailbox: Any, audit_rows: Any, outbox_types: Any) -> None:
    root, client = super_client()
    created = invite(client)
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "invited" and body["permissions"] == ["kyc"] and body["mfa_enrolled"] is False
    assert body["created_by"] == str(root.pk) and body["is_super_admin"] is False
    user = User.objects.get(email="ops@example.com")
    assert user.role == Role.ADMIN and not user.has_usable_password() and user.email_verified_at is None
    assert not user.is_staff
    token = mailbox.last_token("ops@example.com", "/admin/accept-invite")
    assert "invited to the CrowdRaise Admin Panel" in mailbox.subjects("ops@example.com")[0]
    assert "admin.created" in outbox_types()
    created_row = audit_rows("admin.created")[-1].data
    assert (created_row["user_id"], created_row["super"], created_row["via"]) == (str(user.pk), False, "invite")
    assert created_row["reason"] == "New KYC reviewer" and created_row["after"]["permissions"] == ["kyc"]
    weak = make_api("web").post(url("admin-invite/accept"), {"token": token, "password": "password1234"}, format="json")
    assert weak.status_code == 400 and error_code(weak) == "weak_password"
    accepted = make_api("web").post(url("admin-invite/accept"), {"token": token, "password": STRONG}, format="json")
    assert accepted.status_code == 200 and "authenticator" in accepted.json()["message"]
    again = make_api("web").post(url("admin-invite/accept"), {"token": token, "password": STRONG}, format="json")
    assert again.status_code == 400 and error_code(again) == "token_invalid"
    assert login(make_api("web"), "ops@example.com", STRONG).status_code == 200
    assert audit_rows("admin.invite_accepted")


def test_auth_t42_expired_resent_and_duplicate_invites(mailbox: Any) -> None:
    _, client = super_client()
    invite(client)
    first = mailbox.last_token("ops@example.com", "/admin/accept-invite")
    resent = client.post(
        f"{ADMINS}/{User.objects.get(email='ops@example.com').pk}/resend-invite", {"reason": "lost"}, format="json"
    )
    assert resent.status_code == 200
    second = mailbox.last_token("ops@example.com", "/admin/accept-invite")
    assert first != second
    public = make_api("web")
    stale = public.post(url("admin-invite/accept"), {"token": first, "password": STRONG}, format="json")
    assert stale.status_code == 400 and error_code(stale) == "token_invalid"
    with time_machine.travel(timezone.now() + timedelta(hours=72, seconds=1), tick=False):
        late = public.post(url("admin-invite/accept"), {"token": second, "password": STRONG}, format="json")
    assert late.status_code == 400
    assert (
        public.post(url("admin-invite/accept"), {"token": second, "password": STRONG}, format="json").status_code == 200
    )
    done = client.post(
        f"{ADMINS}/{User.objects.get(email='ops@example.com').pk}/resend-invite", {"reason": "x"}, format="json"
    )
    assert done.status_code == 409 and error_code(done) == "already_accepted"
    taken = invite(client, "OPS@example.com")
    assert taken.status_code == 409 and error_code(taken) == "email_in_use"
    founder = UserFactory(email="founder@example.com")
    assert invite(client, founder.email).status_code == 409


def test_auth_t42_validation_and_list(mailbox: Any) -> None:
    _, client = super_client()
    assert invite(client, permissions=["nope"]).status_code == 400
    assert invite(client, reason="").status_code == 400
    assert invite(client, "a@example.com").status_code == 201
    accepted = AdminFactory(email="b@example.com")
    listing = client.get(ADMINS).json()
    assert {row["email"]: row["status"] for row in listing["results"]} == {
        "root@example.com": "active",
        "a@example.com": "invited",
        "b@example.com": "active",
    }
    assert listing["next_cursor"] is None
    assert [r["email"] for r in client.get(f"{ADMINS}?status=invited").json()["results"]] == ["a@example.com"]
    assert client.get(f"{ADMINS}?status=weird").status_code == 400
    assert accepted.pk


@pytest.mark.parametrize("area", PERMISSION_AREAS)
def test_auth_t43_each_area_opens_only_itself(area: str) -> None:
    admin = AdminFactory(permissions=[area])
    client, _ = signed_in(admin.email, PASSWORD)
    for other in PERMISSION_AREAS:
        response = client.get(f"/api/v1/_area/{other}")
        if other == area:
            assert response.status_code == 200, other
        else:
            assert response.status_code == 403 and error_code(response) == "forbidden_role", other
    assert client.get("/api/v1/_super-only").status_code == 403


def test_auth_t43_real_admin_routes_follow_the_areas(audit_rows: Any) -> None:
    target = UserFactory()
    auditor, _ = signed_in(AdminFactory(permissions=["audit"]).email, PASSWORD)
    accounts, _ = signed_in(AdminFactory(permissions=["accounts"]).email, PASSWORD)
    suspend = f"/api/v1/admin/users/{target.pk}/suspend"
    assert auditor.get("/api/v1/admin/audit").status_code == 200
    assert accounts.get("/api/v1/admin/audit").status_code == 403
    assert auditor.post(suspend, {"reason": "x"}, format="json").status_code == 403
    assert accounts.post(suspend, {"reason": "x"}, format="json").status_code == 200
    for client in (auditor, accounts):
        assert client.get(ADMINS).status_code == 403  # admin management is for Super Admins only


def test_auth_t43_members_and_super_admins() -> None:
    for role in (Role.FOUNDER, Role.INVESTOR, Role.ENGINEER):
        client, _ = signed_in(UserFactory(role=role).email, PASSWORD)
        for route in ("/api/v1/admin/audit", ADMINS, "/api/v1/_area/kyc"):
            assert client.get(route).status_code == 403, (role, route)
    _, boss = super_client()
    for area in PERMISSION_AREAS:
        assert boss.get(f"/api/v1/_area/{area}").status_code == 200
    assert boss.get("/api/v1/_super-only").status_code == 200
    assert boss.get("/api/v1/admin/audit").status_code == 200


def test_auth_t43_changing_permissions_takes_effect_at_once() -> None:
    _, boss = super_client()
    invited = AdminFactory(permissions=["kyc"], email="mid@example.com")
    client, _ = signed_in(invited.email, PASSWORD)
    assert client.get("/api/v1/admin/audit").status_code == 403
    patch = boss.patch(
        f"{ADMINS}/{invited.pk}", {"permissions": ["kyc", "audit"], "reason": "needs audit"}, format="json"
    )
    assert patch.status_code == 200 and patch.json()["permissions"] == ["audit", "kyc"]
    assert client.get("/api/v1/admin/audit").status_code == 200  # the same access token


def test_auth_t44_nobody_changes_themselves_and_the_last_super_admin_stays() -> None:
    root, boss = super_client()
    own = boss.patch(f"{ADMINS}/{root.pk}", {"is_super_admin": False, "reason": "x"}, format="json")
    assert own.status_code == 403 and error_code(own) == "cannot_modify_self"
    assert boss.post(f"{ADMINS}/{root.pk}/deactivate", {"reason": "x"}, format="json").status_code == 403
    second = AdminFactory(super=True, email="second@example.com")
    ok = boss.patch(f"{ADMINS}/{second.pk}", {"is_super_admin": False, "reason": "demote"}, format="json")
    assert ok.status_code == 200 and ok.json()["is_super_admin"] is False
    assert not AdminProfile.objects.get(user=second).is_super_admin


def test_auth_t44_parallel_mutual_demotion_leaves_one_super_admin() -> None:
    a = AdminFactory(super=True, email="a@example.com")
    b = AdminFactory(super=True, email="b@example.com")
    client_a, _ = signed_in(a.email, PASSWORD)
    client_b, _ = signed_in(b.email, PASSWORD)
    barrier = threading.Barrier(2)

    def demote(client: Any, victim: User) -> tuple[int, str]:
        barrier.wait()
        try:
            response = client.patch(f"{ADMINS}/{victim.pk}", {"is_super_admin": False, "reason": "race"}, format="json")
            return response.status_code, response.json().get("error", {}).get("code", "")
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(demote, client_a, b)
        second = pool.submit(demote, client_b, a)
        results = sorted([first.result(), second.result()])
    assert results == [(200, ""), (409, "last_super_admin")]
    assert AdminProfile.objects.filter(is_super_admin=True, deactivated_at__isnull=True).count() == 1


def test_auth_t44_a_super_admin_can_deactivate_another_while_two_remain(audit_rows: Any) -> None:
    root, boss = super_client()
    other = AdminFactory(super=True, email="other@example.com")
    assert boss.post(f"{ADMINS}/{other.pk}/deactivate", {"reason": "ok"}, format="json").status_code == 200
    assert AdminProfile.objects.filter(is_super_admin=True, deactivated_at__isnull=True).get().user_id == root.pk


def test_auth_t45_deactivated_admin_is_locked_out(audit_rows: Any) -> None:
    _, boss = super_client()
    victim = AdminFactory(permissions=["audit"], email="gone@example.com")
    client, body = signed_in(victim.email, PASSWORD)
    response = boss.post(f"{ADMINS}/{victim.pk}/deactivate", {"reason": "left the team"}, format="json")
    assert response.status_code == 200 and response.json()["status"] == "deactivated"
    assert client.get("/api/v1/admin/audit").status_code == 401  # old access token: revoked
    assert not RefreshToken.objects.filter(user=victim, revoked_at__isnull=True).exists()
    refused = login(make_api("web"), victim.email, PASSWORD)
    assert refused.status_code == 401 and error_code(refused) == "invalid_credentials"
    victim.refresh_from_db()
    assert victim.email == "gone@example.com" and victim.deleted_at is None  # not anonymised
    row = audit_rows("admin.deactivated")[0]
    assert row.target_id == str(victim.pk) and row.data["reason"] == "left the team"
    assert body["access_token"]
    unknown = boss.post(f"{ADMINS}/{uuid.uuid4()}/deactivate", {"reason": "x"}, format="json")
    assert unknown.status_code == 404
    not_admin = boss.post(f"{ADMINS}/{UserFactory().pk}/deactivate", {"reason": "x"}, format="json")
    assert not_admin.status_code == 404


def test_auth_t46_audit_entries_for_admin_actions(audit_rows: Any) -> None:
    root, boss = super_client()
    invite(boss, "new@example.com")
    target = AdminProfile.objects.get(user__email="new@example.com")
    boss.patch(f"{ADMINS}/{target.user_id}", {"permissions": ["audit"], "reason": "scope change"}, format="json")
    boss.post(f"{ADMINS}/{target.user_id}/deactivate", {"reason": "done"}, format="json")
    updated = audit_rows("admin.updated")[0]
    assert updated.data["before"] == {"is_super_admin": False, "permissions": ["kyc"]}
    assert updated.data["after"] == {"is_super_admin": False, "permissions": ["audit"]}
    assert updated.data["reason"] == "scope change" and updated.actor_role == "super_admin"
    assert updated.actor_id == root.pk
    assert audit_rows("admin.deactivated")[0].data["after"] == {"status": "deactivated"}
    rows = list(AuditLog.objects.filter(action__startswith="admin."))
    assert rows
    assert_rows_have_no_pii(rows)
    for row in rows:
        assert "new@example.com" not in str(row.data)


def test_auth_t46_a_plain_admin_is_recorded_as_admin(audit_rows: Any) -> None:
    admin = AdminFactory(permissions=["accounts"])
    client, _ = signed_in(admin.email, PASSWORD)
    client.post(f"/api/v1/admin/users/{UserFactory().pk}/suspend", {"reason": "r"}, format="json")
    assert audit_rows("user.status_changed")[0].actor_role == "admin"


def test_auth_t46_me_queries_stay_flat() -> None:
    from django.db import connection as conn
    from django.test.utils import CaptureQueriesContext

    admin = AdminFactory(super=True)
    client, _ = signed_in(admin.email, PASSWORD)
    with CaptureQueriesContext(conn) as queries:
        assert client.get(url("me")).status_code == 200
    assert len(queries) <= 2  # the user with its admin profile, and nothing per permission
