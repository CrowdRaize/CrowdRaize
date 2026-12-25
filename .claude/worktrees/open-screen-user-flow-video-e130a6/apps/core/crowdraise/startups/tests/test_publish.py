# mypy: ignore-errors
# ruff: noqa: E501, S101
import pytest

from crowdraise.events.models import OutboxEvent
from crowdraise.startups import publish_checks
from crowdraise.startups import services as startups
from crowdraise.startups.models import Artifact, Startup
from crowdraise.startups.tests.helpers import (
    API,
    admin,
    api,
    code,
    complete_pitch,
    details,
    founder,
    investor,
    ready_startup,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _issuer(c, sid):  # type: ignore[no-untyped-def]
    assert (
        c.patch(
            f"{API}/startups/{sid}/issuer",
            {"legal_entity_name": "HandyLoop Inc", "entity_state": "TX", "ein": "12-3456789"},
            format="json",
        ).status_code
        == 200
    )


def test_pitch_t61_publish_success(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    _issuer(c, sid)
    slug = Startup.objects.get(pk=sid).slug
    r = c.post(f"{API}/startups/{sid}/publish", {}, format="json")
    j = r.json()
    assert r.status_code == 200 and j["status"] == "published" and j["published_at"] and j["slug"] == slug
    assert OutboxEvent.objects.filter(type="startup.published").count() == 1


def test_pitch_t62_publish_refusals(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    r = c.post(f"{API}/startups/{sid}/publish", {}, format="json")
    assert r.status_code == 409 and code(r) == "not_ready_to_publish" and "status_ready" in details(r)["missing"]
    assert c.post(f"{API}/startups/{sid}/publish", {"surprise": 1}, format="json").status_code == 400


def test_pitch_t62_missing_artifact_and_twice(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    _issuer(c, sid)
    Artifact.objects.filter(startup_id=sid, kind="summary").update(status="failed")
    r = c.post(f"{API}/startups/{sid}/publish", {}, format="json")
    assert details(r)["missing"] == ["artifacts_ready"]
    Artifact.objects.filter(startup_id=sid, kind="summary").update(status="ready")
    assert c.post(f"{API}/startups/{sid}/publish", {}, format="json").status_code == 200
    r = c.post(f"{API}/startups/{sid}/publish", {}, format="json")
    assert r.status_code == 409 and code(r) == "illegal_transition"


def test_pitch_t63_public_view(settings) -> None:  # type: ignore[no-untyped-def]
    owner, c, sid = ready_startup(settings)
    _issuer(c, sid)
    c.post(f"{API}/startups/{sid}/publish", {}, format="json")
    j = api(investor()).get(f"{API}/startups/{sid}/public").json()
    flat = str(j)
    assert j["preview"] is False and j["ai_analysis"]["advisory_scope"] == "information_only"
    assert len(j["documents"]) == 4 and all(
        k not in flat for k in ("quality", "scores", "weighted", "job_id", "12-3456789", "ein", "legal_entity")
    )
    assert owner.email not in flat


def test_pitch_t64_public_visibility(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    inv = api(investor())
    assert inv.get(f"{API}/startups/{sid}/public").status_code == 404
    assert c.get(f"{API}/startups/{sid}/public").json()["preview"] is True
    Startup.objects.filter(pk=sid).update(status="published", moderation_state="hidden")
    assert inv.get(f"{API}/startups/{sid}/public").status_code == 404
    Startup.objects.filter(pk=sid).update(status="funded", moderation_state="visible")
    assert inv.get(f"{API}/startups/{sid}/public").status_code == 200


def test_pitch_t65_poc_link(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    assert c.get(f"{API}/startups/{sid}/public").json()["poc_url"] is None
    startups.set_live_demo_url(Startup.objects.get(pk=sid), "https://demo.example.com", actor=admin())
    assert c.get(f"{API}/startups/{sid}/public").json()["poc_url"] == "https://demo.example.com"


def test_pitch_t66_check_registry(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    _issuer(c, sid)
    publish_checks.register("extra", lambda s: ["x"])
    try:
        r = c.post(f"{API}/startups/{sid}/publish", {}, format="json")
        assert "x" in details(r)["missing"]
    finally:
        publish_checks.unregister("extra")
