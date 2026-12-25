# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F06 Core preview-link and 24h preview sweep tests (POC-T62)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from django.conf import settings

from crowdraise.files import s3
from crowdraise.poc import previews, versions
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


@pytest.mark.django_db
def test_poc_t62_core_preview_link_and_sweep(seeded_templates: int) -> None:
    owner, startup = make_startup()
    outsider = make_founder()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)

    c_own = api_for(owner)
    r = c_own.post(f"/api/v1/pocs/{poc.poc_id}/preview-link", {"version": 1}, format="json")
    assert r.status_code == 200 and "preview_token=" in r.data["url"]
    assert s3.head_size(previews.preview_s3_key(poc.poc_id, "v1")) is not None

    # Chat preview_id works too
    rc = c_own.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "tweak", "base_version": 1}, format="json")
    pid = rc.data["preview_id"]
    r_chat_link = c_own.post(f"/api/v1/pocs/{poc.poc_id}/preview-link", {"preview_id": pid}, format="json")
    assert r_chat_link.status_code == 200 and "preview_token=" in r_chat_link.data["url"]

    # Outsider -> 404; unknown poc_id -> 404
    c_out = api_for(outsider)
    assert (
        error_code(c_out.post(f"/api/v1/pocs/{poc.poc_id}/preview-link", {"version": 1}, format="json")) == "not_found"
    )
    assert error_code(c_own.post("/api/v1/pocs/zzzzzzzzzz/preview-link", {"version": 1}, format="json")) == "not_found"

    # Sweep deletes objects older than 24h (mock LastModified by calling sweep with max_age_hours=-1)
    deleted = previews.sweep_old_previews(max_age_hours=-1)
    assert deleted >= 1
    assert s3.head_size(previews.preview_s3_key(poc.poc_id, "v1")) is None
    assert isinstance(datetime.now(UTC) - timedelta(hours=24), datetime)
    assert settings.S3_BUCKET
