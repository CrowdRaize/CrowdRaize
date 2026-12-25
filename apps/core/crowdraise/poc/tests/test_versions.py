# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F05 versions, concurrency, undo, pagination, and checker hook tests (POC-T29..T33)."""

from __future__ import annotations

import concurrent.futures
import copy

import pytest
from django.db import close_old_connections

from crowdraise.platform.errors import DomainError
from crowdraise.poc import versions
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, PocSpecVersion, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


@pytest.mark.django_db(transaction=True)
def test_poc_t29_concurrent_versions_create_consecutive_numbers(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    spec = good_spec("marketplace")
    versions.create(poc, spec, EditSource.AI_GENERATE, None, owner)

    def _worker(idx: int) -> int:
        close_old_connections()
        s = copy.deepcopy(spec)
        s["branding"]["tagline"] = f"Concurrent {idx}"
        v = versions.create(poc, s, EditSource.VISUAL, None, owner)
        return v.version

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        nums = sorted(pool.map(_worker, range(20)))

    assert nums == list(range(2, 22))
    assert PocSpecVersion.objects.filter(poc=poc).count() == 21


@pytest.mark.django_db
def test_poc_t30_invalid_spec_into_versions_create_raises_and_creates_nothing(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    bad = good_spec("marketplace")
    bad["pages"][0]["title"] = "<script>alert(1)</script>"

    with pytest.raises(DomainError) as exc:
        versions.create(poc, bad, EditSource.VISUAL, None, owner)
    assert exc.value.code == "poc_spec_invalid"
    assert PocSpecVersion.objects.filter(poc=poc).count() == 0


@pytest.mark.django_db
def test_poc_t31_undo_twice_and_undo_at_v1(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    s1 = good_spec("marketplace")
    s1["branding"]["tagline"] = "Tagline v1"
    v1 = versions.create(poc, s1, EditSource.AI_GENERATE, None, owner)

    c = api_for(owner)
    r0 = c.post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json")
    assert r0.status_code == 409 and error_code(r0) == "nothing_to_undo"

    s2 = copy.deepcopy(s1)
    s2["branding"]["tagline"] = "Tagline v2"
    versions.create(poc, s2, EditSource.VISUAL, v1, owner)

    r3 = c.post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json")
    assert r3.status_code == 201 and r3.data["version"] == 3
    assert r3.data["parent_version"] == 2
    assert r3.data["spec"]["branding"]["tagline"] == "Tagline v1"

    r4 = c.post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json")
    assert r4.status_code == 201 and r4.data["version"] == 4
    assert r4.data["spec"]["branding"]["tagline"] == "Tagline v2"


@pytest.mark.django_db
def test_poc_t32_list_and_get_versions_pagination_and_outsider_404(seeded_templates: int) -> None:
    owner, startup = make_startup()
    outsider = make_founder()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    spec = good_spec("marketplace")
    prev = None
    for i in range(5):
        s = copy.deepcopy(spec)
        s["branding"]["tagline"] = f"v{i + 1}"
        prev = versions.create(poc, s, EditSource.VISUAL, prev, owner)

    c_own = api_for(owner)
    r_p1 = c_own.get(f"/api/v1/pocs/{poc.poc_id}/versions?limit=2")
    assert r_p1.status_code == 200
    assert [row["version"] for row in r_p1.data["results"]] == [5, 4]
    assert "spec" not in r_p1.data["results"][0]
    assert r_p1.data["next_cursor"]

    r_det = c_own.get(f"/api/v1/pocs/{poc.poc_id}/versions/2")
    assert r_det.status_code == 200 and r_det.data["spec"]["branding"]["tagline"] == "v2"

    c_out = api_for(outsider)
    r_out = c_out.get(f"/api/v1/pocs/{poc.poc_id}/versions")
    r_unk = c_out.get("/api/v1/pocs/zzzzzzzzzz/versions")
    assert r_out.status_code == 404 and r_unk.status_code == 404
    assert error_code(r_out) == error_code(r_unk) == "not_found"


@pytest.mark.django_db
def test_poc_t33_checker_hook_stores_report_and_crash_does_not_block(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    spec = good_spec("marketplace")

    versions.clear_checkers()
    versions.register_checker(lambda s, p: {"status": "pass", "checks": []})
    try:
        v1 = versions.create(poc, spec, EditSource.AI_GENERATE, None, owner)
        assert v1.check_report == {"status": "pass", "checks": []}

        versions.clear_checkers()

        def _boom(s, p):
            raise RuntimeError("boom")

        versions.register_checker(_boom)
        v2 = versions.create(poc, spec, EditSource.VISUAL, v1, owner)
        assert v2.version == 2 and v2.check_report is None
    finally:
        versions.clear_checkers()
