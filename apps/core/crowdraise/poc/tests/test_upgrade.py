# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F12 upgrade tier behind UPGRADE_TIER_ENABLED flag tests (POC-T79..T85)."""

from __future__ import annotations

from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from crowdraise import poc as poc_pkg
from crowdraise.accounts.models import Role
from crowdraise.events.models import OutboxEvent
from crowdraise.files import s3
from crowdraise.platform.errors import DomainError
from crowdraise.poc import containers, members, quotas, upgrades, versions
from crowdraise.poc.models import (
    EditSource,
    PocSite,
    PocSiteStatus,
    PocTier,
    PocUpgrade,
    UpgradeStatus,
    generate_poc_id,
)
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup, make_user
from crowdraise.startups.models import Startup


def _setup(seeded_templates: int):
    owner, startup = make_startup()
    admin = make_user(role=Role.ADMIN)
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    return owner, admin, startup, poc


@pytest.mark.django_db
def test_poc_t79_flag_off_refuses_everything(seeded_templates: int) -> None:
    owner, admin, _, poc = _setup(seeded_templates)
    c = api_for(owner)
    for meth, path in [("post", ""), ("get", ""), ("delete", ""), ("post", "/renew")]:
        r = getattr(c, meth)(f"/api/v1/pocs/{poc.poc_id}/upgrade{path}", {}, format="json")
        assert r.status_code == 403 and error_code(r) == "feature_disabled"

    up = PocUpgrade.objects.create(
        poc=poc, requested_by=owner, base_version=1, gate="admin_approval", status=UpgradeStatus.REQUESTED
    )
    with pytest.raises(DomainError) as exc:
        poc_pkg.decide_upgrade(up, "approve", admin, "ok")
    assert exc.value.code == "feature_disabled"
    assert upgrades.scale_idle_upgrades() == 0
    assert upgrades.expire_upgrades() == 0


@pytest.mark.django_db
def test_poc_t80_request_rules_owner_active_quota_and_non_upgradable(seeded_templates: int) -> None:
    owner, _, startup, poc = _setup(seeded_templates)
    editor = make_founder()

    members.ensure_owner(startup)
    members.invite_member(owner, startup.pk, editor.email)

    with mock.patch.object(upgrades, "is_flag_enabled", return_value=True):
        assert (
            error_code(api_for(editor).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json"))
            == "forbidden_role"
        )

        poc.status = PocSiteStatus.TAKEN_DOWN
        poc.save(update_fields=["status"])
        assert (
            error_code(api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json"))
            == "poc_not_upgradable"
        )
        poc.status = PocSiteStatus.DRAFT
        poc.save(update_fields=["status"])

        r1 = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        assert r1.status_code == 201 and r1.data["status"] == "requested"
        r2 = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        assert r2.status_code == 409 and error_code(r2) == "upgrade_already_active"

        # 3 per user per month across startups -> 4th fails 429
        for i in range(2):
            s_extra = Startup.objects.create(
                owner=owner, name=f"Upgrade Extra Startup {i}", slug=f"up-ex-{i}", industry="marketplace", stage="mvp"
            )
            members.ensure_owner(s_extra)
            p_extra = PocSite.objects.create(
                startup=s_extra, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
            )
            versions.create(p_extra, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
            assert api_for(owner).post(f"/api/v1/pocs/{p_extra.poc_id}/upgrade", {}, format="json").status_code == 201

        s4 = Startup.objects.create(
            owner=owner, name="Upgrade Extra Startup 4", slug="up-ex-4", industry="marketplace", stage="mvp"
        )
        members.ensure_owner(s4)
        p4 = PocSite.objects.create(
            startup=s4, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
        )
        versions.create(p4, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
        r4 = api_for(owner).post(f"/api/v1/pocs/{p4.poc_id}/upgrade", {}, format="json")
        assert r4.status_code == 429 and error_code(r4) == "upgrade_quota_exceeded"
        assert "resets_at" in r4.data["error"]["details"]


@pytest.mark.django_db
def test_poc_t81_admin_gate_approve_reject_and_illegal_transition(seeded_templates: int) -> None:
    owner, admin, _, poc = _setup(seeded_templates)
    containers.get_provider().reset()

    with mock.patch.object(upgrades, "is_flag_enabled", return_value=True):
        r1 = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        up = PocUpgrade.objects.get(pk=r1.data["id"])
        assert up in list(poc_pkg.list_upgrade_requests())

        with pytest.raises(DomainError) as exc_role:
            poc_pkg.decide_upgrade(up, "approve", owner, "no")
        assert exc_role.value.code == "forbidden_role"

        poc_pkg.decide_upgrade(up, "reject", admin, "Not now")
        up.refresh_from_db()
        assert up.status == UpgradeStatus.REJECTED
        assert OutboxEvent.objects.filter(type="poc.upgrade_rejected", payload__upgrade_id=str(up.pk)).exists()

        with pytest.raises(DomainError) as exc_ill:
            poc_pkg.decide_upgrade(up, "approve", admin, "too late")
        assert exc_ill.value.code == "illegal_transition"

        r2 = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        up2 = PocUpgrade.objects.get(pk=r2.data["id"])
        with mock.patch.object(
            upgrades, "_enqueue_build_job", side_effect=lambda u, a: upgrades.run_build_job(str(u.pk))
        ):
            poc_pkg.decide_upgrade(up2, "approve", admin, "Approved")
        up2.refresh_from_db()
        poc.refresh_from_db()
        assert up2.status == UpgradeStatus.RUNNING and poc.tier == PocTier.UPGRADE
        assert OutboxEvent.objects.filter(type="poc.upgrade_approved", payload__upgrade_id=str(up2.pk)).exists()
        assert OutboxEvent.objects.filter(type="poc.upgrade_started", payload__upgrade_id=str(up2.pk)).exists()


@pytest.mark.django_db
def test_poc_t82_provider_isolation_arguments(seeded_templates: int) -> None:
    owner, admin, _, poc = _setup(seeded_templates)
    fake = containers.get_provider()
    fake.reset()

    with mock.patch.object(upgrades, "is_flag_enabled", return_value=True):
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        up = PocUpgrade.objects.get(pk=r.data["id"])
        with mock.patch.object(
            upgrades, "_enqueue_build_job", side_effect=lambda u, a: upgrades.run_build_job(str(u.pk))
        ):
            poc_pkg.decide_upgrade(up, "approve", admin, "go")

    run_call = next(c for c in fake.calls if c["op"] == "run")
    assert (
        run_call["cpu"] == 0.5
        and run_call["memory_mb"] == 512
        and run_call["env"] == {}
        and run_call["network"] == "none"
    )


@pytest.mark.django_db
def test_poc_t83_scanner_blocks_bad_bundles_and_missing_bandit(seeded_templates: int) -> None:
    owner, admin, _, poc = _setup(seeded_templates)
    fake = containers.get_provider()
    fake.reset()

    from crowdraise.platform import ai_client

    bad_bundles = [
        {"files": [{"path": "main.py", "content": "import subprocess\n"}], "start_command": ["uvicorn", "main:app"]},
        {"files": [{"path": "../evil.py", "content": "x=1\n"}], "start_command": ["uvicorn", "main:app"]},
        {"files": [{"path": f"f{i}.txt", "content": "x"} for i in range(41)], "start_command": ["uvicorn", "main:app"]},
        {"files": [{"path": "big.txt", "content": "x" * (301 * 1024)}], "start_command": ["uvicorn", "main:app"]},
        {
            "files": [{"path": "main.py", "content": "import os\nx = os.environ\n"}],
            "start_command": ["uvicorn", "main:app"],
        },
        {
            "files": [{"path": "main.py", "content": "import pickle\npickle.loads(b'')\n"}],
            "start_command": ["uvicorn", "main:app"],
        },
    ]
    with mock.patch.object(upgrades, "is_flag_enabled", return_value=True):
        for idx, bundle in enumerate(bad_bundles):
            up = PocUpgrade.objects.create(
                poc=poc, requested_by=owner, base_version=1, gate="admin_approval", status=UpgradeStatus.APPROVED
            )
            with mock.patch.dict(
                ai_client.FAKE_STRUCTURED_DEFAULTS, {"poc_upgrade_codegen": lambda req, _b=bundle: _b}
            ):
                res = upgrades.run_build_job(str(up.pk))
            assert res["status"] == UpgradeStatus.FAILED and res["failure"]["code"] == "scan_failed", (idx, res)

        up_nobin = PocUpgrade.objects.create(
            poc=poc, requested_by=owner, base_version=1, gate="admin_approval", status=UpgradeStatus.APPROVED
        )
        with mock.patch.object(upgrades, "_find_bandit_bin", return_value=None):
            res2 = upgrades.run_build_job(str(up_nobin.pk))
        assert res2["status"] == UpgradeStatus.FAILED and res2["failure"]["code"] == "scanner_unavailable"
        assert [c for c in fake.calls if c["op"] == "build"] == []


@pytest.mark.django_db
def test_poc_t84_idle_scale_renew_and_expiry_lifecycle(seeded_templates: int) -> None:
    owner, admin, _, poc = _setup(seeded_templates)
    fake = containers.get_provider()
    fake.reset()

    with mock.patch.object(upgrades, "is_flag_enabled", return_value=True):
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        up = PocUpgrade.objects.get(pk=r.data["id"])
        with mock.patch.object(
            upgrades, "_enqueue_build_job", side_effect=lambda u, a: upgrades.run_build_job(str(u.pk))
        ):
            poc_pkg.decide_upgrade(up, "approve", admin, "ok")
        up.refresh_from_db()

        fake.mark_request(up.container_ref, at=timezone.now() - timedelta(minutes=16))
        assert upgrades.scale_idle_upgrades() == 1
        up.refresh_from_db()
        assert up.status == UpgradeStatus.SCALED_TO_ZERO

        fake.mark_request(up.container_ref, at=timezone.now())
        assert upgrades.scale_idle_upgrades() == 1
        up.refresh_from_db()
        assert up.status == UpgradeStatus.RUNNING

        r_ren = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade/renew", {}, format="json")
        assert r_ren.status_code == 200 and r_ren.data["renewed"] is True
        assert (
            error_code(api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade/renew", {}, format="json"))
            == "already_renewed"
        )

        PocUpgrade.objects.filter(pk=up.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        assert upgrades.expire_upgrades() == 1
        up.refresh_from_db()
        poc.refresh_from_db()
        assert up.status == UpgradeStatus.EXPIRED and poc.tier == PocTier.DEFAULT
        assert s3.head_size(upgrades.upgrade_s3_key(poc.poc_id)) is None
        assert OutboxEvent.objects.filter(type="poc.upgrade_expired", payload__upgrade_id=str(up.pk)).exists()


@pytest.mark.django_db
def test_poc_t85_credit_gate_auto_approves_when_charging_on(seeded_templates: int) -> None:
    owner, _, _, poc = _setup(seeded_templates)
    spent = []
    poc_pkg.register_credit_spender(lambda u, *, kind, ref: spent.append((u.id, kind, ref)) or "cred-ref-1")
    orig_get = upgrades.platform_settings.get

    def _mock_setting(key: str):
        if key in ("UPGRADE_TIER_ENABLED", "CHARGING_ENABLED"):
            return True
        return orig_get(key)

    try:
        with (
            mock.patch.object(upgrades.platform_settings, "get", side_effect=_mock_setting),
            mock.patch.object(
                upgrades, "_enqueue_build_job", side_effect=lambda u, a: upgrades.run_build_job(str(u.pk))
            ),
        ):
            r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/upgrade", {}, format="json")
        assert r.status_code == 201 and r.data["gate"] == "credit" and r.data["status"] == "approved"
        assert spent == [(owner.id, "poc_upgrade", poc.id)]
    finally:
        quotas.clear_credit_spender()
