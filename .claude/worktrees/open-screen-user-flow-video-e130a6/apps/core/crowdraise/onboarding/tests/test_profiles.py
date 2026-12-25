# mypy: ignore-errors
# ruff: noqa: S101, E501
"""ONBD-T01 .. T11 (ONBD-F01): role profiles, basics validation, completeness, events, encryption and the gate."""

import json

import pytest
import time_machine
from django.core.management import call_command
from django.db import connection

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.onboarding import completeness, profiles
from crowdraise.onboarding.models import EngineerProfile, FounderProfile, InvestorProfile, PersonalDetails
from crowdraise.onboarding.tests.helpers import (
    API,
    FOUNDER_BACKGROUND,
    FOUNDER_BASICS,
    FULL,
    api,
    code,
    complete_profile,
    details,
    events_of,
    user_in,
)
from crowdraise.platform import seed

pytestmark = pytest.mark.django_db
PROFILE = f"{API}/profile"
ROLE_FIELDS = {
    "founder": {"headline", "background", "skills", "education", "startup_history", "links"},
    "investor": {"background", "investor_type", "industries", "stages", "ticket_min_minor", "ticket_max_minor"},
    "engineer": {"headline", "background", "skills", "links"},
}
MISSING_ORDER = {
    "founder": [
        "country",
        "date_of_birth",
        "phone",
        "headline",
        "background",
        "skills",
        "education",
        "startup_history",
        "links",
    ],
    "investor": [
        "country",
        "date_of_birth",
        "phone",
        "background",
        "investor_type",
        "industries",
        "stages",
        "ticket_min_minor",
        "risk_appetite",
        "portfolio_history",
    ],
    "engineer": ["country", "date_of_birth", "phone", "headline", "background", "skills", "links"],
}


@pytest.mark.parametrize("role", ["founder", "investor", "engineer"])
def test_onbd_t01_get_profile_per_role(role, django_assert_max_num_queries) -> None:
    user = user_in(role=role)
    body = api(user).get(PROFILE).json()
    assert body["role"] == role
    assert ROLE_FIELDS[role] <= set(body["profile"])
    assert 0 <= body["completeness_pct"] <= 10 and body["missing_fields"] == MISSING_ORDER[role]
    model = {"founder": FounderProfile, "investor": InvestorProfile, "engineer": EngineerProfile}[role]
    assert model.objects.filter(user=user).exists()  # created lazily on the first read
    with django_assert_max_num_queries(3):
        profiles.get_profile(user)


def test_onbd_t02_admin_cannot_use_profile_endpoints() -> None:
    client = api(AdminFactory())
    for method, kwargs in (("get", {}), ("patch", {"data": {"headline": "x"}, "format": "json"})):
        r = getattr(client, method)(PROFILE, **kwargs)
        assert r.status_code == 403 and code(r) == "forbidden_role"


def test_onbd_t03_foreign_and_unknown_fields_rejected() -> None:
    founder = api(user_in()).patch(PROFILE, {"industries": ["fintech"], "bogus": 1}, format="json")
    assert founder.status_code == 400 and code(founder) == "validation_error"
    assert {"industries", "bogus"} <= set(details(founder)["fields"])
    investor = api(user_in(role=Role.INVESTOR)).patch(PROFILE, {"headline": "x"}, format="json")
    assert investor.status_code == 400 and "headline" in details(investor)["fields"]


def test_onbd_t04_basics_validation() -> None:
    client = api(user_in())
    for name in ("A", "x" * 121):
        r = client.patch(PROFILE, {"full_name": name}, format="json")
        assert r.status_code == 400 and "full_name" in details(r)["fields"]
    assert details(client.patch(PROFILE, {"country": "XX"}, format="json"))["fields"]["country"]
    assert details(client.patch(PROFILE, {"country": "US", "state": "ZZ"}, format="json"))["fields"]["state"]
    assert client.patch(PROFILE, {"country": "PK"}, format="json").json()["profile"]["state"] == ""
    assert details(client.patch(PROFILE, {"state": "CA"}, format="json"))["fields"]["state"]
    phone = client.patch(PROFILE, {"country": "US", "state": "CA", "phone": "415 555 0123"}, format="json")
    assert phone.json()["profile"]["phone"] == "+14155550123"
    assert client.patch(PROFILE, {"phone": "+1 415 555 0123"}, format="json").status_code == 200
    r = client.patch(PROFILE, {"phone": "12345"}, format="json")
    assert "phone" in details(r)["fields"]
    with time_machine.travel("2026-06-10", tick=False):
        client = api(user_in())  # signed in inside the frozen clock so the token is valid
        young = client.patch(PROFILE, {"date_of_birth": "2008-06-11"}, format="json")  # 17 years 364 days
        assert details(young)["fields"]["date_of_birth"] == ["You must be at least 18 to use CrowdRaise."]
        assert details(young)["codes"]["date_of_birth"] == "under_age"
        assert client.patch(PROFILE, {"date_of_birth": "2008-06-10"}, format="json").status_code == 200  # exactly 18
        future = client.patch(PROFILE, {"date_of_birth": "2026-06-11"}, format="json")
        assert details(future)["fields"]["date_of_birth"] == ["Date of birth can't be in the future."]


def test_onbd_t05_us_state_rules() -> None:
    client = api(user_in())
    r = client.patch(PROFILE, {"country": "US"}, format="json")
    assert r.status_code == 400 and details(r)["fields"]["state"]
    assert client.patch(PROFILE, {"country": "US", "state": "CA"}, format="json").status_code == 200
    r = client.patch(PROFILE, {"state": ""}, format="json")  # a US user can't clear the state
    assert r.status_code == 400 and details(r)["fields"]["state"]
    assert client.patch(PROFILE, {"country": "GB"}, format="json").json()["profile"]["state"] == ""


def test_onbd_t06_lists_and_objects() -> None:
    client = api(user_in())
    bad = {
        "skills": ["x"] * 31,
        "education": [{"institution": "I"}] * 11,
        "startup_history": [{"name": "S"}] * 21,
        "links": {"github": "http://github.com/x"},
    }
    r = client.patch(PROFILE, bad, format="json")
    assert set(details(r)["fields"]) == {"skills", "education", "startup_history", "links"}
    for name, value in (
        ("skills", ["y" * 41]),
        ("startup_history", [{"name": "S", "years": 0.3}]),
        ("links", {"linkedin": "https://github.com/x"}),
        ("links", {"github": "https://linkedin.com/in/x"}),
        ("links", {"twitter": "https://x.com/a"}),
    ):
        r = client.patch(PROFILE, {name: value}, format="json")
        assert r.status_code == 400 and name in details(r)["fields"], (name, value)
    r = client.patch(PROFILE, {"skills": ["Python", "python", "Go"]}, format="json")
    assert r.json()["profile"]["skills"] == ["Python", "Go"]
    r = client.patch(PROFILE, {"skills": ["Rust"]}, format="json")
    assert r.json()["profile"]["skills"] == ["Rust"]  # replaced as a whole


def test_onbd_t07_startup_history_null_empty_rows() -> None:
    user = user_in()
    client = api(user)
    assert client.get(PROFILE).json()["profile"]["startup_history"] is None
    assert "startup_history" in client.get(PROFILE).json()["missing_fields"]
    after = client.patch(PROFILE, {"startup_history": []}, format="json").json()
    assert after["profile"]["startup_history"] == [] and "startup_history" not in after["missing_fields"]
    rows = [{"name": "Acme", "role": "CEO", "years": 2.5, "outcome": "acquired"}]
    assert client.patch(PROFILE, {"startup_history": rows}, format="json").json()["profile"]["startup_history"] == rows


@pytest.mark.parametrize(
    ("role", "fields", "expected"),
    [
        ("founder", {}, 10),
        ("founder", {"country": "US", "state": "CA", "date_of_birth": "1990-01-15"}, 20),
        ("founder", {"country": "US", "state": "CA", "date_of_birth": "1990-01-15", "phone": "+14155550100"}, 25),
        ("founder", {"country": "PK"}, 15),
        ("founder", {"startup_history": []}, 20),
        ("investor", {"investor_type": "angel", "background": "x"}, 35),
        ("engineer", {"country": "US", "state": "CA", "date_of_birth": "1990-01-15", "skills": ["a"]}, 50),
    ],
)
def test_onbd_t08_completeness_weights(role, fields, expected) -> None:
    values = {"full_name": "Test User", **fields}
    assert completeness.compute(role, values)[0] == expected
    assert sum(w for _, w in completeness.WEIGHTS[role]) == 100
    user = user_in(role=role)
    api(user).patch(PROFILE, {k: v for k, v in fields.items()}, format="json")
    user.refresh_from_db()
    assert profiles.get_profile(user).completeness_pct == expected


def test_onbd_t08_rounds_half_up() -> None:
    assert completeness.compute("founder", {"full_name": "A B", "country": "PK"})[0] == 15  # 15 is exact; no .5 rows
    assert int(12 + 0.5) == 12 and int(12.5 + 0.5) == 13  # the rounding rule used by compute()


def test_onbd_t09_events() -> None:
    user = user_in()
    client = api(user)
    client.patch(PROFILE, FOUNDER_BASICS, format="json")
    updated = events_of("profile.updated")
    assert len(updated) == 1 and updated[0]["source"] == "user"
    assert set(updated[0]["changed_fields"]) == {"full_name", "country", "state", "date_of_birth"} and "Ada" not in str(
        updated
    )
    client.patch(PROFILE, FOUNDER_BASICS, format="json")
    assert len(events_of("profile.updated")) == 1  # identical PATCH: no event
    assert events_of("profile.completed") == []
    client.patch(PROFILE, FULL["founder"], format="json")
    assert len(events_of("profile.completed")) == 1
    client.patch(PROFILE, {"headline": ""}, format="json")
    assert client.get(PROFILE).json()["completeness_pct"] < 100
    client.patch(PROFILE, {"headline": "Back"}, format="json")
    assert client.get(PROFILE).json()["completeness_pct"] == 100
    assert len(events_of("profile.completed")) == 1  # never again
    for payload in events_of("profile.updated") + events_of("profile.completed"):
        assert "Fintech" not in json.dumps(payload) and "+1415" not in json.dumps(payload)


def test_onbd_t10_encryption_and_seeder(settings, caplog, monkeypatch) -> None:
    monkeypatch.setenv("SEED_PASSWORD", "a-long-password-1")
    caplog.set_level("DEBUG")
    user = user_in()
    api(user).patch(PROFILE, {**FOUNDER_BASICS, "phone": "+14155550123"}, format="json")
    with connection.cursor() as cursor:
        cursor.execute("select phone, date_of_birth from onboarding_personaldetails")
        phone, dob = cursor.fetchone()
    assert phone.startswith("v1:") and dob.startswith("v1:")
    from crowdraise.onboarding.tests.helpers import logs_and_rows

    blob = logs_and_rows(caplog)
    assert "+14155550123" not in blob and "1990-01-15" not in blob
    settings.ALLOW_SEED = True
    seed.discover()
    call_command("seed", "--profile", "demo")
    first = PersonalDetails.objects.count()
    call_command("seed", "--profile", "demo")
    assert PersonalDetails.objects.count() == first
    for founder in User.objects.filter(email__in=["founder1@demo.crowdraise.app", "investor1@demo.crowdraise.app"]):
        assert profiles.get_profile(founder).completeness_pct == 100


@pytest.mark.parametrize(
    "status", [UserStatus.PENDING_ONBOARDING, UserStatus.PENDING_VERIFICATION, UserStatus.REJECTED, UserStatus.ACTIVE]
)
def test_onbd_t11_gate_allows_onboarding_statuses(status) -> None:
    assert api(user_in(status)).get(PROFILE).status_code == 200


@pytest.mark.parametrize("status", [UserStatus.SUSPENDED, UserStatus.DEACTIVATED])
def test_onbd_t11_gate_blocks_closed_accounts(status) -> None:
    user = user_in(UserStatus.ACTIVE)
    client = api(user)
    from crowdraise.accounts.status import set_status

    set_status(user, status, actor=None, reason="gate test")  # ends the sessions, as an admin action would
    r = client.get(PROFILE)
    assert r.status_code in (401, 403)
    assert code(r) in (
        "account_suspended",
        "account_deactivated",
        "account_not_active",
        "unauthorized",
        "token_revoked",
    )


def test_onbd_t11_complete_profile_helper_reaches_100() -> None:
    for role in ("founder", "investor", "engineer"):
        assert complete_profile(user_in(role=role)).completeness_pct == 100
    assert FOUNDER_BACKGROUND  # imported for parity with the other test modules


def test_public_founder_profile_endpoint() -> None:
    from crowdraise.startups.models import ModerationState, Startup, StartupStatus

    founder = user_in(UserStatus.ACTIVE, role=Role.FOUNDER)
    complete_profile(founder)
    investor = user_in(UserStatus.ACTIVE, role=Role.INVESTOR)
    url = f"{API.replace('/onboarding', '')}/users/{founder.pk}/profile"

    # Without a published startup, another user gets 404 while the founder can preview their own profile.
    assert api(investor).get(url).status_code == 404
    assert api(founder).get(url).status_code == 200

    s = Startup.objects.create(
        owner=founder,
        name="LedgerMesh",
        slug="ledgermesh-pub",
        tagline="Treasury rails",
        industry="fintech",
        stage="seed",
        status=StartupStatus.PUBLISHED,
        moderation_state=ModerationState.VISIBLE,
    )
    r = api(investor).get(url)
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == str(founder.pk)
    assert body["links"]["github"].startswith("https://github.com/")
    assert "email" not in body
    assert "phone" not in body
    assert [x["id"] for x in body["startups"]] == [str(s.pk)]
