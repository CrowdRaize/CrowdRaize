# mypy: ignore-errors
# ruff: noqa: E501, S101
"""Shared helpers for the PITCH tests (docs/04-pitch/tests/README.md section 1)."""

import copy
from typing import Any

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.conftest import signed_in
from crowdraise.auth.tests.factories import PASSWORD, UserFactory
from crowdraise.events.testing import drain
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.platform import providers
from crowdraise.startups import pitch_steps as ps
from crowdraise.startups.artifacts import templates

API = "/api/v1"


def founder() -> Any:
    return UserFactory(role=Role.FOUNDER)


def investor() -> Any:
    return UserFactory(role=Role.INVESTOR)


def admin() -> Any:
    return UserFactory(role=Role.ADMIN)


def api(user: Any) -> Any:
    client, _ = signed_in(user.email, PASSWORD)
    return client


def code(response: Any) -> str:
    return str(response.json()["error"]["code"])


def details(response: Any) -> dict[str, Any]:
    return dict(response.json()["error"].get("details") or {})


def admin_api(user: Any) -> Any:
    from crowdraise.auth.tests.conftest import make_api

    client = make_api("web")
    client.force_authenticate(user)
    return client


def llm() -> Any:
    return providers.get("llm")


def gateway(output: Any) -> dict[str, Any]:
    return {
        "output": output,
        "model": "m",
        "prompt_id": "x",
        "prompt_version": "v1",
        "usage": {"input_tokens": 1, "output_tokens": 1},
        "ai_generated": True,
        "advisory_scope": None,
    }


def script_turn(
    *, sufficient: bool, key: str | None = None, reply: str = "Thanks.", answer: dict[str, Any] | None = None
) -> dict[str, Any]:
    structured = answer if answer is not None else (ps.example(key) if key and sufficient else None)
    return gateway(
        {
            "reply": reply,
            "sufficient": sufficient,
            "structured_answer": structured,
            "draft_answer": {},
            "missing": [] if sufficient else ["detail"],
        }
    )


def script_artifact(kind: str, **overrides: Any) -> dict[str, Any]:
    out = copy.deepcopy(templates.output_schema(kind)["examples"][0])
    out.update(overrides)
    return out


def checker(grounding: int = 4, **dims: int) -> dict[str, Any]:
    scores = {
        "grounding": grounding,
        "specificity": 4,
        "consistency": 4,
        "completeness": 4,
        "investor_usefulness": 4,
        "clarity": 4,
        **dims,
    }
    return gateway({"scores": scores, "weak_sections": [] if grounding >= 4 else ["market"], "notes": ""})


def run_jobs() -> int:
    n = 0
    while True:
        job = Job.objects.filter(kind="pitch.artifact", status="queued").order_by("created_at").first()
        if job is None:
            drain()  # deliver job.failed -> artifacts.on_job_failed, as the worker would
            return n
        job_services.run(str(job.pk), 0, 0)
        n += 1


def new_startup(client: Any, name: str = "HandyLoop", **extra: Any) -> str:
    r = client.post(
        f"{API}/startups",
        {"name": name, "tagline": "Repairs, booked", "industry": "ecommerce", "stage": "mvp", **extra},
        format="json",
    )
    assert r.status_code == 201, r.content
    return str(r.json()["id"])


def complete_pitch(client: Any, settings: Any, name: str = "HandyLoop", *, auto_generate: bool = False) -> str:
    settings.PITCH_DEMO_FAKE_COMPLETE = True
    settings.PITCH_AUTO_GENERATE_DOCUMENTS = auto_generate
    sid = new_startup(client, name)
    for _ in range(9):
        assert client.post(f"{API}/startups/{sid}/pitch", {"message": "x"}, format="json").status_code == 200
    drain()
    return sid


def ready_startup(settings: Any, name: str = "HandyLoop") -> tuple[Any, Any, str]:
    owner = founder()
    client = api(owner)
    sid = complete_pitch(client, settings, name)
    assert client.post(f"{API}/startups/{sid}/generate").status_code == 202
    run_jobs()
    return owner, client, sid
