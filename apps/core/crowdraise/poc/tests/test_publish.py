# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F10 publish, rollback-publish, roles, snapshot retry, assets, and gates tests (POC-T68..T74)."""

from __future__ import annotations

import copy
import json
from unittest import mock

import pytest

from crowdraise.audit.models import AuditLog
from crowdraise.events.models import OutboxEvent
from crowdraise.files import s3
from crowdraise.files.models import Document
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.poc import members, publishing, tasks, versions
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


def _setup(seeded_templates: int):
    owner, startup = make_startup()
    editor = make_founder()
    outsider = make_founder()
    members.ensure_owner(startup)
    members.invite_member(owner, startup.pk, editor.email)
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    v1 = versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    return owner, editor, outsider, startup, poc, v1


@pytest.mark.django_db(transaction=True)
def test_poc_t68_publish_v1_as_owner_writes_s3_refreshes_runtime_and_notifies(seeded_templates: int) -> None:
    owner, _, _, startup, poc, _ = _setup(seeded_templates)
    publishing.clear_gates()
    rt = providers.get("poc_runtime")
    rt.calls.clear()

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
    assert r.status_code == 200 and r.data["live_version"] == 1
    assert r.data["public_url"] == poc.public_url

    poc.refresh_from_db()
    startup.refresh_from_db()
    assert poc.status == PocSiteStatus.LIVE and startup.live_demo_url == poc.public_url
    raw = s3.open_stream(publishing.snapshot_s3_key(poc.poc_id)).read()
    snap = json.loads(raw.decode("utf-8"))
    assert snap["version"] == 1 and snap["poc_id"] == poc.poc_id
    assert poc.poc_id in rt.calls
    assert AuditLog.objects.filter(action="poc.published", target_id=poc.pk).exists()
    assert OutboxEvent.objects.filter(type="poc.live", payload__poc_id=poc.poc_id).exists()
    assert OutboxEvent.objects.filter(
        type="notification.requested", payload__event_type="poc.live", payload__user_id=str(owner.id)
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_poc_t69_publish_older_version_creates_rollback_and_republish_is_idempotent(seeded_templates: int) -> None:
    owner, _, _, _, poc, v1 = _setup(seeded_templates)
    publishing.clear_gates()
    s2 = good_spec("marketplace")
    s2["branding"]["tagline"] = "v2"
    v2 = versions.create(poc, s2, EditSource.VISUAL, v1, owner)

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/{v2.version}/publish", {}, format="json")
        r_old = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
        assert r_old.status_code == 200 and r_old.data["live_version"] == 3
        assert versions.get(poc, 3).edit_source == EditSource.ROLLBACK

        count_before = OutboxEvent.objects.filter(type="poc.live", payload__poc_id=poc.poc_id).count()
        r_idem = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/3/publish", {}, format="json")
        assert r_idem.status_code == 200 and r_idem.data["live_version"] == 3
        assert OutboxEvent.objects.filter(type="poc.live", payload__poc_id=poc.poc_id).count() == count_before


@pytest.mark.django_db
def test_poc_t70_roles_and_non_publishable_statuses(seeded_templates: int) -> None:
    owner, editor, outsider, _, poc, _ = _setup(seeded_templates)
    publishing.clear_gates()

    for meth, path in [
        ("post", f"/api/v1/pocs/{poc.poc_id}/versions/1/publish"),
        ("delete", f"/api/v1/pocs/{poc.poc_id}/live"),
        ("post", f"/api/v1/pocs/{poc.poc_id}/restore"),
    ]:
        r_ed = getattr(api_for(editor), meth)(path, {}, format="json")
        assert r_ed.status_code == 403 and error_code(r_ed) == "forbidden_role"
        r_out = getattr(api_for(outsider), meth)(path, {}, format="json")
        assert r_out.status_code == 404 and error_code(r_out) == "not_found"

    for st in (PocSiteStatus.GENERATING, PocSiteStatus.EXPIRED):
        poc.status = st
        poc.save(update_fields=["status"])
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
        assert r.status_code == 409 and error_code(r) == "poc_not_publishable"


@pytest.mark.django_db(transaction=True)
def test_poc_t71_snapshot_push_failure_keeps_pending_and_clears_on_recovery(seeded_templates: int) -> None:
    owner, _, _, _, poc, _ = _setup(seeded_templates)
    publishing.clear_gates()

    with mock.patch.object(tasks.push_snapshot, "delay"):
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
    assert r.status_code == 200
    poc.refresh_from_db()
    assert poc.snapshot_pending is True

    # Recover by running push_snapshot directly
    assert publishing.push_snapshot(poc.poc_id) is True
    poc.refresh_from_db()
    assert poc.snapshot_pending is False


@pytest.mark.django_db(transaction=True)
def test_poc_t71b_retry_sweep_requeues_stale_pending_snapshots(seeded_templates: int) -> None:
    from datetime import timedelta

    from django.utils import timezone

    owner, _, _, _, poc, _ = _setup(seeded_templates)
    publishing.clear_gates()
    with mock.patch.object(tasks.push_snapshot, "delay"):
        api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
    # Fresh pending pushes are left to the normal Celery retries.
    with mock.patch.object(tasks.push_snapshot, "delay") as delay:
        assert publishing.retry_pending_snapshots() == 0
        delay.assert_not_called()
    PocSite.objects.filter(pk=poc.pk).update(updated_at=timezone.now() - timedelta(minutes=10))
    with mock.patch.object(tasks.push_snapshot, "delay") as delay:
        assert publishing.retry_pending_snapshots() == 1
        delay.assert_called_once_with(poc.poc_id)


@pytest.mark.django_db(transaction=True)
def test_poc_t72_unpublish_removes_snapshot_and_repeat_returns_409(seeded_templates: int) -> None:
    owner, _, _, startup, poc, _ = _setup(seeded_templates)
    publishing.clear_gates()

    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
    assert s3.head_size(publishing.snapshot_s3_key(poc.poc_id)) is not None

    r1 = api_for(owner).delete(f"/api/v1/pocs/{poc.poc_id}/live")
    assert r1.status_code == 200 and r1.data["status"] == "unpublished"
    startup.refresh_from_db()
    assert startup.live_demo_url is None
    assert s3.head_size(publishing.snapshot_s3_key(poc.poc_id)) is None

    r2 = api_for(owner).delete(f"/api/v1/pocs/{poc.poc_id}/live")
    assert r2.status_code == 409 and error_code(r2) == "not_live"


@pytest.mark.django_db(transaction=True)
def test_poc_t73_assets_at_publish_copies_clean_png_and_rejects_bad(seeded_templates: int) -> None:
    owner, _, _, _, poc, v1 = _setup(seeded_templates)
    publishing.clear_gates()

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    clean_doc = Document.objects.create(
        owner=owner,
        kind=Document.Kind.OTHER,
        filename="logo.png",
        s3_key=f"test/pub-{poc.poc_id}.png",
        declared_mime="image/png",
        mime="image/png",
        size=len(png),
        upload_status=Document.UploadStatus.UPLOADED,
        scan_status=Document.ScanStatus.CLEAN,
    )
    s3.put(clean_doc.s3_key, png, "image/png")

    bad_doc = Document.objects.create(
        owner=owner,
        kind=Document.Kind.OTHER,
        filename="doc.pdf",
        s3_key=f"test/pub-{poc.poc_id}.pdf",
        declared_mime="application/pdf",
        mime="application/pdf",
        size=10,
        upload_status=Document.UploadStatus.UPLOADED,
        scan_status=Document.ScanStatus.CLEAN,
    )
    s_bad = copy.deepcopy(v1.spec)
    s_bad["branding"]["logo"] = {"kind": "image", "ref": f"file:{bad_doc.id}"}
    v2 = versions.create(poc, s_bad, EditSource.VISUAL, v1, owner)
    r_bad = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/2/publish", {}, format="json")
    assert r_bad.status_code == 422 and error_code(r_bad) == "asset_unavailable"

    s_good = copy.deepcopy(v1.spec)
    s_good["branding"]["logo"] = {"kind": "image", "ref": f"file:{clean_doc.id}"}
    versions.create(poc, s_good, EditSource.VISUAL, v2, owner)
    with mock.patch.object(tasks.push_snapshot, "delay", side_effect=lambda pid: publishing.push_snapshot(pid)):
        r_good = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/3/publish", {}, format="json")
    assert r_good.status_code == 200
    assert s3.head_size(publishing.asset_s3_key(poc.poc_id, str(clean_doc.id))) == len(png)


@pytest.mark.django_db
def test_poc_t74_gates_run_in_order_and_block_on_raise(seeded_templates: int) -> None:
    owner, _, _, _, poc, _ = _setup(seeded_templates)
    publishing.clear_gates()
    order: list[str] = []

    def g1(p, v, ack):
        order.append("g1")

    def g2(p, v, ack):
        order.append("g2")
        raise DomainError("poc_check_failed", "Blocked", 409)

    publishing.register_gate(g1)
    publishing.register_gate(g2)
    try:
        r = api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/versions/1/publish", {}, format="json")
        assert r.status_code == 409 and error_code(r) == "poc_check_failed"
        assert order == ["g1", "g2"]
        poc.refresh_from_db()
        assert poc.status == PocSiteStatus.DRAFT
    finally:
        publishing.clear_gates()
