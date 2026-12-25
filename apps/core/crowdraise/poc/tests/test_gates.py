# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F15 publish gates, check endpoints, set_check_report, and examples review tests (POC-T93..T96)."""

from __future__ import annotations

import copy
import json
from io import StringIO
from pathlib import Path
from unittest import mock

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from crowdraise.audit.models import AuditLog
from crowdraise.poc import checks, publishing, tasks, versions
from crowdraise.poc.models import EditSource, PocSite, PocSiteStatus, PocSpecVersion, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


@pytest.mark.django_db(transaction=True)
def test_poc_t93_publish_gate_hard_soft_ack_and_null_recompute(seeded_templates: int) -> None:
    publishing.clear_gates()
    versions.clear_checkers()
    checks.register_hooks()
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    base = good_spec("marketplace")
    v1 = versions.create(poc, base, EditSource.AI_GENERATE, None, owner)

    hard = copy.deepcopy(base)
    hard["sample_data"]["listing"] = hard["sample_data"]["listing"][:2]
    for o in hard["sample_data"]["order"]:
        o["listing_ref"] = hard["sample_data"]["listing"][0]["id"]
    v2 = versions.create(poc, hard, EditSource.VISUAL, v1, owner)

    soft = copy.deepcopy(base)
    soft["branding"]["colors"]["text"] = "#777777"
    soft["branding"]["colors"]["background"] = "#888888"
    versions.create(poc, soft, EditSource.VISUAL, v2, owner)

    c = api_for(owner)
    # Hard cannot be published even with ack=true
    r_hard = c.post(f"/api/v1/pocs/{poc.poc_id}/versions/2/publish", {"acknowledge_soft_failures": True}, format="json")
    assert r_hard.status_code == 409 and error_code(r_hard) == "poc_check_failed"

    # Soft blocked without ack, allowed with ack
    r_soft_no = c.post(f"/api/v1/pocs/{poc.poc_id}/versions/3/publish", {}, format="json")
    assert r_soft_no.status_code == 409 and error_code(r_soft_no) == "soft_failures_unacknowledged"

    with mock.patch.object(tasks.push_snapshot, "delay"):
        r_soft_ok = c.post(
            f"/api/v1/pocs/{poc.poc_id}/versions/3/publish", {"acknowledge_soft_failures": True}, format="json"
        )
    assert r_soft_ok.status_code == 200
    poc.refresh_from_db()
    assert poc.acknowledged_soft_failures_for == r_soft_ok.data["live_version"]
    assert AuditLog.objects.filter(action="poc.soft_failures_acknowledged", target_id=poc.pk).exists()

    # Null report is recomputed by gate
    PocSpecVersion.objects.filter(pk=v2.pk)._update_check_report_only(None)
    r_recomp = c.post(f"/api/v1/pocs/{poc.poc_id}/versions/2/publish", {}, format="json")
    assert r_recomp.status_code == 409 and error_code(r_recomp) == "poc_check_failed"


@pytest.mark.django_db
def test_poc_t94_check_endpoints_throttle_and_summary(seeded_templates: int) -> None:
    versions.clear_checkers()
    checks.register_hooks()
    owner, startup = make_startup()
    outsider = make_founder()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    bad = good_spec("marketplace")
    bad["sample_data"]["listing"] = bad["sample_data"]["listing"][:2]
    for o in bad["sample_data"]["order"]:
        o["listing_ref"] = bad["sample_data"]["listing"][0]["id"]
    bad["branding"]["colors"]["text"] = "#777777"
    bad["branding"]["colors"]["background"] = "#888888"
    versions.create(poc, bad, EditSource.AI_GENERATE, None, owner)

    c = api_for(owner)
    rg = c.get(f"/api/v1/pocs/{poc.poc_id}/check")
    assert rg.status_code == 200 and rg.data["status"] == "hard_fail"
    assert rg.data["fix_before_publishing"][0]["severity"] == "hard"

    assert api_for(outsider).get(f"/api/v1/pocs/{poc.poc_id}/check").status_code == 404

    r_sum = c.get(f"/api/v1/startups/{startup.pk}/poc")
    assert r_sum.data["poc"]["check_summary"]["status"] == "hard_fail"

    for _ in range(5):
        rp = c.post(f"/api/v1/pocs/{poc.poc_id}/check", {"include_fit": True}, format="json")
        assert rp.status_code == 200 and rp.data["report"]["fit"]["score"] == 4
    r_429 = c.post(f"/api/v1/pocs/{poc.poc_id}/check", {"include_fit": True}, format="json")
    assert r_429.status_code == 429 and error_code(r_429) == "rate_limited"


@pytest.mark.django_db
def test_poc_t95_set_check_report_narrow_immutability_exception(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    v1 = versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    versions.set_check_report(v1, {"status": "pass", "checks": []})
    v1.refresh_from_db()
    assert v1.check_report == {"status": "pass", "checks": []}

    with pytest.raises(ValueError):
        PocSpecVersion.objects.filter(pk=v1.pk).update(version=99)


@pytest.mark.django_db
def test_poc_t96_examples_review_command_and_promote_demote(seeded_templates: int, tmp_path: Path) -> None:
    out = StringIO()
    call_command("poc_examples_review", stdout=out)
    assert "marketplace_01_craftbench" in out.getvalue()

    with pytest.raises(CommandError):
        call_command("poc_examples_review", promote="saas_01_clausepulse", reviewer="Tester")

    from crowdraise.poc.management.commands import poc_examples_review

    orig_idx = poc_examples_review.INDEX_PATH
    tmp_idx = tmp_path / "index.json"
    tmp_idx.write_text(orig_idx.read_text(encoding="utf-8"), encoding="utf-8")
    with (
        mock.patch.object(poc_examples_review, "INDEX_PATH", tmp_idx),
        mock.patch(
            "crowdraise.poc.examples.load_index", side_effect=lambda: json.loads(tmp_idx.read_text(encoding="utf-8"))
        ),
    ):
        call_command(
            "poc_examples_review",
            promote="saas_01_clausepulse",
            reviewer="Tester",
            clicked_through=True,
            stdout=StringIO(),
        )
        promoted = next(e for e in json.loads(tmp_idx.read_text()) if e["id"] == "saas_01_clausepulse")
        assert promoted["status"] == "gold" and promoted["reviewed_by"] == "Tester"

        call_command("poc_examples_review", demote="saas_01_clausepulse", stdout=StringIO())
        demoted = next(e for e in json.loads(tmp_idx.read_text()) if e["id"] == "saas_01_clausepulse")
        assert demoted["status"] == "candidate"
