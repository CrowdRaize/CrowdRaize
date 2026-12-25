# mypy: ignore-errors
# ruff: noqa: E501, S101
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from crowdraise.accounts.models import UserStatus
from crowdraise.events.models import OutboxEvent
from crowdraise.platform.errors import DomainError
from crowdraise.startups import services as startups
from crowdraise.startups.models import Startup, StartupStatus
from crowdraise.startups.tests.helpers import API, admin, admin_api, api, code, founder, investor, new_startup

pytestmark = pytest.mark.django_db(transaction=True)


def test_pitch_t01_create() -> None:
    c = api(founder())
    r = c.post(f"{API}/startups", {"name": "HandyLoop", "industry": "ecommerce", "stage": "mvp"}, format="json")
    j = r.json()
    assert r.status_code == 201 and j["status"] == "draft" and j["currency"] == "USD" and j["version"] == 1
    assert j["slug"] == "handyloop" and j["is_owner"] is True


def test_pitch_t02_slug_collision() -> None:
    c = api(founder())
    slugs = [Startup.objects.get(pk=new_startup(c, "HandyLoop")).slug for _ in range(3)]
    assert slugs == ["handyloop", "handyloop-2", "handyloop-3"]


def test_pitch_t03_currency_must_be_usd() -> None:
    r = api(founder()).post(
        f"{API}/startups", {"name": "A Co", "industry": "saas", "stage": "idea", "currency": "EUR"}, format="json"
    )
    assert r.status_code == 400 and code(r) == "validation_error"


def test_pitch_t04_roles_and_states() -> None:
    r = api(investor()).post(f"{API}/startups", {"name": "A Co", "industry": "saas", "stage": "idea"}, format="json")
    assert r.status_code == 403 and code(r) == "forbidden_role"
    pending = founder()
    pending.status = UserStatus.PENDING_VERIFICATION
    pending.save()
    r = api(pending).post(f"{API}/startups", {"name": "A Co", "industry": "saas", "stage": "idea"}, format="json")
    assert r.status_code == 403 and code(r) == "account_not_active"
    from rest_framework.test import APIClient

    assert APIClient().post(f"{API}/startups", {}, format="json").status_code == 401


def test_pitch_t05_list_own_only_newest_first() -> None:
    owner, other = founder(), founder()
    c = api(owner)
    ids = [new_startup(c, f"Co {i}") for i in range(3)]
    new_startup(api(other), "Theirs")
    r = c.get(f"{API}/startups")
    got = [s["id"] for s in r.json()["results"]]
    assert r.status_code == 200 and got == ids[::-1]
    assert api(investor()).get(f"{API}/startups").status_code == 403


@pytest.mark.parametrize(
    ("status", "moderation", "investor_sees"),
    [
        ("draft", "visible", False),
        ("pitching", "visible", False),
        ("ready", "visible", False),
        ("published", "visible", True),
        ("funded", "visible", True),
        ("closed", "visible", True),
        ("published", "hidden", False),
        ("published", "removed", False),
    ],
)
def test_pitch_t06_visibility_matrix(status: str, moderation: str, investor_sees: bool) -> None:
    owner = founder()
    sid = new_startup(api(owner))
    Startup.objects.filter(pk=sid).update(status=status, moderation_state=moderation)
    assert (api(investor()).get(f"{API}/startups/{sid}").status_code == 200) is investor_sees
    assert api(owner).get(f"{API}/startups/{sid}").status_code == 200
    assert admin_api(admin()).get(f"{API}/startups/{sid}").status_code == 200
    assert (api(founder()).get(f"{API}/startups/{sid}").status_code == 200) is investor_sees


def test_pitch_t07_other_founder_gets_404() -> None:
    sid = new_startup(api(founder()))
    other = api(founder())
    for r in (
        other.patch(f"{API}/startups/{sid}", {"version": 1, "name": "X"}, format="json"),
        other.delete(f"{API}/startups/{sid}"),
        other.patch(f"{API}/startups/{sid}/issuer", {"ein": "12-3456789"}, format="json"),
        other.post(f"{API}/startups/{sid}/publish", {}, format="json"),
    ):
        assert r.status_code == 404 and code(r) == "not_found"


def test_pitch_t08_patch_rules() -> None:
    c = api(founder())
    sid = new_startup(c)
    assert c.patch(f"{API}/startups/{sid}", {"name": "New"}, format="json").status_code == 400
    for field, value in (("funding_ask_minor", 5), ("status", "ready"), ("slug", "x"), ("currency", "USD")):
        r = c.patch(f"{API}/startups/{sid}", {"version": 1, field: value}, format="json")
        assert r.status_code == 400 and field in str(r.json()), field
    r = c.patch(f"{API}/startups/{sid}", {"version": 1, "tagline": "Fresh tagline"}, format="json")
    assert r.status_code == 200 and r.json()["version"] == 2
    r = c.patch(f"{API}/startups/{sid}", {"version": 1, "tagline": "Stale"}, format="json")
    assert r.status_code == 409 and code(r) == "version_conflict"
    event = OutboxEvent.objects.filter(type="startup.updated").latest("created_at")
    assert event.payload["changed_fields"] == ["tagline"]


def test_pitch_t09_slug_frozen_after_publish() -> None:
    c = api(founder())
    sid = new_startup(c, "Old Name")
    r = c.patch(f"{API}/startups/{sid}", {"version": 1, "name": "Brand New"}, format="json")
    assert r.json()["slug"] == "brand-new"
    Startup.objects.filter(pk=sid).update(status="published", published_at="2026-01-01T00:00:00Z")
    v = Startup.objects.get(pk=sid).version
    r = c.patch(f"{API}/startups/{sid}", {"version": v, "name": "Another"}, format="json")
    assert r.json()["slug"] == "brand-new"


def test_pitch_t10_delete_rules() -> None:
    c = api(founder())
    sid, busy = new_startup(c), new_startup(c, "Busy")
    assert c.delete(f"{API}/startups/{sid}").status_code == 204 and not Startup.objects.filter(pk=sid).exists()
    Startup.objects.filter(pk=busy).update(status="pitching")
    r = c.delete(f"{API}/startups/{busy}")
    assert r.status_code == 409 and code(r) == "startup_not_draft"


def test_pitch_t11_status_machine() -> None:
    owner = founder()
    sid = new_startup(api(owner))
    allowed = startups.ALLOWED_TRANSITIONS
    for frm in StartupStatus.values:
        for to in StartupStatus.values:
            Startup.objects.filter(pk=sid).update(status=frm)
            s = Startup.objects.get(pk=sid)
            if to in allowed.get(frm, frozenset()):
                assert startups.set_status(s, to, actor=owner).status == to
            else:
                with pytest.raises(DomainError) as exc:
                    startups.set_status(s, to, actor=owner)
                assert exc.value.code == "illegal_transition"


def test_pitch_t12_set_moderation() -> None:
    owner = founder()
    s = Startup.objects.get(pk=new_startup(api(owner)))
    with pytest.raises(Exception) as exc:  # noqa: PT011
        startups.set_moderation(s, "hidden", actor=admin(), reason="short")
    assert "reason" in str(exc.value) or getattr(exc.value, "code", "") == "validation_error"
    startups.set_moderation(s, "hidden", actor=admin(), reason="policy violation found")
    s.refresh_from_db()
    assert s.moderation_state == "hidden"
    assert OutboxEvent.objects.filter(type="startup.moderation_changed").exists()


def test_pitch_t13_live_demo_url() -> None:
    s = Startup.objects.get(pk=new_startup(api(founder())))
    for bad in ("http://example.com/x", "https://example.com/" + "a" * 500):
        with pytest.raises(Exception):  # noqa: B017, PT011
            startups.set_live_demo_url(s, bad, actor=None)
    startups.set_live_demo_url(s, "https://demo.example.com", actor=None)
    s.refresh_from_db()
    assert s.live_demo_url == "https://demo.example.com"


def test_pitch_t14_list_query_count_is_constant() -> None:
    owner = founder()
    c = api(owner)
    for i in range(3):
        new_startup(c, f"Few {i}")
    with CaptureQueriesContext(connection) as few:
        c.get(f"{API}/startups")
    for i in range(30):
        new_startup(c, f"Many {i}")
    with CaptureQueriesContext(connection) as many:
        c.get(f"{API}/startups?limit=50")
    assert len(many) <= len(few) + 2
