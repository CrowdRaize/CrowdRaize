# mypy: ignore-errors
# ruff: noqa: E501, S101
"""Artifact framework, the four documents and cross-document rules (PITCH-F04 to F07)."""

import io

import pytest
from pypdf import PdfReader

from crowdraise.events.models import OutboxEvent
from crowdraise.files import s3
from crowdraise.platform import ai_budget
from crowdraise.platform.errors import DomainError
from crowdraise.startups.artifacts import templates
from crowdraise.startups.artifacts.feasibility import verdict_for
from crowdraise.startups.models import Artifact, ProjectContext
from crowdraise.startups.tests.helpers import (
    API,
    api,
    code,
    complete_pitch,
    founder,
    gateway,
    llm,
    ready_startup,
    run_jobs,
    script_artifact,
)

pytestmark = pytest.mark.django_db(transaction=True)


def _pdf(a: Artifact) -> PdfReader:
    return PdfReader(io.BytesIO(b"".join(s3.iter_chunks(a.file.s3_key))))


def _arts(sid: str) -> dict[str, Artifact]:
    return {a.kind: a for a in Artifact.objects.filter(startup_id=sid).order_by("version")}


def test_pitch_t42_request_and_job(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    r = c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    assert r.status_code == 202
    run_jobs()
    a = _arts(sid)["feasibility"]
    assert a.status == "ready" and a.file and a.template_version == "doc_template.feasibility.v1"
    assert OutboxEvent.objects.filter(type="artifact.ready").count() == 1


def test_pitch_t43_versioning(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    for _ in range(2):
        c.post(f"{API}/startups/{sid}/artifacts/feasibility")
        run_jobs()
    rows = list(Artifact.objects.filter(startup_id=sid, kind="feasibility").order_by("version"))
    assert [a.version for a in rows] == [1, 2]
    listing = c.get(f"{API}/startups/{sid}/artifacts").json()["kinds"]["feasibility"]
    assert listing["latest"]["version"] == 2 and len(listing["history"]) == 2
    assert all(a.file is not None for a in rows)  # v1 stays after v2


def test_pitch_t44_preconditions(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    from crowdraise.startups.tests.helpers import new_startup

    fresh = new_startup(c, "Fresh")
    r = c.post(f"{API}/startups/{fresh}/artifacts/feasibility")
    assert r.status_code == 409 and code(r) == "pitch_incomplete"
    sid = complete_pitch(c, settings)
    r = c.post(f"{API}/startups/{sid}/artifacts/deck")
    assert r.status_code == 409 and code(r) == "feasibility_required"
    assert c.post(f"{API}/startups/{sid}/artifacts/feasibility").status_code == 202
    r = c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    assert r.status_code == 409 and code(r) == "generation_in_progress"
    r = c.post(f"{API}/startups/{sid}/artifacts/nonsense")
    assert r.status_code == 404 and code(r) == "unknown_artifact_kind"


def test_pitch_t45_generate_all(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    assert set(_arts(sid)) == {"feasibility", "deck", "proposal", "summary"}
    assert all(a.status == "ready" for a in _arts(sid).values())
    assert c.get(f"{API}/startups/{sid}").json()["status"] == "ready"
    assert c.get(f"{API}/startups/{sid}/artifacts").json()["all_ready"] is True


def test_pitch_t46_failure_and_retry(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    llm().script("/v1/llm/structured", [DomainError("ai_unavailable", "down", 503)])
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    assert _arts(sid)["feasibility"].status == "failed" and OutboxEvent.objects.filter(type="artifact.failed").exists()
    llm().script("/v1/llm/structured", gateway(script_artifact("feasibility")))
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    assert Artifact.objects.filter(startup_id=sid, kind="feasibility", status="ready").count() == 1


def test_pitch_t46c_ai_outage_is_retried_not_failed(settings) -> None:  # type: ignore[no-untyped-def]
    from crowdraise.jobs import services as job_services
    from crowdraise.jobs.models import Job

    c = api(founder())
    sid = complete_pitch(c, settings)
    llm().script("/v1/llm/structured", [DomainError("ai_unavailable", "down", 503)])
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    job = Job.objects.get(kind="pitch.artifact", status="queued")
    with pytest.raises(job_services.RetryScheduled):
        job_services.run(str(job.pk), 0, 2)  # a rate limit or outage: back in the queue, row not failed
    assert _arts(sid)["feasibility"].status == "queued"
    llm().script("/v1/llm/structured", gateway(script_artifact("feasibility")))
    job_services.run(str(job.pk), 1, 2)
    assert _arts(sid)["feasibility"].status == "ready"


def test_pitch_t46b_feasibility_failure_releases_waiting_documents(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    llm().script("/v1/llm/structured", [DomainError("ai_unavailable", "down", 503)])
    assert c.post(f"{API}/startups/{sid}/generate").status_code == 202
    run_jobs()
    arts = _arts(sid)
    assert {k: a.status for k, a in arts.items()} == {
        k: "failed" for k in ("feasibility", "deck", "proposal", "summary")
    }
    # Nothing is left queued, so the founder can retry instead of hitting generation_in_progress.
    assert c.post(f"{API}/startups/{sid}/generate").status_code == 202


def test_pitch_t45b_pitch_completion_hands_off_to_all_documents(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings, auto_generate=True)
    assert set(_arts(sid)) == {"feasibility", "deck", "proposal", "summary"}
    run_jobs()
    assert all(a.status == "ready" for a in _arts(sid).values())
    assert c.get(f"{API}/startups/{sid}").json()["status"] == "ready"


def test_pitch_t47_budget(settings, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    from django.utils import timezone

    from crowdraise.platform.ai_budget import BudgetPolicy

    monkeypatch.setattr(ai_budget, "policy", lambda: BudgetPolicy("essential_only", timezone.now()))
    r = c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    assert r.status_code == 503 and code(r) == "ai_paused"


def test_pitch_t48_visibility_of_artifacts(settings) -> None:  # type: ignore[no-untyped-def]
    from django.db.models import Q

    from crowdraise.startups.models import Startup
    from crowdraise.startups.tests.helpers import investor

    _, c, sid = ready_startup(settings)
    inv = api(investor())
    assert inv.get(f"{API}/startups/{sid}/artifacts").status_code == 404
    Startup.objects.filter(pk=sid).update(status="published")
    body = inv.get(f"{API}/startups/{sid}/artifacts").json()
    flat = str(body)
    assert all(k not in flat for k in ("quality", "job_id", "'error'"))
    assert Artifact.objects.filter(Q(startup_id=sid)).count() == 4


@pytest.mark.parametrize(
    ("kind", "mutate", "rule"),
    [
        ("summary", lambda o: o["problem"].__setitem__("text", "word " * 70), "words"),
        ("deck", lambda o: o["slides"][1].__setitem__("bullets", ["b"] * 7), "items"),
    ],
)
def test_pitch_t49_slot_validation(kind, mutate, rule) -> None:  # type: ignore[no-untyped-def]
    out = script_artifact(kind)
    mutate(out)
    assert templates.validate_slots(kind, out)


def test_pitch_t52_verdict_thresholds() -> None:
    labels = {s: verdict_for(s) for s in (100, 70, 69, 45, 44, 0)}
    assert labels[100] == labels[70] != labels[69] == labels[45] != labels[44] == labels[0]


def test_pitch_t51_t53_t60_feasibility_and_consistency(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    arts = _arts(sid)
    reader = _pdf(arts["feasibility"])
    assert 8 <= len(reader.pages) <= 12
    assert all("AI-generated" in p.extract_text() for p in reader.pages)
    ctx = ProjectContext.objects.get(startup_id=sid).content
    facts = [a.content["facts"] for a in arts.values()]
    assert all(f == facts[0] for f in facts)
    assert (
        facts[0]["funding_ask_minor"] == ctx["funding"]["ask_minor"]
        and facts[0]["startup_name"] == ctx["identity"]["name"]
    )
    text = "\n".join(p.extract_text() for p in reader.pages)
    assert "$750,000" in text and "10.00%" in text


def test_pitch_t52_score_is_computed_by_code(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    out = script_artifact("feasibility")
    for dim in out["scorecard"].values():
        dim["score"] = 9 if dim["score"] > 5 else dim["score"]
    llm().script("/v1/llm/structured", [gateway(out)])
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    feasibility = _arts(sid)["feasibility"]
    scores = [int(v["score"]) for v in feasibility.content["scorecard"].values()]
    assert feasibility.content["computed"]["score"] == round(sum(scores) / len(scores))
    assert feasibility.content["computed"]["verdict"] == verdict_for(feasibility.content["computed"]["score"])


def test_pitch_t55_placeholder_guard(settings) -> None:  # type: ignore[no-untyped-def]
    c = api(founder())
    sid = complete_pitch(c, settings)
    out = script_artifact("feasibility")
    out["overview"]["text"] = "TBD for [Company] soon"
    llm().script("/v1/llm/structured", [gateway(out)] * 3)
    c.post(f"{API}/startups/{sid}/artifacts/feasibility")
    run_jobs()
    a = _arts(sid)["feasibility"]
    assert a.status == "failed" and a.error in ("placeholder_text", "slot_validation_failed")


def test_pitch_t56_t58_t59_deck_proposal_summary(settings) -> None:  # type: ignore[no-untyped-def]
    from pptx import Presentation

    _, c, sid = ready_startup(settings)
    arts = _arts(sid)
    prs = Presentation(io.BytesIO(b"".join(s3.iter_chunks(arts["deck"].file.s3_key))))
    assert 10 <= len(prs.slides) <= 13
    proposal = _pdf(arts["proposal"])
    assert 6 <= len(proposal.pages) <= 10
    plan = arts["proposal"].content["plan"]
    assert 4 <= len(plan) <= 8 and abs(sum(float(m["share_of_funds_pct"]) for m in plan) - 100) < 1e-9
    assert len(_pdf(arts["summary"]).pages) == 1 and arts["summary"].content["render_info"]["pages"] == 1


def test_pitch_t56b_deck_renders_blank_projection_as_data_gap(settings) -> None:  # type: ignore[no-untyped-def]
    from pptx import Presentation

    from crowdraise.startups.artifacts.deck import render_deck_pptx

    _, c, sid = ready_startup(settings)
    deck = _arts(sid)["deck"]
    content = deck.content
    fin = next(s for s in content["slides"] if s["kind"] == "financials")
    for row in fin["visual"]["projection"]:
        row.update(revenue_minor=None, costs_minor=None, net_minor=None)
    data = render_deck_pptx(content, None, {})
    prs = Presentation(io.BytesIO(data))
    texts = [sh.text_frame.text if sh.has_text_frame else "" for s in prs.slides for sh in s.shapes]
    cells = [
        cell.text for s in prs.slides for sh in s.shapes if sh.has_table for r in sh.table.rows for cell in r.cells
    ]
    assert "Not provided" in cells and texts


def test_pitch_t56c_document_calls_carry_a_token_budget_that_fits_long_outputs(settings) -> None:  # type: ignore[no-untyped-def]
    from crowdraise.startups.artifacts.generation import ARTIFACT_TOKEN_BUDGET

    llm().calls.clear()
    ready_startup(settings)
    doc_calls = [c for _, c in llm().calls if str(c["task"]).startswith("artifact_")]
    assert {c["task"] for c in doc_calls} >= {"artifact_feasibility", "artifact_proposal", "artifact_quality_check"}
    assert all(c["json"]["token_budget"] == ARTIFACT_TOKEN_BUDGET for c in doc_calls)
    feas = next(c for c in doc_calls if c["task"] == "artifact_feasibility")
    rules = next(b["content"] for b in feas["json"]["data_blocks"] if b["source"] == "template_rules")
    assert '"min_words":150' in rules and '"exact_items":3' in rules


def test_pitch_t56d_null_unit_economics_render_as_data_gaps(settings) -> None:  # type: ignore[no-untyped-def]
    from pptx import Presentation

    from crowdraise.startups.artifacts.deck import render_deck_pptx
    from crowdraise.startups.artifacts.feasibility import render_feasibility_pdf

    _, c, sid = ready_startup(settings)
    arts = _arts(sid)
    feas = arts["feasibility"]
    content = feas.content
    for item in content["business_model"]["unit_economics"].values():
        if isinstance(item, dict):
            item.pop("gap", None)
            item["value"] = None
    meta = {"version": 1, "context_version": 1, "generated_at": "2026-12-16T00:00:00Z", "startup_name": "HandyLoop"}
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(render_feasibility_pdf(content, None, meta))).pages)
    assert "Data gap" in text and "None" not in text
    deck = arts["deck"].content
    bm = next(s for s in deck["slides"] if s["kind"] == "business_model")
    for item in bm["visual"]["unit_economics"].values():
        if isinstance(item, dict):
            item.pop("gap", None)
            item["value"] = None
    prs = Presentation(io.BytesIO(render_deck_pptx(deck, None, {})))
    cells = [
        cell.text for s in prs.slides for sh in s.shapes if sh.has_table for r in sh.table.rows for cell in r.cells
    ]
    assert "Data gap" in cells and "None" not in cells


def test_pitch_t56e_long_table_cells_wrap_instead_of_failing_the_deck(settings) -> None:  # type: ignore[no-untyped-def]
    from pptx import Presentation

    from crowdraise.startups.artifacts import ArtifactRenderError
    from crowdraise.startups.artifacts.deck import render_deck_pptx

    _, c, sid = ready_startup(settings)
    deck = _arts(sid)["deck"].content
    comp = next(s for s in deck["slides"] if s["kind"] == "competition")
    note = "Pharmacy management systems bundle a basic inventory module but do not track wholesaler return windows."
    for row in comp["visual"]["rows"]:
        row["note"] = note
    prs = Presentation(io.BytesIO(render_deck_pptx(deck, None, {})))
    assert note in [
        cell.text for s in prs.slides for sh in s.shapes if sh.has_table for r in sh.table.rows for cell in r.cells
    ]
    comp["visual"]["rows"] = [{"name": f"Competitor {i}", "note": note * 3} for i in range(8)]
    with pytest.raises(ArtifactRenderError):
        render_deck_pptx(deck, None, {})


def test_pitch_t56f_founder_numbers_left_null_by_the_model_are_copied_from_context() -> None:  # type: ignore[no-untyped-def]
    from crowdraise.startups.artifacts.feasibility import _copy_founder_numbers

    out = {
        "market": {"tam_sam_som": [{"value_minor": None, "basis": "x"} for _ in range(3)]},
        "business_model": {"unit_economics": {"price": {"value": None, "basis": "The founder gave a price."}}},
    }
    context = {
        "market": {
            "tam": {"value_minor": None, "basis": None, "source": "data_gap"},
            "sam": {"value_minor": 3400000000, "basis": "19,000 pharmacies at $149 a month", "source": "founder"},
            "som": {"value_minor": None, "basis": None, "source": "data_gap"},
        },
        "revenue_model": {"streams": [{"name": "SaaS subscription", "unit": "store per month", "price_minor": 14900}]},
    }
    _copy_founder_numbers(out, context)
    tam, sam, som = out["market"]["tam_sam_som"]
    assert tam["value_minor"] is None and som["value_minor"] is None
    assert sam["value_minor"] == 3400000000 and sam["basis"].startswith("Founder estimate")
    assert out["business_model"]["unit_economics"]["price"]["value"] == 14900


def test_pitch_t54_gaps_are_not_invented(settings) -> None:  # type: ignore[no-untyped-def]
    _, c, sid = ready_startup(settings)
    gaps = _arts(sid)["feasibility"].content["assumptions_and_gaps"]
    assert all(g["kind"] in ("assumption", "data_gap") for g in gaps)
