# mypy: ignore-errors
# ruff: noqa: E501, S101
import json

import pytest
from django.db import transaction
from jsonschema import Draft202012Validator

from crowdraise.events.models import OutboxEvent
from crowdraise.platform.errors import DomainError
from crowdraise.startups import context as ctx
from crowdraise.startups import services as startups
from crowdraise.startups.models import PitchSession, ProjectContext, Startup
from crowdraise.startups.tests.helpers import API, api, complete_pitch, founder, investor, new_startup

pytestmark = pytest.mark.django_db(transaction=True)


def test_pitch_t33_build_matches_schema(settings) -> None:  # type: ignore[no-untyped-def]
    owner = founder()
    sid = complete_pitch(api(owner), settings)
    row = ProjectContext.objects.get(startup_id=sid)
    from django.conf import settings as dj

    schema = json.loads((__import__("pathlib").Path(dj.SCHEMAS_DIR) / "project_context.v1.json").read_text())
    assert list(Draft202012Validator(schema).iter_errors(row.content)) == []
    s = Startup.objects.get(pk=sid)
    assert row.content["funding"]["ask_minor"] == s.funding_ask_minor and row.content["identity"]["name"] == s.name


def test_pitch_t34_incomplete_pitch() -> None:
    s = Startup.objects.get(pk=new_startup(api(founder())))
    with pytest.raises(DomainError) as exc:
        ctx.build(s)
    assert exc.value.code == "pitch_incomplete" and len(exc.value.details["missing_steps"]) == 9


def test_pitch_t35_versioning(settings) -> None:  # type: ignore[no-untyped-def]
    owner = founder()
    c = api(owner)
    sid = complete_pitch(c, settings)
    assert ProjectContext.objects.filter(startup_id=sid).count() == 1
    s = Startup.objects.get(pk=sid)
    session = PitchSession.objects.get(startup_id=sid)
    assert ctx.ensure_version(s, session=session)[0].version == 1
    v = s.version
    c.patch(f"{API}/startups/{sid}", {"version": v, "tagline": "A different tagline"}, format="json")
    from crowdraise.events.testing import drain

    drain()
    assert ProjectContext.objects.filter(startup_id=sid).count() == 2  # the tagline is part of the context identity
    c.patch(f"{API}/startups/{sid}", {"version": v + 1, "tagline": "A different tagline"}, format="json")
    drain()
    assert ProjectContext.objects.filter(startup_id=sid).count() == 2  # an unchanged value makes no new version
    assert OutboxEvent.objects.filter(type="context.versioned").count() >= 1


def test_pitch_t36_hash_stability() -> None:
    a = {"identity": {"name": "A", "tagline": "t"}, "problem": {"statement": "s"}}
    b = {"problem": {"statement": "s"}, "identity": {"tagline": "t", "name": "A"}}
    changed = {**a, "problem": {"statement": "t"}}
    assert ctx.canonical_hash(a) == ctx.canonical_hash(b) != ctx.canonical_hash(changed)


def test_pitch_t37_triggers(settings) -> None:  # type: ignore[no-untyped-def]
    from crowdraise.events.testing import drain

    owner = founder()
    c = api(owner)
    sid = complete_pitch(c, settings)
    s = Startup.objects.get(pk=sid)
    with transaction.atomic():
        startups.set_live_demo_url(s, "https://demo.example.com", actor=owner)
    drain()
    assert ProjectContext.objects.filter(startup_id=sid).count() == 1
    fresh = new_startup(c, "Early Co")
    c.patch(f"{API}/startups/{fresh}", {"version": 1, "name": "Early Co 2"}, format="json")
    drain()
    assert not ProjectContext.objects.filter(startup_id=fresh).exists()


def test_pitch_t39_markdown_has_no_ein(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    c.patch(
        f"{API}/startups/{sid}/issuer",
        {"legal_entity_name": "HandyLoop Inc", "entity_state": "TX", "ein": "12-3456789"},
        format="json",
    )
    md = ctx.render_markdown(ProjectContext.objects.get(startup_id=sid).content)
    assert "12-3456789" not in md and "123456789" not in md and "AI" in md.splitlines()[-1]


def test_pitch_t40_access(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    assert c.get(f"{API}/startups/{sid}/context").status_code == 200
    assert api(founder()).get(f"{API}/startups/{sid}/context").status_code == 404
    assert c.get(f"{API}/startups/{sid}/context/versions").status_code == 200
    Startup.objects.filter(pk=sid).update(status="published")
    inv = api(investor())
    assert inv.get(f"{API}/startups/{sid}/context").status_code == 200
    assert inv.get(f"{API}/startups/{sid}/context/versions").status_code in (403, 404)
    Startup.objects.filter(pk=sid).update(moderation_state="hidden")
    assert inv.get(f"{API}/startups/{sid}/context").status_code == 404


def test_pitch_t41_completed_payload(settings) -> None:  # type: ignore[no-untyped-def]
    sid = complete_pitch(api(founder()), settings)
    payload = OutboxEvent.objects.get(type="pitch.completed").payload
    assert (
        payload["startup_id"] == sid
        and payload["context_version"] == ProjectContext.objects.get(startup_id=sid).version
        and payload["session_id"]
    )
