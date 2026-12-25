# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F04 spec generation with content-hash cache and immutability tests (POC-T20 through POC-T28 F04)."""

from __future__ import annotations

import copy
import time
import uuid
from typing import Any

import pytest

from crowdraise.events import services as events
from crowdraise.jobs.models import Job
from crowdraise.platform import ai_budget
from crowdraise.poc import examples, reporting
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, PocSpecVersion
from crowdraise.poc.tests.factories import (
    API,
    api_for,
    drain,
    error_code,
    gateway_response,
    good_spec,
    make_context,
    make_startup,
    make_user,
    run_poc_jobs,
)


@pytest.mark.django_db
def test_poc_t20_pitch_completed_twice_creates_one_site_and_one_job(seeded_templates: int) -> None:
    owner, startup = make_startup(name="HandyLoop", industry="marketplace")
    ctx = make_context(startup, industry="marketplace", revenue_model="commission on listings")
    owner_api = api_for(owner)

    # Emit pitch.completed twice
    events.emit(
        "pitch.completed",
        {"startup_id": str(startup.pk), "session_id": str(uuid.uuid4()), "context_version": ctx.version},
    )
    drain()
    assert run_poc_jobs() == 1

    events.emit(
        "pitch.completed",
        {"startup_id": str(startup.pk), "session_id": str(uuid.uuid4()), "context_version": ctx.version},
    )
    drain()
    assert run_poc_jobs() == 0

    assert PocSite.objects.filter(startup=startup).count() == 1
    assert Job.objects.filter(kind="poc.generate").count() == 1
    job = Job.objects.get(kind="poc.generate")
    assert job.status == "succeeded"
    assert job.result is not None
    assert job.result["version"] == 1
    assert job.result["cache_hit"] is False
    assert len(job.result["poc_id"]) == 10

    v1 = PocSpecVersion.objects.get(poc__startup=startup, version=1)
    assert v1.edit_source == EditSource.AI_GENERATE
    assert v1.ai_generated is True
    assert v1.ai_model != ""
    assert v1.ai_prompt_version == "poc_spec_generate@v1"
    assert len(v1.cache_key) == 64

    resp = owner_api.get(f"{API}/startups/{startup.pk}/poc")
    assert resp.status_code == 200
    poc_data = resp.json()["poc"]
    assert poc_data["status"] == PocSiteStatus.DRAFT
    assert len(poc_data["poc_id"]) == 10
    assert poc_data["latest_version"] == 1
    assert "public_url" not in poc_data or poc_data["public_url"] is None


@pytest.mark.django_db
def test_poc_t21_code_facts_override_llm_output(seeded_templates: int, fake_llm: Any) -> None:
    owner, startup = make_startup(name="TrueNameCo", industry="fintech")
    make_context(startup, industry="fintech", revenue_model="wallet fees", currency="EUR")
    owner_api = api_for(owner)

    wrong = good_spec("fintech_wallet")
    wrong["branding"]["product_name"] = "HallucinatedName"
    wrong["currency"] = "USD"
    wrong["template"] = "generic"
    fake_llm.script("/v1/llm/structured", [gateway_response(wrong)])

    r = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r.status_code == 202
    assert run_poc_jobs() == 1

    v1 = PocSpecVersion.objects.get(poc__startup=startup, version=1)
    assert v1.spec["branding"]["product_name"] == "TrueNameCo"
    assert v1.spec["currency"] == "EUR"
    assert v1.spec["template"] == "fintech_wallet"


@pytest.mark.django_db
def test_poc_t22_unchanged_pitch_regenerate_is_fast_cache_hit(seeded_templates: int, fake_llm: Any) -> None:
    owner, startup = make_startup(name="CacheHitCo", industry="marketplace")
    make_context(startup, industry="marketplace")
    owner_api = api_for(owner)

    assert owner_api.post(f"{API}/startups/{startup.pk}/poc").status_code == 202
    assert run_poc_jobs() == 1
    calls_after_v1 = len(fake_llm.calls)
    assert calls_after_v1 == 1

    t0 = time.perf_counter()
    r2 = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r2.status_code == 202
    job2_id = r2.json()["job_id"]
    assert run_poc_jobs() == 1
    elapsed = time.perf_counter() - t0

    assert elapsed <= 2.0
    assert len(fake_llm.calls) == calls_after_v1  # no new AI call
    job2 = Job.objects.get(pk=job2_id)
    assert job2.status == "succeeded"
    assert job2.result is not None
    assert job2.result["version"] == 2
    assert job2.result["cache_hit"] is True

    v2 = PocSpecVersion.objects.get(poc__startup=startup, version=2)
    assert v2.edit_source == EditSource.CACHE_HIT


@pytest.mark.django_db
def test_poc_t23_changed_pitch_context_triggers_cache_miss(seeded_templates: int, fake_llm: Any) -> None:
    owner, startup = make_startup(name="EvolvingCo", industry="marketplace")
    make_context(startup, version=1, industry="marketplace", extra_solution="Version 1 solution")
    owner_api = api_for(owner)

    assert owner_api.post(f"{API}/startups/{startup.pk}/poc").status_code == 202
    assert run_poc_jobs() == 1
    assert len(fake_llm.calls) == 1

    # New context version with different source_hash
    make_context(startup, version=2, industry="marketplace", extra_solution="Version 2 pivoted solution")
    r2 = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r2.status_code == 202
    job2_id = r2.json()["job_id"]
    assert run_poc_jobs() == 1

    assert len(fake_llm.calls) == 2
    job2 = Job.objects.get(pk=job2_id)
    assert job2.result is not None
    assert job2.result["version"] == 2
    assert job2.result["cache_hit"] is False
    v2 = PocSpecVersion.objects.get(poc__startup=startup, version=2)
    assert v2.edit_source == EditSource.AI_GENERATE


@pytest.mark.django_db
def test_poc_t24_invalid_first_retries_once_and_two_invalid_fails_and_reports(
    seeded_templates: int, fake_llm: Any
) -> None:
    owner, startup = make_startup(name="RetryCo", industry="marketplace")
    make_context(startup, industry="marketplace")
    owner_api = api_for(owner)

    bad = good_spec("marketplace")
    bad["pages"][0]["blocks"] = [{"type": "text", "text": "<script>alert(1)</script>"}]
    good = good_spec("marketplace")

    # 1. Invalid then valid -> succeeds in 2 calls
    fake_llm.script("/v1/llm/structured", [gateway_response(bad), gateway_response(good)])
    r1 = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r1.status_code == 202
    assert run_poc_jobs() == 1
    assert len(fake_llm.calls) == 2
    assert Job.objects.get(pk=r1.json()["job_id"]).status == "succeeded"

    # 2. Two invalid responses -> job fails poc_spec_invalid, status back to draft, reporter called once
    reports: list[tuple[Any, ...]] = []
    reporting.register_system_reporter(lambda *args: reports.append(args))
    make_context(startup, version=2, industry="marketplace", extra_solution="Trigger cache miss for failure test")
    fake_llm.script("/v1/llm/structured", [gateway_response(bad), gateway_response(copy.deepcopy(bad))])

    r2 = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r2.status_code == 202
    assert run_poc_jobs() == 1

    job2 = Job.objects.get(pk=r2.json()["job_id"])
    assert job2.status == "failed"
    assert job2.error is not None
    assert job2.error["code"] == "poc_spec_invalid"

    site = PocSite.objects.get(startup=startup)
    assert site.status == PocSiteStatus.DRAFT
    assert site.last_generation_error is not None
    assert len(reports) == 1


@pytest.mark.django_db
def test_poc_t25_budget_degrade_1_allows_cache_hit_and_pauses_cache_miss(seeded_templates: int) -> None:
    ai_budget.register()
    owner, startup = make_startup(name="BudgetCo", industry="marketplace")
    make_context(startup, version=1, industry="marketplace")
    owner_api = api_for(owner)

    # Generate v1 normally so cache is populated
    assert owner_api.post(f"{API}/startups/{startup.pk}/poc").status_code == 202
    assert run_poc_jobs() == 1

    # Force degrade_1 via the current AiBudgetPeriod row
    period = ai_budget.current_period()
    period.level = "degrade_1"
    period.save(update_fields=["level"])

    # Cache hit still succeeds under degrade_1
    r_hit = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_hit.status_code == 202
    assert run_poc_jobs() == 1
    j_hit = Job.objects.get(pk=r_hit.json()["job_id"])
    assert j_hit.status == "succeeded"
    assert j_hit.result is not None
    assert j_hit.result["cache_hit"] is True

    # New context -> cache miss fails with ai_paused
    make_context(startup, version=2, industry="marketplace", extra_solution="New context under degrade_1")
    r_miss = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_miss.status_code == 202
    assert run_poc_jobs() == 1
    j_miss = Job.objects.get(pk=r_miss.json()["job_id"])
    assert j_miss.status == "failed"
    assert j_miss.error is not None
    assert j_miss.error["code"] == "ai_paused"


@pytest.mark.django_db
def test_poc_t26_generation_guards_no_context_generating_taken_down_and_outsider(seeded_templates: int) -> None:
    owner, startup = make_startup(name="GuardCo", industry="marketplace")
    outsider = make_user()
    owner_api = api_for(owner)
    outsider_api = api_for(outsider)

    # Outsider gets 404 identical to unknown startup
    missing_id = uuid.uuid4()
    r_out_get = outsider_api.get(f"{API}/startups/{startup.pk}/poc")
    r_miss_get = outsider_api.get(f"{API}/startups/{missing_id}/poc")
    assert r_out_get.status_code == 404
    assert error_code(r_out_get) == "not_found"
    assert {k: v for k, v in r_out_get.json()["error"].items() if k != "request_id"} == {
        k: v for k, v in r_miss_get.json()["error"].items() if k != "request_id"
    }

    r_out_post = outsider_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_out_post.status_code == 404
    assert error_code(r_out_post) == "not_found"

    # No context -> 409 context_missing
    r_no_ctx = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_no_ctx.status_code == 409
    assert error_code(r_no_ctx) == "context_missing"

    # With context, start generation (leaves site in status=generating until job runs)
    make_context(startup, industry="marketplace")
    r_first = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_first.status_code == 202

    # Second POST while generating -> 409 generation_in_progress
    r_dup = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_dup.status_code == 409
    assert error_code(r_dup) == "generation_in_progress"

    # Drain job, then mark taken_down -> 409 poc_taken_down
    assert run_poc_jobs() == 1
    site = PocSite.objects.get(startup=startup)
    site.status = PocSiteStatus.TAKEN_DOWN
    site.save(update_fields=["status"])

    r_td = owner_api.post(f"{API}/startups/{startup.pk}/poc")
    assert r_td.status_code == 409
    assert error_code(r_td) == "poc_taken_down"


@pytest.mark.django_db
def test_poc_t27_prompt_hygiene_data_fencing_and_gold_examples(
    seeded_templates: int, fake_llm: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, startup = make_startup(name="HygieneCo", industry="marketplace")
    make_context(startup, industry="marketplace", extra_solution="UNIQUE_CONTEXT_SENTINEL_123")
    owner_api = api_for(owner)

    # While no examples are gold, data_blocks has project_context and examples is empty
    assert owner_api.post(f"{API}/startups/{startup.pk}/poc").status_code == 202
    assert run_poc_jobs() == 1
    assert len(fake_llm.calls) == 1
    payload = fake_llm.calls[0][1]["json"]
    data_blocks = payload.get("data_blocks") or []
    assert any(
        b.get("source") == "project_context" and "UNIQUE_CONTEXT_SENTINEL_123" in b.get("content", "")
        for b in data_blocks
    )
    assert "UNIQUE_CONTEXT_SENTINEL_123" not in str(payload.get("input", {}))
    assert payload["input"]["examples"] == []

    # When one gold example exists, it is passed into input["examples"]
    cand = examples.load("marketplace", status="candidate")[0]

    def _fake_load(key: str, status: str = "gold", **kw: Any) -> list[Any]:
        return [cand] if status == "gold" else []

    monkeypatch.setattr(examples, "load", _fake_load)
    make_context(startup, version=2, industry="marketplace", extra_solution="Second context with gold example")
    assert owner_api.post(f"{API}/startups/{startup.pk}/poc").status_code == 202
    assert run_poc_jobs() == 1
    payload2 = fake_llm.calls[1][1]["json"]
    assert len(payload2["input"]["examples"]) == 1


@pytest.mark.django_db
def test_poc_t28_poc_spec_version_immutability_guards(seeded_templates: int) -> None:
    owner, startup = make_startup(name="ImmutableCo", industry="marketplace")
    make_context(startup, industry="marketplace")
    owner_api = api_for(owner)

    assert owner_api.post(f"{API}/startups/{startup.pk}/poc").status_code == 202
    assert run_poc_jobs() == 1

    v1 = PocSpecVersion.objects.get(poc__startup=startup, version=1)
    v1.spec = {**v1.spec, "currency": "GBP"}
    with pytest.raises(ValueError):
        v1.save()
    with pytest.raises(ValueError):
        PocSpecVersion.objects.filter(pk=v1.pk).update(ai_model="other")
    with pytest.raises(ValueError):
        v1.delete()
    with pytest.raises(ValueError):
        PocSpecVersion.objects.filter(pk=v1.pk).delete()
