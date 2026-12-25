# mypy: ignore-errors
# ruff: noqa: E501, S101
"""Factories and helpers for POC module tests (docs/05-poc/tests/README.md §1)."""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from crowdraise.accounts.models import Role, User
from crowdraise.auth.tests.conftest import signed_in
from crowdraise.auth.tests.factories import PASSWORD, UserFactory
from crowdraise.events.testing import drain
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.poc import examples, members, templates
from crowdraise.startups.models import ProjectContext, Startup

API = "/api/v1"


def make_founder(**kwargs: Any) -> User:
    return UserFactory(role=Role.FOUNDER, **kwargs)


def make_user(role: str = Role.INVESTOR, **kwargs: Any) -> User:
    return UserFactory(role=role, **kwargs)


def api_for(user: User) -> Any:
    client, _ = signed_in(user.email, PASSWORD)
    return client


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def make_startup(
    owner: User | None = None,
    *,
    name: str = "HandyLoop",
    industry: str = "marketplace",
    tagline: str = "Local services booked fast",
    stage: str = "mvp",
) -> tuple[User, Startup]:
    founder = owner or make_founder()
    startup = Startup.objects.create(
        owner=founder,
        name=name,
        tagline=tagline,
        industry=industry,
        stage=stage,
    )
    members.ensure_owner(startup)
    return founder, startup


def make_context(
    startup: Startup,
    *,
    version: int = 1,
    industry: str | None = None,
    revenue_model: str = "commission on listings",
    currency: str = "USD",
    ask_minor: int = 25000000,
    extra_solution: str = "A two-sided marketplace connecting buyers and local providers.",
) -> ProjectContext:
    content: dict[str, Any] = {
        "schema_version": "project_context.v1",
        "identity": {
            "name": startup.name,
            "tagline": startup.tagline,
            "industry": industry or startup.industry,
            "stage": startup.stage,
            "slug": startup.slug,
        },
        "solution": extra_solution,
        "revenue_model": revenue_model,
        "funding": {
            "ask_minor": ask_minor,
            "currency": currency,
        },
    }
    markdown = f"# {startup.name}\n\n{startup.tagline}\n\n{extra_solution}\n"
    source_hash = hashlib.sha256(json.dumps(content, sort_keys=True).encode("utf-8")).hexdigest()
    return ProjectContext.objects.create(
        startup=startup,
        version=version,
        content=content,
        markdown=markdown,
        source_hash=source_hash,
    )


def good_spec(template_key: str = "marketplace") -> dict[str, Any]:
    """Return a deep copy of a valid spec for `template_key`."""
    candidates = examples.load(template_key, status="candidate")
    if candidates:
        return copy.deepcopy(candidates[0])
    return copy.deepcopy(templates.get(template_key).default_spec)


def gateway_response(output: Any, *, model: str = "claude-haiku-5-5") -> dict[str, Any]:
    return {
        "output": output,
        "model": model,
        "prompt_id": "poc_spec_generate",
        "prompt_version": "v1",
        "usage": {"input_tokens": 100, "output_tokens": 200},
        "ai_generated": True,
        "advisory_scope": None,
    }


def run_poc_jobs() -> int:
    """Drain all queued `poc.generate` jobs synchronously."""
    ran = 0
    while True:
        job = Job.objects.filter(kind="poc.generate", status="queued").order_by("created_at").first()
        if job is None:
            return ran
        job_services.run(str(job.pk), 0, 0)
        ran += 1


__all__ = [
    "API",
    "PASSWORD",
    "api_for",
    "drain",
    "error_code",
    "gateway_response",
    "good_spec",
    "make_context",
    "make_founder",
    "make_startup",
    "make_user",
    "run_poc_jobs",
]
