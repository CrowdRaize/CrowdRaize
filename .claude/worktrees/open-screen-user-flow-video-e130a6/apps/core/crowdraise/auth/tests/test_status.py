"""AUTH-F07 tests (test README section 3): the status machine, suspension, reactivation and self-deactivation."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from itertools import product
from typing import Any

import pytest
import time_machine
from django.db import connection
from django.utils import timezone

from crowdraise.accounts import status as account_status
from crowdraise.accounts.models import User, UserStatus
from crowdraise.accounts.status import ALLOWED, set_status
from crowdraise.audit.models import AuditLog
from crowdraise.auth import jwt
from crowdraise.auth.models import EmailToken, RefreshToken, SocialAccount
from crowdraise.auth.tests.conftest import bearer, error_code, login, make_api, signed_in, url
from crowdraise.auth.tests.factories import PASSWORD, AdminFactory, UserFactory
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db(transaction=True)

STATUSES = list(UserStatus.values)


@pytest.fixture(autouse=True)
def _clean_hooks() -> Any:
    hooks = list(account_status._status_hooks)
    guards = list(account_status._deactivation_guards)
    deact = list(account_status._deactivation_hooks)
    yield
    account_status._status_hooks[:] = hooks
    account_status._deactivation_guards[:] = guards
    account_status._deactivation_hooks[:] = deact


def admin_client() -> Any:
    admin = AdminFactory(permissions=["accounts"], email="boss@example.com")
    client, _ = signed_in(admin.email, PASSWORD)
    return admin, client


def suspend_url(user: User) -> str:
    return f"/api/v1/admin/users/{user.pk}/suspend"


def reactivate_url(user: User) -> str:
    return f"/api/v1/admin/users/{user.pk}/reactivate"


@pytest.mark.parametrize(("old", "new"), list(product(STATUSES, STATUSES)))
def test_auth_t36_transition_table(old: str, new: str, audit_rows: Any) -> None:
    user = UserFactory(status=old, status_before_suspension=UserStatus.ACTIVE if old == "suspended" else None)
    before = AuditLog.objects.count()
    if old == new:
        assert set_status(user, new, actor=None).status == new
        assert AuditLog.objects.count() == before  # no change, no audit entry
        return
    allowed = new in ALLOWED[old] or (old == "suspended" and new == "active")
    if allowed:
        assert set_status(user, new, actor=None).status == new
        user.refresh_from_db()
        assert user.status == new
        assert audit_rows("user.status_changed")[-1].data["before"] == {"status": old}
        assert audit_rows("user.status_changed")[-1].data["after"] == {"status": new}
    else:
        with pytest.raises(DomainError) as caught:
            set_status(user, new, actor=None)
        assert caught.value.code == "invalid_status_transition" and caught.value.status == 409
        assert caught.value.details == {"from": old, "to": new}
        user.refresh_from_db()
        assert user.status == old


def test_auth_t36_the_documented_transition_table_is_complete() -> None:
    assert set(ALLOWED) == set(STATUSES)
    assert ALLOWED["deactivated"] == frozenset()
    with pytest.raises(DomainError):
        set_status(UserFactory(pending_email=True), UserStatus.ACTIVE, actor=None)


def test_auth_t36_status_change_emits_audit_event_and_push(realtime: Any, outbox_types: Any, audit_rows: Any) -> None:
    user = UserFactory(pending_onboarding=True)
    set_status(user, UserStatus.PENDING_VERIFICATION, actor=user)
    assert "user.status_changed" in outbox_types()
    assert audit_rows("user.status_changed")[0].actor_id == user.pk
    pushes = [c for c in realtime.call_args_list if c.args[1] == "user.status_changed"]
    assert len(pushes) == 1
    assert pushes[0].args[0] == f"user:{user.pk}"
    assert pushes[0].args[2] == {"status": "pending_verification", "next_step": "identity"}


def test_auth_t37_suspend_and_reactivate(audit_rows: Any, mailbox: Any, drain: Any) -> None:
    admin, client = admin_client()
    target = UserFactory(email="target@example.com")
    victim, victim_body = signed_in(target.email, PASSWORD, "mobile")
    missing_reason = client.post(suspend_url(target), {}, format="json")
    assert missing_reason.status_code == 400 and error_code(missing_reason) == "validation_error"
    assert "reason" in missing_reason.json()["error"]["details"]["fields"]
    ok = client.post(suspend_url(target), {"reason": "Terms violation"}, format="json")
    assert ok.status_code == 200
    assert ok.json() == {"id": str(target.pk), "status": "suspended", "status_before_suspension": "active"}
    drain()
    assert RefreshToken.objects.filter(user=target, revoked_at__isnull=True).count() == 0
    assert victim.get(url("me")).status_code == 401  # the old access token is revoked
    assert login(make_api("web"), target.email, PASSWORD).status_code == 403
    assert error_code(login(make_api("web"), target.email, PASSWORD)) == "account_suspended"
    assert any("suspended" in s.lower() for s in mailbox.subjects(target.email))
    row = audit_rows("user.status_changed")[-1]
    assert row.data["before"] == {"status": "active"} and row.data["after"] == {"status": "suspended"}
    assert row.data["reason"] == "Terms violation" and row.actor_id == admin.pk
    back = client.post(reactivate_url(target), {"reason": "Appeal accepted"}, format="json")
    assert back.status_code == 200 and back.json()["status"] == "active"
    assert back.json()["status_before_suspension"] is None
    drain()
    assert any("active again" in m["text"] or "reinstated" in m["subject"].lower() for m in mailbox.to(target.email))
    assert login(make_api("web"), target.email, PASSWORD).status_code == 200


def test_auth_t37_reactivation_returns_to_the_previous_status() -> None:
    _, client = admin_client()
    target = UserFactory(pending_onboarding=True)
    assert client.post(suspend_url(target), {"reason": "Check"}, format="json").status_code == 200
    back = client.post(reactivate_url(target), {"reason": "Cleared"}, format="json")
    assert back.status_code == 200 and back.json()["status"] == "pending_onboarding"


def test_auth_t37_error_cases() -> None:
    admin, client = admin_client()
    other_admin = AdminFactory()
    refused = client.post(suspend_url(other_admin), {"reason": "x"}, format="json")
    assert refused.status_code == 409 and error_code(refused) == "cannot_suspend_admin"
    assert client.post(suspend_url(admin), {"reason": "x"}, format="json").status_code == 409
    assert client.post(f"/api/v1/admin/users/{uuid.uuid4()}/suspend", {"reason": "x"}, format="json").status_code == 404
    not_suspended = client.post(reactivate_url(UserFactory()), {"reason": "x"}, format="json")
    assert not_suspended.status_code == 409 and error_code(not_suspended) == "invalid_status_transition"
    pawn = UserFactory(email="pawn@example.com")
    member, _ = signed_in(pawn.email, PASSWORD)
    forbidden = member.post(suspend_url(UserFactory()), {"reason": "x"}, format="json")
    assert forbidden.status_code == 403 and error_code(forbidden) == "forbidden_role"
    too_long = client.post(suspend_url(UserFactory()), {"reason": "x" * 1001}, format="json")
    assert too_long.status_code == 400


def test_auth_t38_self_deactivation_anonymises_but_keeps_history(audit_rows: Any, outbox_types: Any) -> None:
    user = UserFactory(email="leaving@example.com", full_name="Leaving Person")
    SocialAccount.objects.create(user=user, provider="google", subject="g-x", email=user.email)
    client, _ = signed_in(user.email, PASSWORD)
    hooked: list[uuid.UUID] = []
    account_status.register_deactivation_hook(lambda u: hooked.append(u.pk))
    response = client.post(url("deactivate"), {"password": PASSWORD}, format="json")
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.email == f"deleted+{user.pk}@invalid" and user.full_name == "Deleted user"
    assert user.status == UserStatus.DEACTIVATED and user.deleted_at is not None and not user.has_usable_password()
    assert not SocialAccount.objects.filter(user=user).exists()
    assert not RefreshToken.objects.filter(user=user, revoked_at__isnull=True).exists()
    assert hooked == [user.pk]
    assert "user.deactivated" in outbox_types()
    deactivated = audit_rows("user.deactivated")[0]
    assert deactivated.target_id == str(user.pk)
    for row in AuditLog.objects.filter(target_id=str(user.pk)):  # no email or name in any entry
        text = str(row.data)
        assert "leaving@example.com" not in text and "Leaving Person" not in text
    assert error_code(login(make_api("web"), "leaving@example.com", PASSWORD)) == "invalid_credentials"
    register = make_api("web").post(
        url("register"),
        {"email": "leaving@example.com", "password": PASSWORD, "full_name": "New Me", "role": "founder"},
        format="json",
    )
    assert register.status_code == 202 and User.objects.filter(email="leaving@example.com").count() == 1


def test_auth_t38_open_link_tokens_are_removed() -> None:
    user = UserFactory()
    EmailToken.objects.create(
        user=user,
        purpose=EmailToken.Purpose.RESET_PASSWORD,
        token_hash="c" * 64,
        expires_at=timezone.now() + timedelta(hours=1),
    )
    client, _ = signed_in(user.email, PASSWORD)
    assert client.post(url("deactivate"), {"password": PASSWORD}, format="json").status_code == 200
    assert not EmailToken.objects.filter(user=user).exists()


def test_auth_t39_wrong_password_counts_towards_the_lockout() -> None:
    user = UserFactory()
    client, _ = signed_in(user.email, PASSWORD)
    for _ in range(4):
        bad = client.post(url("deactivate"), {"password": "not the password"}, format="json")
        assert bad.status_code == 400 and "password" in bad.json()["error"]["details"]["fields"]
    locked = client.post(url("deactivate"), {"password": "not the password"}, format="json")
    assert locked.status_code == 423 and error_code(locked) == "account_locked"
    user.refresh_from_db()
    assert user.status == UserStatus.ACTIVE
    missing = client.post(url("deactivate"), {}, format="json")
    assert missing.status_code in (400, 423)


def test_auth_t39_social_only_user_needs_a_fresh_token_and_confirmation() -> None:
    user = UserFactory(social_only=True)
    token, _ = jwt.mint_access(user, family_id=uuid.uuid4())
    client = bearer(make_api("web"), token)
    unconfirmed = client.post(url("deactivate"), {}, format="json")
    assert unconfirmed.status_code == 400 and "confirm" in unconfirmed.json()["error"]["details"]["fields"]
    # an access token issued 11 minutes ago is still valid (15 minute lifetime) but too old for this action
    with time_machine.travel(timezone.now() - timedelta(minutes=11), tick=False):
        old_token, _ = jwt.mint_access(user, family_id=uuid.uuid4())
    stale = bearer(make_api("web"), old_token).post(url("deactivate"), {"confirm": "DEACTIVATE"}, format="json")
    assert stale.status_code == 403 and error_code(stale) == "reauth_required"
    user.refresh_from_db()
    assert user.status == UserStatus.ACTIVE
    ok = client.post(url("deactivate"), {"confirm": "DEACTIVATE"}, format="json")
    assert ok.status_code == 200
    user.refresh_from_db()
    assert user.status == UserStatus.DEACTIVATED


def test_auth_t39_admin_and_blocked_deactivation() -> None:
    _, admin = admin_client()
    refused = admin.post(url("deactivate"), {"password": PASSWORD}, format="json")
    assert refused.status_code == 403 and error_code(refused) == "forbidden_role"
    user = UserFactory()
    client, _ = signed_in(user.email, PASSWORD)
    account_status.register_deactivation_guard(lambda u: "open_held_payment")
    blocked = client.post(url("deactivate"), {"password": PASSWORD}, format="json")
    assert blocked.status_code == 409 and error_code(blocked) == "deactivation_blocked"
    assert blocked.json()["error"]["details"] == {"reason": "open_held_payment"}
    user.refresh_from_db()
    assert user.status == UserStatus.ACTIVE and user.email != f"deleted+{user.pk}@invalid"


def test_auth_t40_hooks_receive_the_change() -> None:
    seen: list[tuple[str, str, str, Any]] = []
    account_status.register_status_hook(lambda u, old, new, actor: seen.append((str(u.pk), old, new, actor)))
    user = UserFactory(pending_onboarding=True)
    set_status(user, UserStatus.PENDING_VERIFICATION, actor=None)
    assert seen == [(str(user.pk), "pending_onboarding", "pending_verification", None)]


def test_auth_t40_two_parallel_suspensions_change_the_status_once(audit_rows: Any) -> None:
    admin = AdminFactory()
    user = UserFactory()
    barrier = threading.Barrier(2)

    def suspend() -> str:
        barrier.wait()
        try:
            return str(set_status(User.objects.get(pk=user.pk), UserStatus.SUSPENDED, actor=admin, reason="r").status)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: suspend(), range(2)))
    assert results == ["suspended", "suspended"]
    assert len(audit_rows("user.status_changed")) == 1
    user.refresh_from_db()
    assert user.status == UserStatus.SUSPENDED and user.status_before_suspension == UserStatus.ACTIVE
