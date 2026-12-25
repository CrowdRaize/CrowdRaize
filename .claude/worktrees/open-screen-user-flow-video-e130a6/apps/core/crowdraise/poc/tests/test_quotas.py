# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F11 quotas, usage meter, and credit spender slot tests (POC-T46..T52)."""

from __future__ import annotations

import concurrent.futures
from datetime import UTC, datetime
from unittest import mock

import pytest
import time_machine
from django.db import close_old_connections
from django.utils import timezone

from crowdraise import poc as poc_pkg
from crowdraise.events.models import OutboxEvent
from crowdraise.platform import ai
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.platform.errors import DomainError
from crowdraise.poc import members, quotas, versions
from crowdraise.poc.models import EditSource, PocChatEdit, PocSite, PocSiteStatus, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_startup
from crowdraise.startups.models import Startup


@pytest.mark.django_db
def test_poc_t46_five_generations_per_day_and_retry_after(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    for _ in range(5):
        quotas.check_and_consume(owner, poc, "spec_generation")

    with pytest.raises(DomainError) as exc:
        quotas.check_and_consume(owner, poc, "spec_generation")
    assert exc.value.status == 429 and exc.value.code == "poc_quota_exceeded"
    assert exc.value.details["limit"] == 5 and exc.value.details["used"] == 5
    assert exc.value.details["retry_after"] > 0


@pytest.mark.django_db
def test_poc_t47_twenty_edits_per_poc_and_monthly_reset(seeded_templates: int) -> None:
    owner, s1 = make_startup(name="Quota Startup One")
    s2 = Startup.objects.create(
        owner=owner, name="Quota Startup Two", slug="quota-s2", industry="marketplace", stage="mvp"
    )
    members.ensure_owner(s2)
    p1 = PocSite.objects.create(
        startup=s1, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    p2 = PocSite.objects.create(
        startup=s2, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(p1, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    versions.create(p2, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)

    with time_machine.travel(datetime(2026, 12, 15, 12, 0, tzinfo=UTC), tick=False):
        for _ in range(20):
            quotas.check_and_consume(owner, p1, "ai_edit")
        r429 = api_for(owner).post(
            f"/api/v1/pocs/{p1.poc_id}/edits/chat", {"instruction": "21st", "base_version": 1}, format="json"
        )
        assert r429.status_code == 429 and error_code(r429) == "poc_quota_exceeded"
        assert int(r429.headers["Retry-After"]) > 0
        # Second PoC unaffected
        with mock.patch("crowdraise.poc.previews.create"):
            assert (
                api_for(owner)
                .post(f"/api/v1/pocs/{p2.poc_id}/edits/chat", {"instruction": "ok", "base_version": 1}, format="json")
                .status_code
                == 201
            )

    with time_machine.travel(datetime(2027, 1, 1, 0, 5, tzinfo=UTC), tick=False):
        with mock.patch("crowdraise.poc.previews.create"):
            assert (
                api_for(owner)
                .post(f"/api/v1/pocs/{p1.poc_id}/edits/chat", {"instruction": "jan", "base_version": 1}, format="json")
                .status_code
                == 201
            )


@pytest.mark.django_db
def test_poc_t48_visual_edit_and_undo_never_blocked_at_limit(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    for _ in range(20):
        quotas.check_and_consume(owner, poc, "ai_edit")

    c = api_for(owner)
    assert (
        c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/visual",
            {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "V2"}]},
            format="json",
        ).status_code
        == 201
    )
    assert c.post(f"/api/v1/pocs/{poc.poc_id}/undo", {}, format="json").status_code == 201
    assert quotas.usage(owner, poc)["ai_edits"]["used"] == 20


@pytest.mark.django_db
def test_poc_t49_refund_on_ai_failure_and_idempotent_double_refund(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)

    with mock.patch.object(ai, "structured", side_effect=AiPaused(timezone.now(), "degrade_1")):
        assert (
            api_for(owner)
            .post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "x", "base_version": 1}, format="json")
            .status_code
            == 503
        )
    assert quotas.usage(owner, poc)["ai_edits"]["used"] == 0

    res = quotas.check_and_consume(owner, poc, "ai_edit")
    res.refund()
    res.refund()
    assert quotas.usage(owner, poc)["ai_edits"]["used"] == 0


@pytest.mark.django_db
def test_poc_t50_credit_spender_slot_charging_on_and_off(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    for _ in range(20):
        quotas.check_and_consume(owner, poc, "ai_edit")

    spent = []
    poc_pkg.register_credit_spender(lambda u, *, kind, ref: spent.append((u.id, kind, ref)))
    try:
        with mock.patch.object(quotas, "_charging_enabled", return_value=False):
            assert (
                api_for(owner)
                .post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "off", "base_version": 1}, format="json")
                .status_code
                == 429
            )

        with mock.patch.object(quotas, "_charging_enabled", return_value=True):
            r = api_for(owner).post(
                f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "paid", "base_version": 1}, format="json"
            )
            assert r.status_code == 201 and len(spent) == 1
            assert PocChatEdit.objects.get(pk=r.data["preview_id"]).charged_credit is True
            u = quotas.usage(owner, poc)
            assert u["ai_edits"]["used"] == 20 and u["credits_spent_this_month"] == 1 and u["credits_available"] is True

        def _empty(u, *, kind, ref):
            raise DomainError("insufficient_credits", "No credits.", 402)

        poc_pkg.register_credit_spender(_empty)
        with mock.patch.object(quotas, "_charging_enabled", return_value=True):
            r2 = api_for(owner).post(
                f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "none", "base_version": 1}, format="json"
            )
            assert r2.status_code == 402 and error_code(r2) == "insufficient_credits"
    finally:
        quotas.clear_credit_spender()


@pytest.mark.django_db(transaction=True)
def test_poc_t51_concurrency_at_19_of_20(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    for _ in range(19):
        quotas.check_and_consume(owner, poc, "ai_edit")

    def _hit() -> int:
        close_old_connections()
        return (
            api_for(owner)
            .post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "race", "base_version": 1}, format="json")
            .status_code
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(lambda _: _hit(), [1, 2]))
    assert codes == [201, 429]
    assert quotas.usage(owner, poc)["ai_edits"]["used"] == 20


@pytest.mark.django_db
def test_poc_t52_quota_exceeded_notifies_once_and_usage_meter_accurate(seeded_templates: int) -> None:
    owner, startup = make_startup()
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    for _ in range(20):
        quotas.check_and_consume(owner, poc, "ai_edit")

    c = api_for(owner)
    assert (
        c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "a", "base_version": 1}, format="json"
        ).status_code
        == 429
    )
    assert (
        c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "b", "base_version": 1}, format="json"
        ).status_code
        == 429
    )
    events = [
        e
        for e in OutboxEvent.objects.filter(
            type="notification.requested", payload__event_type="poc.quota_exceeded", payload__user_id=str(owner.id)
        )
        if ":ai_edit:" in str(e.payload.get("dedupe_key", ""))
    ]
    assert len(events) == 1

    r_get = c.get(f"/api/v1/startups/{startup.pk}/poc")
    assert r_get.status_code == 200
    assert r_get.data["poc"]["usage"]["ai_edits"]["used"] == 20
