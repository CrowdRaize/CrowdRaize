# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T12 .. T19 (ONBD-F02): wizard steps, completion rules, the status move and the `next_step` resolver."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connection

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.onboarding.models import OnboardingState
from crowdraise.onboarding.tests.helpers import (
    API,
    FOUNDER_BASICS,
    FULL,
    api,
    code,
    details,
    events_of,
    user_in,
)

pytestmark = pytest.mark.django_db
STEPS = {
    "founder": ["basics", "background", "startup_history", "cv", "identity"],
    "investor": ["basics", "background", "preferences", "cv", "identity"],
    "engineer": ["basics", "background", "identity"],
}
PROFILE = f"{API}/profile"


def complete(client, step):
    return client.post(f"{API}/steps/{step}/complete")


def fill(client, role):
    assert client.patch(PROFILE, FULL[role], format="json").status_code == 200


@pytest.mark.parametrize("role", ["founder", "investor", "engineer"])
def test_onbd_t12_steps_per_role_and_state(role) -> None:
    user = user_in(role=role)
    assert not OnboardingState.objects.filter(user=user).exists()
    body = api(user).get(f"{API}/state").json()
    assert [s["key"] for s in body["steps"]] == STEPS[role]
    assert all(s["status"] == "pending" for s in body["steps"])
    assert body["current_step"] == "basics" and body["progress_pct"] == 0
    assert OnboardingState.objects.filter(user=user).exists()  # created lazily
    client = api(user)
    fill(client, role)
    complete(client, "basics")
    client.post(f"{API}/steps/cv/skip") if "cv" in STEPS[role] else None
    state = client.get(f"{API}/state").json()
    done = sum(1 for s in state["steps"] if s["status"] in ("completed", "skipped"))
    assert state["progress_pct"] == int(done * 100 / len(STEPS[role]) + 0.5)
    assert state["current_step"] == next(s["key"] for s in state["steps"] if s["status"] == "pending")


@pytest.mark.parametrize(
    ("role", "step", "missing"),
    [
        ("founder", "basics", ["country", "date_of_birth"]),
        ("investor", "basics", ["country", "date_of_birth"]),
        ("engineer", "basics", ["country", "date_of_birth"]),
        ("founder", "background", ["headline", "background", "skills"]),
        ("engineer", "background", ["headline", "background", "skills"]),
        ("investor", "background", ["background", "investor_type"]),
        ("founder", "startup_history", ["startup_history"]),
        (
            "investor",
            "preferences",
            ["industries", "stages", "ticket_min_minor", "ticket_max_minor", "risk_appetite"],
        ),
    ],
)
def test_onbd_t13_step_incomplete_lists_missing(role, step, missing) -> None:
    r = complete(api(user_in(role=role)), step)
    assert r.status_code == 400 and code(r) == "step_incomplete" and details(r)["missing"] == missing


def test_onbd_t13_us_basics_without_state_lists_state() -> None:
    client = api(user_in(country="US"))
    r = complete(client, "basics")
    assert details(r)["missing"] == ["date_of_birth", "state"]


def test_onbd_t14_out_of_order_twice_and_unknown() -> None:
    client = api(user_in())
    fill(client, "founder")
    assert complete(client, "startup_history").status_code == 200  # out of order
    assert complete(client, "background").status_code == 200
    again = complete(client, "background")
    assert again.status_code == 200 and again.json()["steps"][1]["status"] == "completed"
    assert complete(client, "preferences").status_code == 404  # another role's step
    r = complete(client, "nonsense")
    assert r.status_code == 404 and code(r) == "not_found"


def test_onbd_t15_identity_and_skip_rules() -> None:
    founder = api(user_in())
    r = complete(founder, "identity")
    assert r.status_code == 400 and code(r) == "step_not_manual"
    assert founder.post(f"{API}/steps/cv/skip").status_code == 200
    assert api(user_in(role=Role.INVESTOR)).post(f"{API}/steps/cv/skip").status_code == 200
    assert api(user_in(role=Role.ENGINEER)).post(f"{API}/steps/cv/skip").status_code == 404
    r = founder.post(f"{API}/steps/background/skip")
    # only the optional CV step can be skipped; the URL pattern for other steps is not routed
    assert r.status_code in (400, 404, 405)


def test_onbd_t16_status_moves_once_when_required_steps_done() -> None:
    user = user_in()
    client = api(user)
    fill(client, "founder")
    complete(client, "basics")
    complete(client, "background")
    user.refresh_from_db()
    assert user.status == UserStatus.PENDING_ONBOARDING
    state = complete(client, "startup_history").json()
    user.refresh_from_db()
    assert user.status == UserStatus.PENDING_VERIFICATION and state["current_step"] == "cv"
    assert len(events_of("user.status_changed")) == 1
    assert AuditLog.objects.filter(action="user.status_changed", target_id=str(user.pk)).count() == 1
    assert OnboardingState.objects.get(user=user).completed_at is not None
    complete(client, "startup_history")
    client.post(f"{API}/steps/cv/skip")
    assert len(events_of("user.status_changed")) == 1  # repeating does nothing


def test_onbd_t17_active_user_edits_a_step() -> None:
    user = user_in(UserStatus.ACTIVE)
    client = api(user)
    fill(client, "founder")
    assert complete(client, "basics").status_code == 200
    user.refresh_from_db()
    assert user.status == UserStatus.ACTIVE
    client.patch(PROFILE, {"headline": ""}, format="json")  # an edit that empties a field
    steps = client.get(f"{API}/state").json()["steps"]
    assert steps[0]["status"] == "completed"  # a completed step is never reopened by profile edits
    assert events_of("user.status_changed") == []


def test_onbd_t18_next_step_resolver() -> None:
    def next_step(user):
        return api(user).get("/api/v1/auth/me").json()["next_step"]

    pending = user_in()
    assert next_step(pending) == "basics"
    client = api(pending)
    fill(client, "founder")
    complete(client, "basics")
    assert next_step(pending) == "background"
    verification = user_in(UserStatus.PENDING_VERIFICATION)
    assert next_step(verification) == "identity"
    OnboardingState.objects.filter(user=verification).delete()
    assert next_step(user_in(UserStatus.REJECTED)) == "identity"
    assert next_step(user_in(UserStatus.ACTIVE)) is None
    assert next_step(AdminFactory()) is None
    from crowdraise.auth import next_step as auth_next_step

    assert auth_next_step.resolve_next_step(user_in(UserStatus.PENDING_EMAIL)) == "verify_email"  # AUTH answers first


def test_onbd_t18_await_verification_after_identity_completed() -> None:
    user = user_in(UserStatus.PENDING_VERIFICATION)
    client = api(user)
    client.get(f"{API}/state")
    row = OnboardingState.objects.get(user=user)
    for step in row.steps:
        if step["key"] == "identity":
            step["status"] = "completed"
    row.save()
    assert client.get("/api/v1/auth/me").json()["next_step"] == "await_verification"


@pytest.mark.django_db(transaction=True)
def test_onbd_t19_concurrent_last_two_steps_move_status_once() -> None:
    user = user_in()
    client = api(user)
    fill(client, "founder")
    complete(client, "basics")
    clients = [api(user), api(user)]

    def finish(args):
        c, step = args
        try:
            return c.post(f"{API}/steps/{step}/complete").status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(finish, zip(clients, ("background", "startup_history"), strict=True)))
    assert statuses == [200, 200]
    assert User.objects.get(pk=user.pk).status == UserStatus.PENDING_VERIFICATION
    assert len(events_of("user.status_changed")) == 1
    assert FOUNDER_BASICS  # shared fixture import kept for parity with the other modules


def test_onbd_choose_role_first_question() -> None:
    user = user_in(role=Role.UNASSIGNED)
    client = api(user)
    state = client.get(f"{API}/state").json()
    assert state["current_step"] == "role" and state["next_step"] == "choose_role"
    assert code(client.get(PROFILE)) == "forbidden_role"
    assert client.post(f"{API}/role", {"role": "admin"}, format="json").status_code == 400
    chosen = client.post(f"{API}/role", {"role": "investor"}, format="json").json()
    assert [s["key"] for s in chosen["steps"]] == STEPS["investor"]
    assert code(client.post(f"{API}/role", {"role": "founder"}, format="json")) == "role_already_chosen"
    assert events_of("user.role_chosen") == [{"user_id": str(user.pk), "role": "investor"}]
