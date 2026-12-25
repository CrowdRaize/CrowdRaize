# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F03 startup team members tests (POC-T14 through POC-T19)."""

from __future__ import annotations

import statistics
import time
import uuid

import pytest

from crowdraise.accounts.models import UserStatus
from crowdraise.audit.models import AuditLog
from crowdraise.notifications.models import Notification
from crowdraise.poc import members
from crowdraise.poc.models import StartupMember, StartupMemberRole
from crowdraise.poc.tests.factories import (
    API,
    api_for,
    drain,
    error_code,
    make_founder,
    make_startup,
    make_user,
)
from crowdraise.startups.models import Startup


@pytest.mark.django_db
def test_poc_t14_owner_invites_active_user_and_email_visibility() -> None:
    owner, startup = make_startup()
    editor = make_user()
    owner_api = api_for(owner)

    resp = owner_api.post(
        f"{API}/startups/{startup.pk}/members",
        {"email": editor.email},
        format="json",
    )
    assert resp.status_code == 202
    assert resp.json() == {"message": "If that person has an active CrowdRaise account, they have been invited."}

    drain()
    assert StartupMember.objects.filter(startup=startup, user=editor, role=StartupMemberRole.EDITOR).exists()
    assert Notification.objects.filter(user=editor, type="startup.member_invited").exists()
    assert AuditLog.objects.filter(action="poc.member_added", target_id=str(startup.pk)).exists()

    # Owner sees emails
    owner_list = owner_api.get(f"{API}/startups/{startup.pk}/members")
    assert owner_list.status_code == 200
    owner_rows = owner_list.json()["results"]
    assert len(owner_rows) == 2
    assert all("email" in row for row in owner_rows)

    # Editor does NOT see emails
    editor_api = api_for(editor)
    editor_list = editor_api.get(f"{API}/startups/{startup.pk}/members")
    assert editor_list.status_code == 200
    editor_rows = editor_list.json()["results"]
    assert len(editor_rows) == 2
    assert all("email" not in row for row in editor_rows)


@pytest.mark.django_db
def test_poc_t15_non_enumeration_identical_202_and_constant_timing() -> None:
    owner, startup = make_startup()
    suspended = make_user(status=UserStatus.SUSPENDED)
    existing_editor = make_user()
    owner_api = api_for(owner)

    # Add existing editor first
    first = owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": existing_editor.email}, format="json")
    assert first.status_code == 202
    expected_body = first.json()
    before_count = StartupMember.objects.filter(startup=startup).count()

    for email in ("nobody-exists@example.com", suspended.email, owner.email, existing_editor.email):
        r = owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": email}, format="json")
        assert r.status_code == 202
        assert r.json() == expected_body
    assert StartupMember.objects.filter(startup=startup).count() == before_count

    # Timing parity: unknown vs known email median difference <= 50 ms
    unknown_times: list[float] = []
    known_times: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": "missing@example.com"}, format="json")
        unknown_times.append((time.perf_counter() - t0) * 1000)

        t1 = time.perf_counter()
        owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": existing_editor.email}, format="json")
        known_times.append((time.perf_counter() - t1) * 1000)

    assert abs(statistics.median(unknown_times) - statistics.median(known_times)) <= 50.0


@pytest.mark.django_db
def test_poc_t16_eleventh_editor_returns_409_member_limit_reached() -> None:
    owner, startup = make_startup()
    owner_api = api_for(owner)

    for _ in range(10):
        u = make_user()
        r = owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": u.email}, format="json")
        assert r.status_code == 202

    eleventh = make_user()
    r11 = owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": eleventh.email}, format="json")
    assert r11.status_code == 409
    assert error_code(r11) == "member_limit_reached"


@pytest.mark.django_db
def test_poc_t17_editor_role_guards_self_removal_and_outsider_404() -> None:
    owner, startup = make_startup()
    editor1 = make_user()
    editor2 = make_user()
    outsider = make_user()

    owner_api = api_for(owner)
    assert (
        owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": editor1.email}, format="json").status_code
        == 202
    )
    assert (
        owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": editor2.email}, format="json").status_code
        == 202
    )

    editor1_api = api_for(editor1)
    # Editor cannot invite
    inv = editor1_api.post(f"{API}/startups/{startup.pk}/members", {"email": outsider.email}, format="json")
    assert inv.status_code == 403
    assert error_code(inv) == "forbidden_role"

    # Editor cannot remove another member
    rem_other = editor1_api.delete(f"{API}/startups/{startup.pk}/members/{editor2.pk}")
    assert rem_other.status_code == 403
    assert error_code(rem_other) == "forbidden_role"

    # Editor can remove self
    rem_self = editor1_api.delete(f"{API}/startups/{startup.pk}/members/{editor1.pk}")
    assert rem_self.status_code == 204
    assert not members.is_team_member(editor1, startup)

    # Outsider gets 404 identical to non-existent startup
    outsider_api = api_for(outsider)
    missing_id = uuid.uuid4()
    r_real = outsider_api.get(f"{API}/startups/{startup.pk}/members")
    r_miss = outsider_api.get(f"{API}/startups/{missing_id}/members")
    assert r_real.status_code == 404
    assert error_code(r_real) == "not_found"
    assert {k: v for k, v in r_real.json()["error"].items() if k != "request_id"} == {
        k: v for k, v in r_miss.json()["error"].items() if k != "request_id"
    }

    r_post = outsider_api.post(f"{API}/startups/{startup.pk}/members", {"email": outsider.email}, format="json")
    assert r_post.status_code == 404
    assert error_code(r_post) == "not_found"

    r_del = outsider_api.delete(f"{API}/startups/{startup.pk}/members/{editor2.pk}")
    assert r_del.status_code == 404
    assert error_code(r_del) == "not_found"


@pytest.mark.django_db
def test_poc_t18_cannot_remove_owner_and_suspend_reactivate_editor() -> None:
    owner, startup = make_startup()
    editor = make_user()
    owner_api = api_for(owner)
    assert (
        owner_api.post(f"{API}/startups/{startup.pk}/members", {"email": editor.email}, format="json").status_code
        == 202
    )

    # Cannot remove owner
    del_owner = owner_api.delete(f"{API}/startups/{startup.pk}/members/{owner.pk}")
    assert del_owner.status_code == 409
    assert error_code(del_owner) == "cannot_remove_owner"

    # Suspending editor drops access; reactivating restores it
    assert members.is_team_member(editor, startup) is True
    editor.status = UserStatus.SUSPENDED
    editor.save(update_fields=["status"])
    assert members.is_team_member(editor, startup) is False

    editor.status = UserStatus.ACTIVE
    editor.save(update_fields=["status"])
    assert members.is_team_member(editor, startup) is True


@pytest.mark.django_db
def test_poc_t19_owner_row_lazy_creation_and_uniqueness() -> None:
    founder = make_founder()
    # Create Startup directly without calling ensure_owner
    startup = Startup.objects.create(
        owner=founder,
        name="LazyOwnerCo",
        tagline="Tagline",
        industry="fintech",
        stage="mvp",
    )
    assert StartupMember.objects.filter(startup=startup, role=StartupMemberRole.OWNER).count() == 0

    # First access creates exactly one owner row
    founder_api = api_for(founder)
    r = founder_api.get(f"{API}/startups/{startup.pk}/members")
    assert r.status_code == 200
    assert StartupMember.objects.filter(startup=startup, user=founder, role=StartupMemberRole.OWNER).count() == 1

    # Calling ensure_owner again is idempotent
    members.ensure_owner(startup)
    assert StartupMember.objects.filter(startup=startup, role=StartupMemberRole.OWNER).count() == 1
