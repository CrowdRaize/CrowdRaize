# mypy: ignore-errors
# ruff: noqa: E501, S101
import copy
from decimal import Decimal

import pytest
from django.utils import timezone

from crowdraise.events.models import OutboxEvent
from crowdraise.platform import ai_budget
from crowdraise.platform.errors import DomainError
from crowdraise.startups import quality
from crowdraise.startups.models import Artifact, ProjectContext
from crowdraise.startups.tests.helpers import (
    API,
    api,
    checker,
    code,
    complete_pitch,
    details,
    founder,
    gateway,
    investor,
    llm,
    ready_startup,
    run_jobs,
    script_artifact,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _ctx(sid):  # type: ignore[no-untyped-def]
    return ProjectContext.objects.get(startup_id=sid)


def test_pitch_t70_code_check_rules(settings) -> None:  # type: ignore[no-untyped-def]
    _, _, sid = ready_startup(settings)
    from crowdraise.startups.models import Artifact as A

    arts = {a.kind: a for a in A.objects.filter(startup_id=sid)}
    ctx = _ctx(sid)
    feas = type("F", (), {"content": arts["feasibility"].content, "version": 1})()
    assert quality.code_checks("feasibility", arts["feasibility"].content, ctx) == []
    bad = copy.deepcopy(arts["feasibility"].content)
    bad["facts"]["funding_ask_minor"] += 100
    bad["financials"]["use_of_funds"][0]["pct"] = "1.00"
    bad["overview"]["text"] = "TBD"
    codes = {i["code"] for i in quality.code_checks("feasibility", bad, ctx)}
    assert {"facts_mismatch", "funds_not_100", "placeholder_text"} <= codes
    deck = copy.deepcopy(arts["deck"].content)
    deck["slides"] = deck["slides"][:5]
    assert {i["code"] for i in quality.code_checks("deck", deck, ctx, feas)} == {"slide_count"}
    summary = copy.deepcopy(arts["summary"].content)
    summary["render_info"] = {"pages": 2}
    assert {i["code"] for i in quality.code_checks("summary", summary, ctx, feas)} == {"summary_pages"}
    summary["shared"]["score"] = 1
    assert "score_mismatch" in {i["code"] for i in quality.code_checks("summary", summary, ctx, feas)}


def test_pitch_t71_pass(settings) -> None:  # type: ignore[no-untyped-def]
    _, _, sid = ready_startup(settings)
    for a in Artifact.objects.filter(startup_id=sid):
        assert (
            a.quality["status"] == "passed"
            and a.quality["attempts"] == 1
            and Decimal(a.quality["weighted"]) == Decimal("4.00")
        )


@pytest.mark.parametrize(
    ("scores", "ok"),
    [
        (
            {
                "grounding": 4,
                "specificity": 4,
                "consistency": 4,
                "completeness": 4,
                "investor_usefulness": 4,
                "clarity": 4,
            },
            True,
        ),
        (
            {
                "grounding": 3,
                "specificity": 5,
                "consistency": 5,
                "completeness": 5,
                "investor_usefulness": 5,
                "clarity": 5,
            },
            False,
        ),
        (
            {
                "grounding": 5,
                "specificity": 5,
                "consistency": 2,
                "completeness": 5,
                "investor_usefulness": 5,
                "clarity": 5,
            },
            False,
        ),
        (
            {
                "grounding": 4,
                "specificity": 3,
                "consistency": 3,
                "completeness": 3,
                "investor_usefulness": 3,
                "clarity": 3,
            },
            False,
        ),
    ],
)
def test_pitch_t72_pass_rule(scores: dict, ok: bool) -> None:  # type: ignore[type-arg]
    assert quality.passes(scores) is ok


def test_pitch_t72_weighted_is_decimal() -> None:
    assert quality.weighted(
        {"grounding": 4, "specificity": 4, "consistency": 4, "completeness": 4, "investor_usefulness": 4, "clarity": 4}
    ) == Decimal("4.00")
    assert quality.weighted(
        {"grounding": 5, "specificity": 3, "consistency": 3, "completeness": 3, "investor_usefulness": 3, "clarity": 3}
    ) == Decimal("3.60")


def test_pitch_t73_regeneration_after_weak_check(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    good = gateway(script_artifact("feasibility"))
    llm().script("/v1/llm/structured", [good, checker(grounding=3), good, checker()])
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    a = Artifact.objects.get(startup_id=sid, kind="feasibility")
    assert a.status == "ready" and a.quality["status"] == "passed" and a.quality["attempts"] == 2
    retry = [call for call in llm().calls if "quality_feedback" in str(call[1]["json"].get("data_blocks"))]
    assert len(retry) == 1


def test_pitch_t74_flagging(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    good = gateway(script_artifact("feasibility"))
    llm().script("/v1/llm/structured", [good, checker(grounding=3), good, checker(grounding=3)])
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    a = Artifact.objects.get(startup_id=sid, kind="feasibility")
    assert a.status == "ready" and a.quality["status"] == "flagged" and a.quality["attempts"] == 2
    assert OutboxEvent.objects.filter(type="artifact.flagged").count() == 1


def test_pitch_t75_code_failure_skips_checker(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _, _, sid = ready_startup(settings)
    from types import SimpleNamespace

    from crowdraise.startups.artifacts import GenContext, get_spec

    arts = {a.kind: a for a in Artifact.objects.filter(startup_id=sid)}
    summary = copy.deepcopy(arts["summary"].content)
    summary["render_info"] = {"pages": 2}
    feas = SimpleNamespace(content=arts["feasibility"].content, version=1)
    spec = get_spec("summary")
    assert spec is not None

    def boom(*a, **k):  # type: ignore[no-untyped-def]
        raise AssertionError("the AI checker must not run when code checks fail")

    monkeypatch.setattr(quality, "rubric", boom)
    result = quality.evaluate(
        spec, summary, _ctx(sid), GenContext(user=None, artifact=arts["summary"], feasibility=feas), attempts=1
    )
    assert result["status"] == "flagged" and result["code_issues"][0]["code"] == "summary_pages"


def test_pitch_t76_budget_degrade(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    monkeypatch.setattr(ai_budget, "policy", lambda: ai_budget.BudgetPolicy("degrade_1", timezone.now()))
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    a = Artifact.objects.get(startup_id=sid, kind="feasibility")
    assert a.status == "ready" and a.quality["status"] == "unchecked"
    assert all(call[1]["json"].get("task") != "artifact_quality_check" for call in llm().calls)
    r = c.post(f"{API}/artifacts/{a.pk}/recheck")
    assert r.status_code == 503 and code(r) == "ai_paused"
    monkeypatch.undo()
    assert c.post(f"{API}/artifacts/{a.pk}/recheck").json()["quality"]["status"] == "passed"


def test_pitch_t77_checker_outage(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    llm().script(
        "/v1/llm/structured", [gateway(script_artifact("feasibility")), DomainError("ai_unavailable", "down", 503)]
    )
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    a = Artifact.objects.get(startup_id=sid, kind="feasibility")
    assert a.status == "ready" and a.quality["status"] == "unchecked"


def test_pitch_t78_checker_data_is_fenced(settings) -> None:  # type: ignore[no-untyped-def]
    _, _, sid = ready_startup(settings)
    calls = [call[1]["json"] for call in llm().calls if call[1]["json"].get("task") == "artifact_quality_check"]
    assert calls and all(b["source"] in ("project_context", "document") for call in calls for b in call["data_blocks"])


def _keys(node):  # type: ignore[no-untyped-def]
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _keys(v)


def test_pitch_t79_scores_hidden_from_investors(settings) -> None:  # type: ignore[no-untyped-def]
    from crowdraise.startups.models import Startup

    _, c, sid = ready_startup(settings)
    Startup.objects.filter(pk=sid).update(status="published")
    inv = api(investor())
    aid = Artifact.objects.filter(startup_id=sid, kind="summary").first().pk  # type: ignore[union-attr]
    for url in (f"{API}/startups/{sid}/public", f"{API}/startups/{sid}/artifacts", f"{API}/artifacts/{aid}"):
        keys = set(_keys(inv.get(url).json()))
        assert not keys & {"quality", "scores", "weighted", "notes"}, url
    assert "quality" in set(_keys(c.get(f"{API}/startups/{sid}/artifacts").json()))


def test_pitch_t80_publish_with_flagged(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    c.patch(
        f"{API}/startups/{sid}/issuer",
        {"legal_entity_name": "HandyLoop Inc", "entity_state": "TX", "ein": "12-3456789"},
        format="json",
    )
    a = Artifact.objects.filter(startup_id=sid, kind="deck").first()
    Artifact.objects.filter(pk=a.pk).update(quality={"status": "flagged", "attempts": 2})  # type: ignore[union-attr]
    r = c.post(f"{API}/startups/{sid}/publish", {}, format="json")
    assert r.status_code == 409 and "flagged_unreviewed" in details(r)["missing"]
    assert c.post(f"{API}/startups/{sid}/publish", {"reviewed_flagged": True}, format="json").status_code == 200
    assert api(founder()).post(f"{API}/artifacts/{a.pk}/recheck").status_code == 404  # type: ignore[union-attr]
