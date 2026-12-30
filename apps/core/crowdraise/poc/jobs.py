"""Background job handlers for crowdraise.poc (POC-F04+)."""

from __future__ import annotations

from typing import Any

from django.db import transaction

from crowdraise.accounts.models import User
from crowdraise.jobs import registry as jobs
from crowdraise.jobs.models import Job
from crowdraise.platform.errors import DomainError
from crowdraise.poc import generation, upgrades
from crowdraise.poc.models import PocSite


def _record_generation_failure(poc_pk: str, code: str, message: str) -> None:
    with transaction.atomic():
        poc = PocSite.objects.select_for_update(no_key=True).filter(pk=poc_pk).first()
        if poc is None:
            return
        poc.status = generation._restored_status(poc)
        poc.previous_status = ""
        poc.last_generation_error = {"code": code, "message": message}
        poc.save(update_fields=["status", "previous_status", "last_generation_error", "updated_at"])


@jobs.register("poc.generate")
def run_poc_generate(job: Job, *, poc_id: str, user_id: str, force: bool = False) -> dict[str, Any]:
    poc = PocSite.objects.get(pk=poc_id)
    user = User.objects.get(pk=user_id)
    try:
        res = generation.generate(poc, user, force_regenerate=bool(force), job=job)
    except DomainError as exc:
        _record_generation_failure(poc_id, exc.code, exc.message)
        if exc.code in ("ai_unavailable", "provider_unavailable"):
            # Transient provider failure (rate limit/outage). The quota was refunded; retry after 30 s, 120 s.
            raise jobs.Retryable(exc.code) from exc
        raise
    except Exception:
        _record_generation_failure(poc_id, "internal_error", "The job failed.")
        raise

    return {
        "poc_id": poc.poc_id,
        "version": res.version.version,
        "cache_hit": res.cache_hit,
    }


@jobs.register("poc.upgrade_build")
def run_poc_upgrade_build(job: Job, *, upgrade_id: str) -> dict[str, Any]:
    return upgrades.run_build_job(upgrade_id, job=job)
