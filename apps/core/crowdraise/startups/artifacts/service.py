# ruff: noqa: E501
"""Artifact requests, generation job, listing (PITCH-F04)."""

from typing import Any

import structlog
from django.db import transaction
from django.db.models import Max

from crowdraise import jobs
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.events import services as events
from crowdraise.files import services as storage
from crowdraise.notifications.services import notify
from crowdraise.platform import ai_budget
from crowdraise.platform.errors import DomainError
from crowdraise.startups import context as ctx_mod
from crowdraise.startups import quality
from crowdraise.startups import services as startups
from crowdraise.startups.artifacts import DEPENDENT_KINDS, KIND_ORDER, GenContext, get_spec, templates
from crowdraise.startups.models import Artifact, PitchSession, Startup, StartupStatus

log = structlog.get_logger(__name__)
ACTIVE = (Artifact.Status.QUEUED, Artifact.Status.GENERATING)
TRANSIENT_AI_CODES = ("ai_unavailable", "provider_unavailable")
MIME = {"pdf": "application/pdf", "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
TITLES = {
    "feasibility": "feasibility report",
    "deck": "pitch deck",
    "proposal": "proposal",
    "summary": "executive summary",
}


def _spec_or_404(kind: str) -> Any:
    spec = get_spec(kind)
    if kind not in KIND_ORDER or spec is None:
        raise DomainError("unknown_artifact_kind", "Unknown document kind.", 404)
    return spec


def _check_budget() -> None:
    policy = ai_budget.policy()
    if policy.document_regeneration_paused:
        assert policy.paused_until is not None  # noqa: S101 - paused levels always have an end date
        raise ai_budget.AiPaused(policy.paused_until, policy.level)


def _feasibility_ready(startup: Startup, context_version: int) -> Artifact | None:
    return (
        Artifact.objects.filter(startup=startup, kind="feasibility", status="ready", context_version=context_version)
        .order_by("-version")
        .first()
    )


def _create_row(startup: Startup, kind: str, context_version: int, user: User) -> Artifact:
    spec = get_spec(kind)
    assert spec is not None  # noqa: S101
    last = Artifact.objects.filter(startup=startup, kind=kind).aggregate(m=Max("version"))["m"] or 0
    return Artifact.objects.create(
        startup=startup, kind=kind, version=last + 1, context_version=context_version, format=spec.format,
        template_version=templates.load_template(kind)["template_version"], generated_by=user,
    )  # fmt: skip


def _enqueue(artifact: Artifact, user: User) -> Artifact:
    job = jobs.start(
        "pitch.artifact", owner=user, target=("startup", artifact.startup_id),
        params={"startup_id": str(artifact.startup_id), "kind": artifact.kind, "artifact_id": str(artifact.pk)},
    )  # fmt: skip
    artifact.job = job
    artifact.save(update_fields=["job", "updated_at"])
    return artifact


def _latest_context(startup: Startup) -> Any:
    row = ctx_mod.get_context(startup.pk)
    session = PitchSession.objects.filter(startup=startup, completed_at__isnull=False).exists()
    if row is None or not session:
        raise DomainError("pitch_incomplete", "Finish all nine pitch steps first.", 409)
    return row


def request_artifact(startup: Startup, kind: str, user: User) -> Artifact:
    _spec_or_404(kind)
    with transaction.atomic():
        Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        context = _latest_context(startup)
        active = Artifact.objects.filter(startup=startup, kind=kind, status__in=ACTIVE).first()
        if active is not None:
            raise DomainError(
                "generation_in_progress",
                "This document is already being generated.",
                409,
                {"artifact_id": str(active.pk)},
            )
        if kind in DEPENDENT_KINDS and _feasibility_ready(startup, context.version) is None:
            raise DomainError("feasibility_required", "Generate the feasibility report first.", 409)
        _check_budget()
        return _enqueue(_create_row(startup, kind, context.version, user), user)


def generate_all(startup: Startup, user: User) -> list[dict[str, Any]]:
    kinds = [k for k in KIND_ORDER if get_spec(k) is not None]
    _spec_or_404("feasibility")
    with transaction.atomic():
        Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
        context = _latest_context(startup)
        if Artifact.objects.filter(startup=startup, status__in=ACTIVE).exists():
            active = Artifact.objects.filter(startup=startup, status__in=ACTIVE).first()
            raise DomainError(
                "generation_in_progress",
                "Documents are already being generated.",
                409,
                {"artifact_id": str(active.pk) if active else None},
            )
        _check_budget()
        ready_now = _feasibility_ready(startup, context.version) is not None
        out: list[dict[str, Any]] = []
        for kind in kinds:
            if Artifact.objects.filter(
                startup=startup, kind=kind, status="ready", context_version=context.version
            ).exists():
                out.append({"kind": kind, "job_id": None, "artifact_id": None, "skipped": True})
                continue
            row = _create_row(startup, kind, context.version, user)
            if kind == "feasibility" or ready_now:
                _enqueue(row, user)
            out.append({"kind": kind, "job_id": str(row.job_id) if row.job_id else None, "artifact_id": str(row.pk)})
        return out


def auto_generate_on_pitch_completed(startup_id: str) -> list[dict[str, Any]] | None:
    """PITCH-F04 handoff: once the pitch is complete, generate all four documents for the new context.

    Skips quietly when documents are already in flight or the AI budget is exhausted (the founder can
    still press "Generate" later); never raises into the event dispatcher.
    """
    from django.conf import settings

    if not getattr(settings, "PITCH_AUTO_GENERATE_DOCUMENTS", True):
        return None
    startup = Startup.objects.select_related("owner").filter(pk=startup_id).first()
    if startup is None or ctx_mod.get_context(startup.pk) is None:
        return None
    try:
        return generate_all(startup, startup.owner)
    except DomainError as exc:
        log.info("artifacts.auto_generate_skipped", startup_id=str(startup_id), code=exc.code)
        return None


def _chain_dependents(startup: Startup, context_version: int, user: User) -> None:
    for row in Artifact.objects.filter(
        startup=startup, kind__in=DEPENDENT_KINDS, status="queued", job__isnull=True, context_version=context_version
    ):
        _enqueue(row, user)


def _fail(artifact: Artifact, code: str) -> None:
    with transaction.atomic():
        row = Artifact.objects.select_for_update().get(pk=artifact.pk)
        if row.status in ("ready", "failed"):
            return
        row.status, row.error = Artifact.Status.FAILED, code[:200]
        row.save(update_fields=["status", "error", "updated_at"])
        if row.kind == "feasibility":
            # Dependents wait (queued, no job) for this feasibility report. Without it they never start, and
            # as ACTIVE rows they would block every later generate_all with `generation_in_progress`.
            Artifact.objects.filter(
                startup_id=row.startup_id,
                kind__in=DEPENDENT_KINDS,
                status=Artifact.Status.QUEUED,
                job__isnull=True,
                context_version=row.context_version,
            ).update(status=Artifact.Status.FAILED, error="feasibility_failed")
        events.emit(
            "artifact.failed",
            {"startup_id": str(row.startup_id), "artifact_id": str(row.pk), "kind": row.kind, "error": code[:60]},
            dedupe_key=f"artifact-failed:{row.pk}",
        )
        notify(
            row.startup.owner_id, "artifact.failed", body=f"We could not generate your {TITLES[row.kind]}. Try again.",
            payload={"startup_id": str(row.startup_id), "artifact_id": str(row.pk)}, path=f"/startups/{row.startup_id}/documents",
            dedupe_key=f"artifact-failed:{row.pk}",
        )  # fmt: skip


def _maybe_ready(startup: Startup, actor: User) -> None:
    fresh = Startup.objects.select_for_update(no_key=True).get(pk=startup.pk)
    latest = ctx_mod.get_context(fresh.pk)
    if fresh.status != StartupStatus.PITCHING or latest is None:
        return
    done = set(
        Artifact.objects.filter(startup=fresh, status="ready", context_version=latest.version).values_list(
            "kind", flat=True
        )
    )
    if set(KIND_ORDER) <= done:
        startups.set_status(fresh, StartupStatus.READY, actor=actor)


def run_job(job: Any, *, startup_id: str, kind: str, artifact_id: str) -> dict[str, Any]:
    artifact = Artifact.objects.select_related("startup", "startup__owner").get(pk=artifact_id)
    startup, user = artifact.startup, artifact.startup.owner
    spec = _spec_or_404(kind)
    try:
        Artifact.objects.filter(pk=artifact.pk).update(status=Artifact.Status.GENERATING)
        _check_budget()
        context = ctx_mod.get_context(startup.pk, artifact.context_version)
        if context is None:
            raise DomainError("pitch_incomplete", "The project context is missing.", 409)
        feasibility = None
        if kind in DEPENDENT_KINDS:
            feasibility = _feasibility_ready(startup, artifact.context_version)
            if feasibility is None:
                raise DomainError("feasibility_required", "Generate the feasibility report first.", 409)
        gen = GenContext(user=user, artifact=artifact, feasibility=feasibility)
        jobs.progress(job, 10)
        content = spec.content_fn(context, gen)
        content, quality_result = _quality_gate(spec, content, context, gen)
        jobs.progress(job, 40)
        meta = {
            "version": artifact.version,
            "context_version": artifact.context_version,
            "generated_at": artifact.created_at.isoformat(),
            "startup_name": startup.name,
        }
        data = spec.render_fn(content, context, meta)
        jobs.progress(job, 80)
        document = storage.put_bytes(
            user, "pitch_artifact", f"{startup.slug}-{kind}-v{artifact.version}.{spec.format}", data, MIME[spec.format]
        )
    except Exception as exc:
        code = getattr(exc, "code", None) or type(exc).__name__
        if code in TRANSIENT_AI_CODES:
            # Provider rate limit or outage (e.g. Groq tokens-per-minute while the PoC is generated in
            # parallel): put the row back and let the job framework retry after 30 s, then 120 s. When
            # retries run out the job fails and `on_job_failed` marks this row (and its dependents) failed.
            Artifact.objects.filter(pk=artifact.pk, status=Artifact.Status.GENERATING).update(
                status=Artifact.Status.QUEUED
            )
            raise jobs.Retryable(code) from exc
        _fail(artifact, code)
        raise
    with transaction.atomic():
        artifact.content, artifact.file, artifact.status = content, document, Artifact.Status.READY
        artifact.ai_model = gen.ai.get("ai_model", "")
        artifact.ai_prompt_version = gen.ai.get("ai_prompt_version", f"{spec.prompt_id}@{spec.prompt_version}")
        artifact.error = ""
        artifact.quality = quality_result
        artifact.save()
        _quality_effects(artifact, user, quality_result)
        audit.record(
            actor=user, action="artifact.generated", target_type="artifact", target_id=artifact.pk,
            data={"kind": kind, "version": artifact.version, "context_version": artifact.context_version},
        )  # fmt: skip
        events.emit(
            "artifact.ready",
            {
                "startup_id": str(startup.pk),
                "artifact_id": str(artifact.pk),
                "kind": kind,
                "version": artifact.version,
                "context_version": artifact.context_version,
            },
            dedupe_key=f"artifact-ready:{artifact.pk}",
        )
        notify(
            user.pk, "artifact.ready", body=f"Your {TITLES[kind]} is ready.",
            payload={"startup_id": str(startup.pk), "artifact_id": str(artifact.pk)}, path=f"/startups/{startup.pk}/documents",
            dedupe_key=f"artifact-ready:{artifact.pk}",
        )  # fmt: skip
        if kind == "feasibility":
            _chain_dependents(startup, artifact.context_version, user)
        _maybe_ready(startup, user)
    jobs.progress(job, 100)
    return {"artifact_id": str(artifact.pk), "version": artifact.version}


def _quality_gate(
    spec: Any, content: dict[str, Any], context: Any, gen: GenContext
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Check the content; when flagged and AI is allowed, regenerate once with the weak sections as feedback."""
    quality_result = quality.evaluate(spec, content, context, gen, attempts=1)
    if quality_result["status"] == "flagged" and quality_result.get("reason") in (None, "code_checks"):
        gen.feedback = {
            "weak_sections": quality_result.get("weak_sections", []),
            "code_issues": quality_result["code_issues"],
        }
        try:
            second = spec.content_fn(context, gen)
            second_result = quality.evaluate(spec, second, context, gen, attempts=2)
        except DomainError:
            quality_result["attempts"] = 2
            return content, quality_result
        finally:
            gen.feedback = None
        return second, second_result
    return content, quality_result


def _quality_effects(artifact: Artifact, user: User, result: dict[str, Any]) -> None:
    audit.record(
        actor=user, action="artifact.quality_checked", target_type="artifact", target_id=artifact.pk,
        data={"kind": artifact.kind, "status": result["status"], "attempts": result["attempts"]},
    )  # fmt: skip
    if result["status"] == "flagged":
        events.emit(
            "artifact.flagged",
            {"startup_id": str(artifact.startup_id), "artifact_id": str(artifact.pk), "kind": artifact.kind},
            dedupe_key=f"artifact-flagged:{artifact.pk}:{result['attempts']}",
        )
        notify(
            user.pk, "artifact.flagged", body=f"Your {TITLES[artifact.kind]} needs a look before you publish.",
            payload={"startup_id": str(artifact.startup_id), "artifact_id": str(artifact.pk)},
            path=f"/startups/{artifact.startup_id}/documents", dedupe_key=f"artifact-flagged:{artifact.pk}:{result['attempts']}",
        )  # fmt: skip


def recheck(artifact_id: Any, user: User) -> dict[str, Any]:
    """Re-run the quality check on a ready document without regenerating it (owner only)."""
    row = Artifact.objects.select_related("startup", "startup__owner").filter(pk=artifact_id).first()
    if row is None or row.startup.owner_id != user.pk:
        raise DomainError("not_found", "Not found.", 404)
    if row.status != "ready":
        raise DomainError("artifact_not_ready", "The document is not ready.", 409)
    if not ai_budget.policy().allows("reducible"):
        policy = ai_budget.policy()
        assert policy.paused_until is not None or policy.level != "normal"  # noqa: S101
        raise DomainError("ai_paused", "AI checks are paused.", 503, {"level": policy.level})
    context = ctx_mod.get_context(row.startup_id, row.context_version)
    if context is None:
        raise DomainError("pitch_incomplete", "The project context is missing.", 409)
    feasibility = _feasibility_ready(row.startup, row.context_version) if row.kind in DEPENDENT_KINDS else None
    gen = GenContext(user=row.startup.owner, artifact=row, feasibility=feasibility)
    result = quality.evaluate(
        _spec_or_404(row.kind), dict(row.content or {}), context, gen, attempts=row.quality.get("attempts", 1)
    )
    with transaction.atomic():
        row.quality = result
        row.save(update_fields=["quality", "updated_at"])
        _quality_effects(row, row.startup.owner, result)
    return {"quality": result}


def on_job_failed(job_id: str) -> None:
    for row in Artifact.objects.filter(job_id=job_id, status__in=ACTIVE):
        _fail(row, "job_failed")


# ---- reading -------------------------------------------------------------------------------------------------------


def _item(a: Artifact, *, owner: bool, latest_ctx: int) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": str(a.pk), "version": a.version, "status": a.status, "context_version": a.context_version,
        "format": a.format, "ai_generated": True, "ai_model": a.ai_model, "template_version": a.template_version,
        "created_at": a.created_at.isoformat().replace("+00:00", "Z"), "stale": a.context_version < latest_ctx,
    }  # fmt: skip
    if owner:
        item.update(job_id=str(a.job_id) if a.job_id else None, quality=a.quality)
        if a.error:
            item["error"] = a.error
    return item


def list_view(startup: Startup, viewer: User) -> dict[str, Any]:
    owner = startup.owner_id == viewer.pk
    latest = ctx_mod.get_context(startup.pk)
    latest_ctx = latest.version if latest else 0
    rows = Artifact.objects.filter(startup=startup)
    if not owner:
        rows = rows.filter(status="ready")
    kinds: dict[str, Any] = {}
    for kind in KIND_ORDER:
        history = [_item(a, owner=owner, latest_ctx=latest_ctx) for a in rows.filter(kind=kind).order_by("-version")]
        kinds[kind] = {"latest": history[0] if history else None, "history": history}
    all_rows = Artifact.objects.filter(startup=startup)
    ready_kinds = set(all_rows.filter(status="ready", context_version=latest_ctx).values_list("kind", flat=True))
    return {
        "kinds": kinds, "context_version": latest_ctx,
        "generating": all_rows.filter(status__in=ACTIVE).exists() if owner else False,
        "all_ready": set(KIND_ORDER) <= ready_kinds,
    }  # fmt: skip


def get_artifact(artifact_id: Any, viewer: User) -> Artifact:
    try:
        row = Artifact.objects.select_related("startup").filter(pk=artifact_id).first()
    except (ValueError, TypeError):
        row = None
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    startup = startups.get_for_viewer(viewer, row.startup_id)
    if startup.owner_id != viewer.pk and row.status != "ready":
        raise DomainError("not_found", "Not found.", 404)
    return row


def detail(row: Artifact, viewer: User) -> dict[str, Any]:
    latest = ctx_mod.get_context(row.startup_id)
    item = _item(row, owner=row.startup.owner_id == viewer.pk, latest_ctx=latest.version if latest else 0)
    item["content"] = row.content
    return item
