# mypy: ignore-errors
# ruff: noqa: E501, S101, S603
"""End-to-end POC module pipeline checks (P01..P12 from architecture/poc.module.prompt.md)."""

from __future__ import annotations

import base64
import copy
import json
import os
import socket
import subprocess
import time
import uuid
from datetime import timedelta
from pathlib import Path
from unittest import mock

import httpx
import pytest
from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from crowdraise import poc as poc_pkg
from crowdraise.accounts.models import Role
from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.events import services as events
from crowdraise.events.models import OutboxEvent
from crowdraise.platform import ai, ai_client
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.poc import checks, containers, expiry, publishing, quotas, tasks, upgrades, versions
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, PocTier, PocUpgrade, UpgradeStatus
from crowdraise.poc.tests.factories import (
    api_for,
    drain,
    error_code,
    gateway_response,
    good_spec,
    make_context,
    make_founder,
    make_startup,
    make_user,
    run_poc_jobs,
)

RUNTIME_DIR = Path(__file__).resolve().parents[6] / "apps" / "poc-runtime"
RUNTIME_PYTHON = RUNTIME_DIR / ".venv" / "bin" / "python"


@pytest.fixture(scope="module")
def runtime_url():
    """Start an isolated poc-runtime uvicorn process for pipeline tests."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    b64_key = base64.b64encode(b"pipeline-preview-key-32-bytes!!").decode("ascii")
    env = {
        "PATH": os.environ.get("PATH", ""),
        "REDIS_URL": settings.REDIS_URL,
        "S3_ENDPOINT_URL": settings.S3_ENDPOINT_URL,
        "S3_BUCKET": settings.S3_BUCKET,
        "S3_REGION": settings.S3_REGION,
        "S3_ACCESS_KEY": settings.S3_ACCESS_KEY,
        "S3_SECRET_KEY": settings.S3_SECRET_KEY,
        "POC_PREVIEW_SIGNING_KEY": b64_key,
        "POC_COOKIE_DEV": "true",
    }
    proc = subprocess.Popen(
        [
            str(RUNTIME_PYTHON),
            "-m",
            "uvicorn",
            "app.main:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(RUNTIME_DIR),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"poc-runtime exited early ({proc.returncode}): {err}")
        try:
            r = httpx.get(f"{base_url}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        proc.terminate()
        raise RuntimeError("poc-runtime did not become healthy in time")

    try:
        yield base_url
    finally:
        proc.terminate()
        proc.wait(timeout=5)


@pytest.mark.django_db(transaction=True)
def test_p01_pitch_to_live_demo(seeded_templates: int, fake_llm, runtime_url: str) -> None:
    checks.register_hooks()
    publishing.clear_gates()
    publishing.register_gate(checks.publish_gate)

    owner, startup = make_startup(name="HandyLoop", industry="marketplace")
    ctx = make_context(startup, industry="marketplace")
    spec = good_spec("marketplace")
    fake_llm.script(
        "/v1/llm/structured",
        [gateway_response(spec), gateway_response({"score": 4, "notes": ["Fit"], "mismatched_paths": []})],
    )

    with transaction.atomic():
        events.emit(
            "pitch.completed",
            {"startup_id": str(startup.pk), "session_id": str(uuid.uuid4()), "context_version": ctx.version},
        )
    drain()
    assert run_poc_jobs() == 1

    poc = PocSite.objects.get(startup=startup)
    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        r_pub = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
    assert r_pub.status_code == 200 and r_pub.data["live_version"] == 1

    startup.refresh_from_db()
    assert startup.live_demo_url == poc.public_url

    with httpx.Client(base_url=runtime_url) as v:
        rs = v.get(f"/api/{poc.poc_id}/spec")
        assert rs.status_code == 200 and rs.json()["version"] == 1
        rf = v.post(f"/api/{poc.poc_id}/flows/browse_listings/run", json={"inputs": {}, "context": {}})
        assert rf.status_code == 200 and rf.json()["ok"] is True


@pytest.mark.django_db
def test_p02_cache_end_to_end(seeded_templates: int, fake_llm) -> None:
    checks.register_hooks()
    owner, startup = make_startup(name="HandyLoopCache", industry="marketplace")
    ctx = make_context(startup, industry="marketplace")
    spec = good_spec("marketplace")
    fake_llm.script(
        "/v1/llm/structured",
        [gateway_response(spec), gateway_response({"score": 4, "notes": ["Fit"], "mismatched_paths": []})],
    )

    c = api_for(owner)
    assert c.post(f"/api/v1/startups/{startup.pk}/poc", {}, format="json").status_code == 202
    assert run_poc_jobs() == 1
    calls_v1 = len(fake_llm.calls)

    # Unchanged pitch -> cache hit, 0 new AI calls
    assert c.post(f"/api/v1/startups/{startup.pk}/poc", {}, format="json").status_code == 202
    assert run_poc_jobs() == 1
    assert len(fake_llm.calls) == calls_v1
    poc = PocSite.objects.get(startup=startup)
    assert versions.get(poc, 2).edit_source == EditSource.CACHE_HIT

    # Changed pitch -> new AI call
    ctx.source_hash = "changed-" + ctx.source_hash[:16]
    ctx.save(update_fields=["source_hash"])
    fake_llm.script(
        "/v1/llm/structured",
        [gateway_response(spec), gateway_response({"score": 4, "notes": ["Fit"], "mismatched_paths": []})],
    )
    assert c.post(f"/api/v1/startups/{startup.pk}/poc", {}, format="json").status_code == 202
    assert run_poc_jobs() == 1
    assert len(fake_llm.calls) > calls_v1


@pytest.mark.django_db(transaction=True)
def test_p03_edit_loop_versions_undo_rollback(seeded_templates: int) -> None:
    checks.register_hooks()
    publishing.clear_gates()
    publishing.register_gate(checks.publish_gate)
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id="p03pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    c = api_for(owner)

    r_vis = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "Vis v2"}]},
        format="json",
    )
    assert r_vis.status_code == 201 and r_vis.data["version"] == 2

    r_prev = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "Update tagline", "base_version": 2}, format="json"
    )
    assert r_prev.status_code == 201
    r_acc = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{r_prev.data['preview_id']}/accept")
    assert r_acc.status_code == 201 and r_acc.data["version"] == 3 and r_acc.data["ai_generated"] is True

    assert c.post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json").data["version"] == 4
    assert c.post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json").data["version"] == 5

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        r_pub = c.post(f"/api/v1/pocs/{poc.poc_id}/versions/2/publish", {}, format="json")
    assert r_pub.status_code == 200 and r_pub.data["live_version"] == 6
    assert versions.get(poc, 6).edit_source == EditSource.ROLLBACK


@pytest.mark.django_db(transaction=True)
def test_p04_visitor_isolation_republish_and_reset(seeded_templates: int, runtime_url: str) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id="p04pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    v1 = versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    publishing.clear_gates()

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")

    with httpx.Client(base_url=runtime_url) as va, httpx.Client(base_url=runtime_url) as vb:
        va.get(f"/api/{poc.poc_id}/spec")
        vb.get(f"/api/{poc.poc_id}/spec")
        assert (
            va.post(
                f"/api/{poc.poc_id}/sandbox/listing",
                json={
                    "title": "A Only",
                    "category": "woodshop",
                    "price": 20,
                    "available_date": "2026-12-10",
                    "verified_seller": True,
                },
            )
        ).status_code == 201
        assert vb.get(f"/api/{poc.poc_id}/sandbox/listing").json()["total"] == 10

        # Republishing v2 does not wipe visitor A's overlay
        s2 = copy.deepcopy(v1.spec)
        s2["branding"]["tagline"] = "Republished"
        versions.create(poc, s2, EditSource.VISUAL, v1, owner)
        with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
            api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/2/publish", {}, format="json")
        assert va.get(f"/api/{poc.poc_id}/sandbox/listing").json()["total"] == 11

        assert va.post(f"/api/{poc.poc_id}/sandbox/reset").status_code == 204
        assert va.get(f"/api/{poc.poc_id}/sandbox/listing").json()["total"] == 10


@pytest.mark.django_db
def test_p05_quota_budget_and_credit_interplay(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id="p05pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    for _ in range(20):
        quotas.check_and_consume(owner, poc, "ai_edit")

    c = api_for(owner)
    assert (
        c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "over", "base_version": 1}, format="json"
        ).status_code
        == 429
    )

    # Visual edit works under quota & degrade_1
    with mock.patch.object(ai, "structured", side_effect=AiPaused(timezone.now(), "degrade_1")):
        assert (
            c.post(
                f"/api/v1/pocs/{poc.poc_id}/edits/visual",
                {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "Free"}]},
                format="json",
            ).status_code
            == 201
        )

    spent = []
    poc_pkg.register_credit_spender(lambda u, *, kind, ref: spent.append(kind))
    try:
        with mock.patch.object(quotas, "_charging_enabled", return_value=True):
            assert (
                c.post(
                    f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "paid", "base_version": 2}, format="json"
                ).status_code
                == 201
            )
            assert spent == ["poc_ai_edit"]
    finally:
        quotas.clear_credit_spender()


@pytest.mark.django_db
def test_p06_safety_stack_rejects_hostile_inputs(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id="p06pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    c = api_for(owner)

    # Visual edit with XSS
    r_v = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": [{"op": "replace", "path": "/pages/0/title", "value": "<script>1</script>"}]},
        format="json",
    )
    assert r_v.status_code == 422 and error_code(r_v) == "poc_spec_invalid"

    # Chat patch with XSS
    with mock.patch.dict(
        ai_client.FAKE_STRUCTURED_DEFAULTS,
        {
            "poc_chat_patch": lambda req: {
                "patch": [{"op": "replace", "path": "/pages/0/title", "value": "javascript:alert(1)"}],
                "summary": "xss",
            }
        },
    ):
        r_c = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "xss", "base_version": 1}, format="json")
    assert r_c.status_code == 422 and error_code(r_c) == "chat_patch_invalid"

    # Upgrade codegen with subprocess
    up = PocUpgrade.objects.create(
        poc=poc, requested_by=owner, base_version=1, gate="admin_approval", status=UpgradeStatus.APPROVED
    )
    with (
        mock.patch.object(upgrades, "is_flag_enabled", return_value=True),
        mock.patch.dict(
            ai_client.FAKE_STRUCTURED_DEFAULTS,
            {
                "poc_upgrade_codegen": lambda req: {
                    "files": [{"path": "main.py", "content": "import subprocess\n"}],
                    "start_command": ["uvicorn", "main:app"],
                }
            },
        ),
    ):
        res = upgrades.run_build_job(str(up.pk))
    assert res["status"] == UpgradeStatus.FAILED and res["failure"]["code"] == "scan_failed"


@pytest.mark.django_db(transaction=True)
def test_p07_takedown_and_expiry_across_modules(seeded_templates: int, runtime_url: str) -> None:
    owner, startup = make_startup()
    admin = make_user(role=Role.ADMIN)
    poc = PocSite.objects.create(
        startup=startup, poc_id="p07pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    publishing.clear_gates()

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")

    poc_pkg.takedown(poc, admin, "Abuse")
    startup.refresh_from_db()
    assert startup.live_demo_url is None
    assert httpx.get(f"{runtime_url}/api/{poc.poc_id}/spec").status_code == 404
    assert api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json").status_code == 409

    poc_pkg.clear_takedown(poc, admin, "Cleared")
    now = timezone.now()
    PocSite.objects.filter(pk=poc.pk).update(expires_at=now - timedelta(days=1))
    expiry.expiry_daily(now=now)
    assert api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/restore", {}, format="json").status_code == 200

    PocSite.objects.filter(pk=poc.pk).update(status=PocSiteStatus.EXPIRED, expired_at=now - timedelta(days=31))
    expiry.expiry_daily(now=now)
    assert api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/restore", {}, format="json").status_code == 410


@pytest.mark.django_db(transaction=True)
def test_p08_checker_gate_across_features(seeded_templates: int) -> None:
    checks.register_hooks()
    publishing.clear_gates()
    publishing.register_gate(checks.publish_gate)
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id="p08pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    s_soft = good_spec("marketplace")
    s_soft["branding"]["colors"]["text"] = "#777777"
    s_soft["branding"]["colors"]["background"] = "#888888"
    versions.create(poc, s_soft, EditSource.AI_GENERATE, None, owner)

    c = api_for(owner)
    assert (
        error_code(c.post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json"))
        == "soft_failures_unacknowledged"
    )
    with mock.patch.object(tasks.push_snapshot, "delay"):
        assert (
            c.post(
                f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {"acknowledge_soft_failures": True}, format="json"
            ).status_code
            == 200
        )


@pytest.mark.django_db(transaction=True)
def test_p09_upgrade_tier_lifecycle(seeded_templates: int) -> None:
    owner, startup = make_startup()
    admin = make_user(role=Role.ADMIN)
    poc = PocSite.objects.create(
        startup=startup, poc_id="p09pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    fake = containers.get_provider()
    fake.reset()

    assert api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json").status_code == 403
    with mock.patch.object(upgrades, "is_flag_enabled", return_value=True):
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        up = PocUpgrade.objects.get(pk=r.data["id"])
        with mock.patch.object(
            upgrades, "_enqueue_build_job", side_effect=lambda u, a: upgrades.run_build_job(str(u.pk))
        ):
            poc_pkg.decide_upgrade(up, "approve", admin, "Ok")
        poc.refresh_from_db()
        assert poc.tier == PocTier.UPGRADE

        poc_pkg.takedown(poc, admin, "Stop")
        poc.refresh_from_db()
        assert poc.tier == PocTier.DEFAULT


@pytest.mark.django_db(transaction=True)
def test_p10_runtime_independence_without_db_connection(seeded_templates: int, runtime_url: str) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id="p10pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    publishing.clear_gates()

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")

    # Even if Core DB queries are blocked, runtime serves /health and /api/{poc_id}/spec from S3+Redis
    with mock.patch.object(connections["default"], "cursor", side_effect=RuntimeError("DB down")):
        assert httpx.get(f"{runtime_url}/health").status_code == 200
        assert httpx.get(f"{runtime_url}/api/{poc.poc_id}/spec").status_code == 200


@pytest.mark.django_db
def test_p11_notifications_and_pii_audit_hygiene(seeded_templates: int) -> None:
    owner, startup = make_startup()
    admin = make_user(role=Role.ADMIN)
    poc = PocSite.objects.create(
        startup=startup, poc_id="p11pipe000", status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)

    secret = "SECRET_CHAT_INSTR_P11"
    api_for(owner).post(
        f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": secret, "base_version": 1}, format="json"
    )
    poc_pkg.takedown(poc, admin, "Policy")

    for row in AuditLog.objects.filter(action__startswith="poc."):
        assert_no_pii(row.data)
        assert secret not in json.dumps(row.data)
    for ev in OutboxEvent.objects.filter(type__startswith="poc."):
        assert secret not in json.dumps(ev.payload)
    assert OutboxEvent.objects.filter(type="notification.requested", payload__event_type="poc.taken_down").exists()


@pytest.mark.django_db
def test_p12_openapi_schema_lists_all_poc_endpoints() -> None:

    user = make_founder()
    r = api_for(user).get("/api/v1/schema?format=json")
    assert r.status_code == 200
    paths = r.data["paths"]
    for expected in [
        "/api/v1/startups/{startup_id}/poc",
        "/api/v1/startups/{startup_id}/members",
        "/api/v1/pocs/{poc_id}/versions",
        "/api/v1/pocs/{poc_id}/undo",
        "/api/v1/pocs/{poc_id}/edits/visual",
        "/api/v1/pocs/{poc_id}/edits/chat",
        "/api/v1/pocs/{poc_id}/preview-link",
        "/api/v1/pocs/{poc_id}/versions/{v}/publish",
        "/api/v1/pocs/{poc_id}/live",
        "/api/v1/pocs/{poc_id}/restore",
        "/api/v1/pocs/{poc_id}/check",
        "/api/v1/pocs/{poc_id}/upgrade",
        "/api/v1/pocs/{poc_id}/upgrade/renew",
    ]:
        assert expected in paths, expected
