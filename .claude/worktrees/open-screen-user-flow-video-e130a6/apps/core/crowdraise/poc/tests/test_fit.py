# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F15 generation integration, fit check, and edit check_report tests (POC-T91..T92)."""

from __future__ import annotations

import copy
from unittest import mock

import pytest

from crowdraise.jobs.models import Job
from crowdraise.platform import ai_budget, ai_client
from crowdraise.poc import checks, members, versions
from crowdraise.poc.checks import fit
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, PocSpecVersion, generate_poc_id
from crowdraise.poc.tests.factories import (
    api_for,
    gateway_response,
    good_spec,
    make_context,
    make_startup,
    run_poc_jobs,
)
from crowdraise.startups.models import Startup


@pytest.mark.django_db
def test_poc_t91_generation_retry_two_bad_and_fit_scoring(seeded_templates: int, fake_llm) -> None:
    checks.register_hooks()
    owner, startup = make_startup(name="HandyLoop", industry="marketplace")
    make_context(startup, industry="marketplace")

    good = good_spec("marketplace")
    bad = copy.deepcopy(good)
    bad["sample_data"]["listing"] = bad["sample_data"]["listing"][:2]
    for o in bad["sample_data"]["order"]:
        o["listing_ref"] = bad["sample_data"]["listing"][0]["id"]

    # 1. Hard error -> 1 retry -> succeeds with fit=4
    fake_llm.script(
        "/v1/llm/structured",
        [
            gateway_response(bad),
            gateway_response(good),
            gateway_response({"score": 4, "notes": ["Aligned"], "mismatched_paths": []}),
        ],
    )
    r = api_for(owner).post(f"/api/v1/startups/{startup.pk}/poc", {}, format="json")
    assert r.status_code == 202
    assert run_poc_jobs() == 1
    job = Job.objects.get(pk=r.data["job_id"])
    assert job.status == "succeeded"
    v1 = PocSpecVersion.objects.get(poc__startup=startup, version=1)
    assert v1.check_report["status"] == "pass" and v1.check_report["fit"]["score"] == 4

    # 2. Two bad -> job failed poc_spec_invalid
    owner2 = make_startup(name="HandyLoopTwo", industry="marketplace")[0] if False else None
    from crowdraise.poc.tests.factories import make_founder

    owner2 = make_founder()
    startup2 = Startup.objects.create(
        owner=owner2, name="HandyLoopTwo", slug="handyloop-two", industry="marketplace", stage="mvp"
    )
    members.ensure_owner(startup2)
    make_context(startup2, industry="marketplace")
    fake_llm.script("/v1/llm/structured", [gateway_response(bad), gateway_response(bad)])
    r2 = api_for(owner2).post(f"/api/v1/startups/{startup2.pk}/poc", {}, format="json")
    assert r2.status_code == 202
    run_poc_jobs()
    job2 = Job.objects.get(pk=r2.data["job_id"])
    assert job2.status == "failed" and job2.error["code"] == "poc_spec_invalid"

    # 3. Score 2 -> soft_fail; budget degrade_1 -> fit skipped
    fake_llm.script(
        "/v1/llm/structured", [gateway_response({"score": 2, "notes": ["Weak"], "mismatched_paths": ["/branding"]})]
    )
    res_fit2 = fit.run(good, None, owner)
    rep2 = fit.apply_fit_to_report({"status": "pass", "checks": []}, res_fit2)
    assert rep2["status"] == "soft_fail" and rep2["fit"]["score"] == 2

    with mock.patch.object(ai_budget, "policy") as pol:
        pol.return_value.allows.return_value = False
        res_skip = fit.run(good, None, owner)
    assert res_skip["skipped"] is True


@pytest.mark.django_db
def test_poc_t92_edits_carry_check_report_and_flow_breaking_not_blocked(seeded_templates: int) -> None:
    checks.register_hooks()
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    v1 = versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    assert v1.check_report["status"] == "pass"

    # Visual edit creating soft failure (bad contrast)
    r_vis = api_for(owner).post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {
            "base_version": 1,
            "patch": [
                {"op": "replace", "path": "/branding/colors/text", "value": "#777777"},
                {"op": "replace", "path": "/branding/colors/background", "value": "#888888"},
            ],
        },
        format="json",
    )
    assert r_vis.status_code == 201 and r_vis.data["check_status"] == "soft_fail"

    # Chat preview removing records below min -> hard_fail in check_report (preview allowed, not blocked)
    with mock.patch.dict(
        ai_client.FAKE_STRUCTURED_DEFAULTS,
        {
            "poc_chat_patch": lambda req: {
                "patch": [{"op": "remove", "path": "/sample_data/listing/7"}],
                "summary": "Trimmed",
            }
        },
    ):
        r_chat = api_for(owner).post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "trim", "base_version": 2}, format="json"
        )
    assert r_chat.status_code == 201 and r_chat.data["check_report"]["status"] == "hard_fail"

    # Undo gets report
    r_undo = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json")
    assert r_undo.status_code == 201 and r_undo.data["check_status"] == "pass"


@pytest.mark.parametrize(
    ("prompt_id", "prompt_version", "schema_id"),
    [
        ("poc_spec_generate", "GENERATION_PROMPT_VERSION", "GENERATION_SCHEMA_ID"),
        ("poc_fit_check", "FIT_PROMPT_VERSION", "FIT_SCHEMA_ID"),
        ("poc_chat_patch", "CHAT_PATCH_PROMPT_VERSION", "CHAT_PATCH_SCHEMA_ID"),
        ("poc_upgrade_codegen", "UPGRADE_CODEGEN_PROMPT_VERSION", "UPGRADE_CODEGEN_SCHEMA_ID"),
    ],
)
def test_poc_ai_calls_name_a_prompt_and_schema_the_gateway_can_load(prompt_id, prompt_version, schema_id) -> None:  # type: ignore[no-untyped-def]
    """The fake LLM accepts any id, so only this catches a call the real gateway rejects (400 unknown_schema)."""
    from pathlib import Path

    from django.conf import settings

    from crowdraise.poc import chat_edits, generation, upgrades
    from crowdraise.poc.checks import fit

    consts = {k: v for m in (generation, fit, chat_edits, upgrades) for k, v in vars(m).items() if k.isupper()}
    schemas = Path(settings.SCHEMAS_DIR)
    prompts = schemas.parent.parent / "apps" / "ai" / "prompts"
    assert (schemas / f"{consts[schema_id]}.json").is_file()
    assert (prompts / prompt_id / f"{consts[prompt_version]}.md").is_file()
