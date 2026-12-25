# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F08 visual edits tests (POC-T34..T39)."""

from __future__ import annotations

import concurrent.futures

import pytest
from django.db import close_old_connections

from crowdraise.files.models import Document
from crowdraise.poc import members, versions
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


def _setup_poc(seeded_templates: int):
    owner, startup = make_startup()
    editor = make_founder()
    outsider = make_founder()
    members.ensure_owner(startup)
    members.invite_member(owner, startup.pk, editor.email)
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    return owner, editor, outsider, startup, poc


@pytest.mark.django_db
def test_poc_t34_allowed_visual_patches_succeed_with_zero_ai_calls(seeded_templates: int, fake_llm) -> None:
    _, editor, _, _, poc = _setup_poc(seeded_templates)
    calls_before = len(fake_llm.calls)
    c = api_for(editor)
    r = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {
            "base_version": 1,
            "patch": [
                {"op": "replace", "path": "/branding/colors/primary", "value": "#0F172A"},
                {"op": "replace", "path": "/pages/0/title", "value": "Updated Home"},
                {"op": "replace", "path": "/pages/1/nav/show", "value": False},
                {"op": "move", "from": "/pages/1", "path": "/pages/2"},
                {"op": "replace", "path": "/sample_data/listing/0/title", "value": "Edited Item"},
            ],
        },
        format="json",
    )
    assert r.status_code == 201, r.data
    assert r.data["edit_source"] == "visual"
    assert len(fake_llm.calls) == calls_before


@pytest.mark.django_db
def test_poc_t35_disallowed_paths_ops_and_min_records_rejected(seeded_templates: int) -> None:
    _, editor, _, _, poc = _setup_poc(seeded_templates)
    c = api_for(editor)

    for bad_op in (
        [{"op": "replace", "path": "/flows/0/label", "value": "hack"}],
        [{"op": "replace", "path": "/template", "value": "generic"}],
        [{"op": "replace", "path": "/entities/0/key", "value": "other"}],
        [
            {
                "op": "add",
                "path": "/pages/-",
                "value": {"key": "x", "title": "X", "type": "hidden", "blocks": [], "nav": {"show": False, "order": 9}},
            }
        ],
        [{"op": "copy", "from": "/pages/0", "path": "/pages/1"}],
    ):
        r = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/visual", {"base_version": 1, "patch": bad_op}, format="json")
        assert r.status_code == 422 and error_code(r) == "path_not_allowed", (bad_op, r.data)

    # Remove below min_records (marketplace listing min_records = 8)
    r_min = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": [{"op": "remove", "path": "/sample_data/listing/0"} for _ in range(3)]},
        format="json",
    )
    assert r_min.status_code == 422 and error_code(r_min) == "path_not_allowed"
    assert r_min.data["error"]["details"]["reason"] == "below_min_records"
    assert versions.latest(poc).version == 1


@pytest.mark.django_db
def test_poc_t36_unsafe_text_malformed_patch_and_oversize(seeded_templates: int) -> None:
    _, editor, _, _, poc = _setup_poc(seeded_templates)
    c = api_for(editor)

    r_xss = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {
            "base_version": 1,
            "patch": [{"op": "replace", "path": "/pages/0/title", "value": "<script>alert(1)</script>"}],
        },
        format="json",
    )
    assert r_xss.status_code == 422 and error_code(r_xss) == "poc_spec_invalid"
    assert any(e["code"].startswith("safety_") for e in r_xss.data["error"]["details"]["errors"])

    r_bad = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": [{"op": "replace", "path": "/pages/999/title", "value": "No"}]},
        format="json",
    )
    assert r_bad.status_code == 422 and error_code(r_bad) == "patch_invalid"

    too_many = [{"op": "replace", "path": "/branding/tagline", "value": f"v{i}"} for i in range(201)]
    r_201 = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": too_many},
        format="json",
    )
    assert r_201.status_code == 400 and error_code(r_201) == "validation_error"


@pytest.mark.django_db(transaction=True)
def test_poc_t37_stale_base_and_concurrent_edits(seeded_templates: int) -> None:
    _, editor, _, _, poc = _setup_poc(seeded_templates)

    def _edit(i: int) -> int:
        close_old_connections()
        c = api_for(editor)
        r = c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/visual",
            {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": f"Race {i}"}]},
            format="json",
        )
        return r.status_code

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(_edit, [1, 2]))
    assert codes == [201, 409]

    r_stale = api_for(editor).post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "Stale"}]},
        format="json",
    )
    assert r_stale.status_code == 409 and error_code(r_stale) == "stale_base_version"
    assert r_stale.data["error"]["details"]["latest_version"] == 2


@pytest.mark.django_db
def test_poc_t38_logo_file_ref_ownership_and_cleanliness(seeded_templates: int) -> None:
    _, editor, outsider, _, poc = _setup_poc(seeded_templates)
    c = api_for(editor)

    other_doc = Document.objects.create(
        owner=outsider,
        kind=Document.Kind.OTHER,
        filename="o.png",
        s3_key="t/o.png",
        declared_mime="image/png",
        mime="image/png",
        size=100,
        upload_status=Document.UploadStatus.UPLOADED,
        scan_status=Document.ScanStatus.CLEAN,
    )
    pending_doc = Document.objects.create(
        owner=editor,
        kind=Document.Kind.OTHER,
        filename="p.png",
        s3_key="t/p.png",
        declared_mime="image/png",
        mime="image/png",
        size=100,
        upload_status=Document.UploadStatus.UPLOADED,
        scan_status=Document.ScanStatus.PENDING,
    )
    clean_doc = Document.objects.create(
        owner=editor,
        kind=Document.Kind.OTHER,
        filename="c.png",
        s3_key="t/c.png",
        declared_mime="image/png",
        mime="image/png",
        size=100,
        upload_status=Document.UploadStatus.UPLOADED,
        scan_status=Document.ScanStatus.CLEAN,
    )

    r1 = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {
            "base_version": 1,
            "patch": [
                {"op": "replace", "path": "/branding/logo", "value": {"kind": "image", "ref": f"file:{other_doc.id}"}}
            ],
        },
        format="json",
    )
    assert r1.status_code == 422 and error_code(r1) == "file_not_allowed"

    r2 = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {
            "base_version": 1,
            "patch": [
                {"op": "replace", "path": "/branding/logo", "value": {"kind": "image", "ref": f"file:{pending_doc.id}"}}
            ],
        },
        format="json",
    )
    assert r2.status_code == 409 and error_code(r2) == "file_not_ready"

    r3 = c.post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {
            "base_version": 1,
            "patch": [
                {"op": "replace", "path": "/branding/logo", "value": {"kind": "image", "ref": f"file:{clean_doc.id}"}}
            ],
        },
        format="json",
    )
    assert r3.status_code == 201


@pytest.mark.django_db
def test_poc_t39_permissions_and_non_editable_statuses(seeded_templates: int) -> None:
    _, editor, outsider, _, poc = _setup_poc(seeded_templates)
    assert (
        api_for(outsider)
        .post(
            f"/api/v1/pocs/{poc.poc_id}/edits/visual",
            {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "X"}]},
            format="json",
        )
        .status_code
        == 404
    )

    for st in (PocSiteStatus.GENERATING, PocSiteStatus.TAKEN_DOWN, PocSiteStatus.EXPIRED):
        poc.status = st
        poc.save(update_fields=["status"])
        r = api_for(editor).post(
            f"/api/v1/pocs/{poc.poc_id}/edits/visual",
            {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "X"}]},
            format="json",
        )
        assert r.status_code == 409 and error_code(r) == "poc_not_editable"
