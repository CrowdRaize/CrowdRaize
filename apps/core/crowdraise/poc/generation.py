"""PoC spec generation with content-hash cache and single validation retry (POC-F04)."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.notifications.services import notify
from crowdraise.platform import ai
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable
from crowdraise.poc import examples, members, quotas, reporting, templates
from crowdraise.poc import spec as poc_spec
from crowdraise.poc.models import (
    EditSource,
    PocSite,
    PocSiteStatus,
    PocSpecVersion,
    PocTemplate,
    generate_poc_id,
)
from crowdraise.startups import services as startups
from crowdraise.startups.models import Startup

GENERATION_PROMPT_ID = "poc_spec_generate"
GENERATION_PROMPT_VERSION = "v1"
GENERATION_SCHEMA_ID = "poc/poc_spec.v1"
GENERATION_TOKEN_BUDGET = 30000
MAX_EXAMPLES_CHARS = 24000
MAX_CONTEXT_CHARS = 12000


@dataclass(frozen=True)
class CheckOutcome:
    hard_errors: list[poc_spec.SpecError]
    report: dict[str, Any] | None = None


@dataclass(frozen=True)
class GenerationResult:
    version: PocSpecVersion
    cache_hit: bool


GenerationCheckerFn = Callable[[dict[str, Any], PocTemplate, Any], CheckOutcome]
FitCheckerFn = Callable[[dict[str, Any], Any, User, dict[str, Any] | None], dict[str, Any] | None]

_checkers: list[GenerationCheckerFn] = []
_fit_checkers: list[FitCheckerFn] = []


def register_checker(fn: GenerationCheckerFn) -> None:
    """Register a post-validation checker for generated specs (POC-F15)."""
    if fn not in _checkers:
        _checkers.append(fn)


def clear_checkers() -> None:
    _checkers.clear()


def register_fit_checker(fn: FitCheckerFn) -> None:
    """Register a post-code-check fit evaluator for generated specs (POC-F15)."""
    if fn not in _fit_checkers:
        _fit_checkers.append(fn)


def clear_fit_checkers() -> None:
    _fit_checkers.clear()


def compute_cache_key(
    source_hash: str,
    template: PocTemplate,
    prompt_version: str = GENERATION_PROMPT_VERSION,
) -> str:
    raw = f"{source_hash}|{template.key}:{template.version}|{prompt_version}|poc_spec.v1"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _select_gold_examples(template: PocTemplate) -> list[dict[str, Any]]:
    gold = examples.load(template.key, status="gold")
    if not gold:
        return []
    if len(gold) >= 2:
        two_bundle = json.dumps({"default": template.default_spec, "examples": gold[:2]}, separators=(",", ":"))
        if len(two_bundle) <= MAX_EXAMPLES_CHARS:
            return gold[:2]
    return gold[:1]


def _apply_code_facts(
    candidate: dict[str, Any],
    *,
    template_key: str,
    context_content: dict[str, Any],
    startup: Startup,
) -> dict[str, Any]:
    """Overwrite factual fields from code rather than trusting model output."""
    result = copy.deepcopy(candidate)
    result["schema_version"] = "poc_spec.v1"
    result["template"] = template_key

    funding = context_content.get("funding")
    currency = funding.get("currency") if isinstance(funding, dict) else None
    result["currency"] = str(currency).upper() if isinstance(currency, str) and len(currency) == 3 else "USD"

    identity = context_content.get("identity")
    raw_name = (identity.get("name") if isinstance(identity, dict) else None) or startup.name
    product_name = str(raw_name).strip()[:60]

    raw_tagline = (identity.get("tagline") if isinstance(identity, dict) else None) or startup.tagline
    tagline = str(raw_tagline).strip()[:140] if raw_tagline else ""

    branding = result.get("branding")
    if not isinstance(branding, dict):
        branding = {}
        result["branding"] = branding
    branding["product_name"] = product_name
    if tagline:
        branding["tagline"] = tagline
    return result


def _restored_status(poc: PocSite) -> str:
    """Determine non-generating status after generation succeeds or fails."""
    keep = {
        PocSiteStatus.LIVE,
        PocSiteStatus.UNPUBLISHED,
        PocSiteStatus.TAKEN_DOWN,
        PocSiteStatus.EXPIRED,
        PocSiteStatus.DRAFT,
    }
    if poc.status in keep and poc.status != PocSiteStatus.GENERATING:
        return poc.status
    if poc.previous_status in keep:
        return poc.previous_status
    return PocSiteStatus.DRAFT


def _insert_version(
    poc: PocSite,
    spec_data: dict[str, Any],
    source: str,
    parent: PocSpecVersion | int | None,
    actor: User | None,
    patch: list[dict[str, Any]] | None = None,
    *,
    ai_meta: dict[str, Any] | None = None,
    cache_key: str = "",
    check_report: dict[str, Any] | None = None,
) -> PocSpecVersion:
    """Delegate version creation to `crowdraise.poc.versions.create` (POC-F05)."""
    from crowdraise.poc import versions

    return versions.create(
        poc,
        spec_data,
        source,
        parent,
        actor,
        patch=patch,
        ai_meta=ai_meta,
        cache_key=cache_key,
        check_report=check_report,
    )


def _run_registered_checkers(
    spec_data: dict[str, Any],
    template: PocTemplate,
    ctx_row: Any,
) -> CheckOutcome:
    hard_errors: list[poc_spec.SpecError] = []
    report: dict[str, Any] | None = None
    for checker_fn in _checkers:
        outcome = checker_fn(spec_data, template, ctx_row)
        hard_errors.extend(outcome.hard_errors)
        if outcome.report is not None:
            report = outcome.report
    return CheckOutcome(hard_errors=hard_errors, report=report)


def generate(
    poc: PocSite,
    user: User,
    *,
    force_regenerate: bool = False,
    job: Job | None = None,
) -> GenerationResult:
    """Generate or cache-hit a PoC spec version for `poc`."""
    startup = Startup.objects.select_related("owner").get(pk=poc.startup_id)
    ctx_row = startups.get_context(startup.pk)
    if ctx_row is None:
        raise DomainError("context_missing", "Finish your pitch first.", 409)

    if job is not None:
        job_services.progress(job, 10)

    template_key = templates.pick(ctx_row.content)
    template = templates.get(template_key)
    cache_key = compute_cache_key(ctx_row.source_hash, template, GENERATION_PROMPT_VERSION)

    latest = PocSpecVersion.objects.filter(poc=poc).order_by("-version").first()

    # 1. Cache lookup scoped strictly to this PoC (POC-D5)
    if not force_regenerate:
        cached = PocSpecVersion.objects.filter(poc=poc, cache_key=cache_key).order_by("-version").first()
        if cached is not None:
            now = timezone.now()
            with transaction.atomic():
                new_ver = _insert_version(
                    poc,
                    copy.deepcopy(cached.spec),
                    EditSource.CACHE_HIT,
                    latest,
                    user,
                    ai_meta={
                        "ai_generated": cached.ai_generated,
                        "ai_model": cached.ai_model,
                        "ai_prompt_version": cached.ai_prompt_version,
                    },
                    cache_key=cache_key,
                )
                locked_poc = PocSite.objects.select_for_update(no_key=True).get(pk=poc.pk)
                locked_poc.template = template.key
                locked_poc.status = _restored_status(locked_poc)
                locked_poc.previous_status = ""
                locked_poc.last_edited_at = now
                if locked_poc.expires_at is None and locked_poc.published_at is None:
                    locked_poc.expires_at = now + timedelta(days=90)
                locked_poc.last_generation_error = None
                locked_poc.save(
                    update_fields=[
                        "template",
                        "status",
                        "previous_status",
                        "last_edited_at",
                        "expires_at",
                        "last_generation_error",
                        "updated_at",
                    ]
                )
                events.emit(
                    "poc.cache_hit",
                    {
                        "poc_id": locked_poc.poc_id,
                        "startup_id": str(startup.pk),
                        "version": new_ver.version,
                        "cache_hit": True,
                    },
                    dedupe_key=f"poc-cache-hit:{locked_poc.pk}:{new_ver.version}",
                )
            poc.refresh_from_db()
            if job is not None:
                job_services.progress(job, 100)
            return GenerationResult(version=new_ver, cache_hit=True)

    # 2. Cache miss -> reserve quota before any AI call
    reservation = quotas.check_and_consume(user, poc, "spec_generation")

    funding = ctx_row.content.get("funding")
    raw_currency = funding.get("currency") if isinstance(funding, dict) else "USD"
    currency = str(raw_currency).upper() if isinstance(raw_currency, str) and len(raw_currency) == 3 else "USD"
    today_str = timezone.now().strftime("%Y-%m-%d")
    gold_examples = _select_gold_examples(template)
    context_text = (ctx_row.markdown or json.dumps(ctx_row.content, separators=(",", ":")))[:MAX_CONTEXT_CHARS]
    data_blocks = [{"source": "project_context", "content": context_text}]

    retry_errors: list[str] = []
    collected_errors: list[dict[str, str]] = []
    ai_result: ai.AIResult | None = None
    validated_spec: dict[str, Any] | None = None
    check_report: dict[str, Any] | None = None

    for attempt in range(2):
        prompt_input: dict[str, Any] = {
            "template_key": template.key,
            "template_default": template.default_spec,
            "requirements": {
                "required_pages": template.required_pages,
                "required_flows": template.required_flows,
                "min_records": template.min_records,
                "required_personas": template.required_personas,
            },
            "examples": gold_examples,
            "currency": currency,
            "today": today_str,
            "retry_errors": retry_errors,
        }
        try:
            ai_result = ai.structured(
                "poc_spec_generate",
                GENERATION_PROMPT_ID,
                GENERATION_PROMPT_VERSION,
                GENERATION_SCHEMA_ID,
                user=user,
                input=prompt_input,
                data_blocks=data_blocks,
                token_budget=GENERATION_TOKEN_BUDGET,
            )
        except (AiPaused, ProviderError, ProviderUnavailable):
            if attempt == 0:
                reservation.refund()
            raise
        except DomainError as exc:
            if exc.code in ("ai_paused", "ai_unavailable", "provider_unavailable"):
                if attempt == 0:
                    reservation.refund()
                raise
            if exc.code == "ai_invalid_output":
                raw_errs = (exc.details or {}).get("errors") or [exc.message]
                collected_errors = [{"code": "schema", "path": "", "message": str(e)} for e in raw_errs[:10]]
                retry_errors = [str(e) for e in raw_errs[:10]]
                continue
            raise

        if job is not None and attempt == 0:
            job_services.progress(job, 40)

        output = ai_result.output
        if not isinstance(output, dict):
            collected_errors = [{"code": "schema", "path": "", "message": "PoC spec must be a JSON object."}]
            retry_errors = ["PoC spec must be a JSON object."]
            continue

        candidate = _apply_code_facts(
            output,
            template_key=template.key,
            context_content=ctx_row.content,
            startup=startup,
        )
        spec_errors = poc_spec.validate(candidate)
        if not spec_errors:
            outcome = _run_registered_checkers(candidate, template, ctx_row)
            spec_errors = outcome.hard_errors
            check_report = outcome.report

        if not spec_errors:
            validated_spec = candidate
            break

        collected_errors = [err.to_dict() for err in spec_errors[:10]]
        retry_errors = [f"[{err.code}] {err.path or '(root)'}: {err.message}" for err in spec_errors[:10]]

    if validated_spec is None or ai_result is None:
        first_five = collected_errors[:5]
        reporting.file_system_report("poc_site", poc.pk, "poc_spec_invalid", {"errors": first_five})
        raise DomainError(
            "poc_spec_invalid",
            "We could not build a valid demo from this pitch.",
            422,
            {"errors": first_five},
        )

    if job is not None:
        job_services.progress(job, 80)

    # Optional fit check hook (POC-F15; runs after code checks pass, outside user quota)
    for fit_fn in _fit_checkers:
        check_report = fit_fn(validated_spec, ctx_row, user, check_report)

    labels = ai.label_fields(ai_result)
    now = timezone.now()

    with transaction.atomic():
        new_ver = _insert_version(
            poc,
            validated_spec,
            EditSource.AI_GENERATE,
            latest,
            user,
            ai_meta=labels,
            cache_key=cache_key,
            check_report=check_report,
        )
        locked_poc = PocSite.objects.select_for_update(no_key=True).get(pk=poc.pk)
        locked_poc.template = template.key
        locked_poc.status = _restored_status(locked_poc)
        locked_poc.previous_status = ""
        locked_poc.last_edited_at = now
        if locked_poc.published_at is None:
            locked_poc.expires_at = now + timedelta(days=90)
        locked_poc.last_generation_error = None
        locked_poc.save(
            update_fields=[
                "template",
                "status",
                "previous_status",
                "last_edited_at",
                "expires_at",
                "last_generation_error",
                "updated_at",
            ]
        )
        events.emit(
            "poc.spec_generated",
            {
                "poc_id": locked_poc.poc_id,
                "startup_id": str(startup.pk),
                "version": new_ver.version,
                "cache_hit": False,
            },
            dedupe_key=f"poc-spec-gen:{locked_poc.pk}:{new_ver.version}",
        )
        notify(
            startup.owner_id,
            "poc.spec_generated",
            body="Your PoC demo draft is ready.",
            path=f"/startups/{startup.pk}/poc",
            dedupe_key=f"poc-gen:{locked_poc.pk}:{new_ver.version}",
        )
        audit.record(
            actor=user,
            action="poc.spec_generated",
            target_type="poc_site",
            target_id=locked_poc.pk,
            data={
                "startup_id": str(startup.pk),
                "version": new_ver.version,
                "ai_model": new_ver.ai_model,
            },
        )

    poc.refresh_from_db()
    if job is not None:
        job_services.progress(job, 100)
    return GenerationResult(version=new_ver, cache_hit=False)


def start_generation(user: User, startup_id: Any, *, force: bool = False) -> Job:
    """Validate team access and preconditions, transition/create `PocSite`, and start `poc.generate`."""
    startup = members.get_startup_for_team(user, startup_id)
    ctx_row = startups.get_context(startup.pk)
    if ctx_row is None:
        raise DomainError("context_missing", "Finish your pitch first.", 409)

    picked_template = templates.pick(ctx_row.content)
    now = timezone.now()

    with transaction.atomic():
        poc = PocSite.objects.select_for_update(no_key=True).filter(startup=startup).first()
        if poc is not None:
            if poc.status == PocSiteStatus.TAKEN_DOWN:
                raise DomainError("poc_taken_down", "This PoC has been taken down and cannot be regenerated.", 409)
            if poc.status == PocSiteStatus.GENERATING:
                raise DomainError("generation_in_progress", "PoC generation is already in progress.", 409)
            poc.previous_status = poc.status
            poc.status = PocSiteStatus.GENERATING
            poc.save(update_fields=["previous_status", "status", "updated_at"])
        else:
            poc = PocSite.objects.create(
                startup=startup,
                poc_id=generate_poc_id(),
                template=picked_template,
                status=PocSiteStatus.GENERATING,
                expires_at=now + timedelta(days=90),
            )

        return job_services.start(
            "poc.generate",
            owner=user,
            target=("poc_site", poc.pk),
            params={"poc_id": str(poc.pk), "user_id": str(user.pk), "force": force},
        )


def start_initial_generation_on_pitch_completed(startup_id: str) -> Job | None:
    """Idempotently create `PocSite` and enqueue `poc.generate` the first time a pitch completes."""
    startup = Startup.objects.select_related("owner").filter(pk=startup_id).first()
    if startup is None:
        return None
    if PocSite.objects.filter(startup=startup).exists():
        return None
    ctx_row = startups.get_context(startup.pk)
    if ctx_row is None:
        return None

    picked_template = templates.pick(ctx_row.content)
    now = timezone.now()
    try:
        with transaction.atomic():
            if PocSite.objects.filter(startup=startup).exists():
                return None
            poc = PocSite.objects.create(
                startup=startup,
                poc_id=generate_poc_id(),
                template=picked_template,
                status=PocSiteStatus.GENERATING,
                expires_at=now + timedelta(days=90),
            )
            return job_services.start(
                "poc.generate",
                owner=startup.owner,
                target=("poc_site", poc.pk),
                params={"poc_id": str(poc.pk), "user_id": str(startup.owner_id), "force": False},
            )
    except IntegrityError:
        return None


def _check_summary_for(latest: PocSpecVersion | None) -> dict[str, Any] | None:
    """Build `check_summary` when `latest.check_report` exists (`None` until POC-F15)."""
    if latest is None or not isinstance(latest.check_report, dict):
        return None
    report = latest.check_report
    checks = report.get("checks")
    hard_count = 0
    soft_count = 0
    if isinstance(checks, list):
        for item in checks:
            if isinstance(item, dict) and not item.get("passed", True):
                findings = item.get("findings")
                n = len(findings) if isinstance(findings, list) and findings else 1
                if item.get("severity") == "hard":
                    hard_count += n
                else:
                    soft_count += n
    return {
        "version": latest.version,
        "status": report.get("status"),
        "hard": hard_count,
        "soft": soft_count,
    }


def get_startup_poc(user: User, startup_id: Any) -> dict[str, Any] | None:
    """Return serialized `PocSite` payload for `GET /api/v1/startups/{id}/poc`, or `None` if no site."""
    startup = members.get_startup_for_team(user, startup_id)
    poc = PocSite.objects.select_related("live_version").filter(startup=startup).first()
    if poc is None:
        return None

    latest = PocSpecVersion.objects.filter(poc=poc).order_by("-version").first()
    version_count = PocSpecVersion.objects.filter(poc=poc).count()
    latest_job = (
        Job.objects.filter(kind="poc.generate", target_type="poc_site", target_id=str(poc.pk))
        .order_by("-created_at")
        .first()
    )

    def _iso(dt: Any) -> str | None:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt is not None else None

    payload: dict[str, Any] = {
        "poc_id": poc.poc_id,
        "status": poc.status,
        "template": poc.template,
        "tier": poc.tier,
        "live_version": poc.live_version.version if poc.live_version is not None else None,
        "latest_version": latest.version if latest is not None else None,
        "version_count": version_count,
        "expires_at": _iso(poc.expires_at),
        "last_edited_at": _iso(poc.last_edited_at),
        "published_at": _iso(poc.published_at),
        "generation_job_id": str(latest_job.pk) if latest_job is not None else None,
        "last_generation_error": poc.last_generation_error,
        "check_summary": _check_summary_for(latest),
        "usage": quotas.usage(user, poc),
        "snapshot_pending": poc.snapshot_pending,
        "ai_generated": True,
    }
    if poc.status == PocSiteStatus.LIVE:
        payload["public_url"] = poc.public_url
    if members.is_owner(user, startup):
        payload["takedown_reason"] = poc.takedown_reason or None
    return payload
