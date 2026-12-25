# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F09 patch-only AI chat edits tests (POC-T40..T45)."""

from __future__ import annotations

import copy
import json
from datetime import timedelta
from unittest import mock

import pytest
from django.conf import settings
from django.utils import timezone

from crowdraise.audit.models import AuditLog
from crowdraise.events.models import OutboxEvent
from crowdraise.files import s3
from crowdraise.platform import ai, ai_client
from crowdraise.platform.ai_budget import AiPaused
from crowdraise.poc import chat_edits, members, quotas, versions
from crowdraise.poc.models import ChatEditStatus, EditSource, PocChatEdit, PocSite, PocSiteStatus, generate_poc_id
from crowdraise.poc.tests.factories import api_for, error_code, good_spec, make_founder, make_startup


def _setup(seeded_templates: int):
    owner, startup = make_startup()
    editor = make_founder()
    members.ensure_owner(startup)
    members.invite_member(owner, startup.pk, editor.email)
    poc = PocSite.objects.create(
        startup=startup, poc_id=generate_poc_id(), status=PocSiteStatus.DRAFT, template="marketplace"
    )
    versions.create(poc, good_spec("marketplace"), EditSource.AI_GENERATE, None, owner)
    return owner, editor, startup, poc


@pytest.mark.django_db
def test_poc_t40_valid_chat_preview_then_accept(seeded_templates: int) -> None:
    _, editor, _, poc = _setup(seeded_templates)
    c = api_for(editor)
    scripted = {
        "patch": [{"op": "replace", "path": "/pages/0/title", "value": "Friendly Home"}],
        "summary": "Updated title.",
    }
    with mock.patch.dict(ai_client.FAKE_STRUCTURED_DEFAULTS, {"poc_chat_patch": lambda req: scripted}):
        r = c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat",
            {"instruction": "Make home friendlier", "base_version": 1},
            format="json",
        )
    assert r.status_code == 201
    pid = r.data["preview_id"]
    assert r.data["patch"] == scripted["patch"]
    assert len(r.data["diff"]) == 1 and r.data["diff"][0]["after"] == "Friendly Home"
    assert "preview_token=" in r.data["preview_url"]
    assert versions.latest(poc).version == 1

    r_acc = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{pid}/accept")
    assert r_acc.status_code == 201 and r_acc.data["version"] == 2
    assert r_acc.data["edit_source"] == "chat_patch" and r_acc.data["ai_generated"] is True

    r_acc2 = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{pid}/accept")
    assert r_acc2.status_code == 409 and error_code(r_acc2) == "preview_not_pending"


@pytest.mark.django_db
def test_poc_t41_reject_expired_and_stale_base(seeded_templates: int) -> None:
    _, editor, _, poc = _setup(seeded_templates)
    c = api_for(editor)

    r1 = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "tweak 1", "base_version": 1}, format="json")
    assert c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{r1.data['preview_id']}/reject").status_code == 200
    assert PocChatEdit.objects.get(pk=r1.data["preview_id"]).status == ChatEditStatus.REJECTED

    r2 = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "tweak 2", "base_version": 1}, format="json")
    PocChatEdit.objects.filter(pk=r2.data["preview_id"]).update(expires_at=timezone.now() - timedelta(minutes=1))
    r_exp = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{r2.data['preview_id']}/accept")
    assert r_exp.status_code == 410 and error_code(r_exp) == "preview_expired"

    r3 = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "tweak 3", "base_version": 1}, format="json")
    assert (
        c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/visual",
            {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "Visual wins"}]},
            format="json",
        ).status_code
        == 201
    )
    r_stale = c.post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{r3.data['preview_id']}/accept")
    assert r_stale.status_code == 409 and error_code(r_stale) == "stale_base_version"


@pytest.mark.django_db
def test_poc_t42_invalid_outputs_and_declined(seeded_templates: int, fake_llm) -> None:
    _, editor, _, poc = _setup(seeded_templates)
    c = api_for(editor)

    bad_payloads = [
        {"patch": [{"op": "replace", "path": "/template", "value": "generic"}], "summary": "bad"},
        {"patch": [{"op": "test", "path": "/branding/tagline", "value": "x"}], "summary": "bad op"},
        {
            "patch": [{"op": "replace", "path": "/branding/tagline", "value": f"v{i}"} for i in range(41)],
            "summary": "41 ops",
        },
        {"patch": [{"op": "replace", "path": "/pages/0/title", "value": "<script>1</script>"}], "summary": "xss"},
    ]
    for bp in bad_payloads:
        calls_before = len(fake_llm.calls)
        with mock.patch.dict(ai_client.FAKE_STRUCTURED_DEFAULTS, {"poc_chat_patch": lambda req, _bp=bp: _bp}):
            r = c.post(
                f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "bad", "base_version": 1}, format="json"
            )
        assert r.status_code == 422 and error_code(r) == "chat_patch_invalid"
        assert len(fake_llm.calls) == calls_before + 1
        assert PocChatEdit.objects.get(pk=r.data["error"]["details"]["preview_id"]).status == ChatEditStatus.INVALID

    with mock.patch.dict(
        ai_client.FAKE_STRUCTURED_DEFAULTS,
        {"poc_chat_patch": lambda req: {"patch": [], "summary": "Cannot: real payments."}},
    ):
        rd = c.post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "stripe", "base_version": 1}, format="json"
        )
    assert rd.status_code == 422 and error_code(rd) == "chat_request_declined"
    assert versions.latest(poc).version == 1


@pytest.mark.django_db
def test_poc_t43_editor_accept_notifies_owner_and_owner_accept_does_not(seeded_templates: int) -> None:
    owner, editor, _, poc = _setup(seeded_templates)

    r1 = api_for(editor).post(
        f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "ed", "base_version": 1}, format="json"
    )
    pid1 = r1.data["preview_id"]
    assert api_for(editor).post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{pid1}/accept").status_code == 201
    assert OutboxEvent.objects.filter(
        type="notification.requested", payload__event_type="poc.edit_accepted", payload__dedupe_key=f"poc-edit:{pid1}"
    ).exists()

    r2 = api_for(owner).post(
        f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "own", "base_version": 2}, format="json"
    )
    pid2 = r2.data["preview_id"]
    assert api_for(owner).post(f"/api/v1/pocs/{poc.poc_id}/edits/chat/{pid2}/accept").status_code == 201
    assert not OutboxEvent.objects.filter(
        type="notification.requested", payload__event_type="poc.edit_accepted", payload__dedupe_key=f"poc-edit:{pid2}"
    ).exists()


@pytest.mark.django_db
def test_poc_t44_budget_degrade_1_refunds_quota_and_visual_still_works(seeded_templates: int) -> None:
    owner, editor, _, poc = _setup(seeded_templates)
    before = quotas.usage(owner, poc)["ai_edits"]["used"]
    with mock.patch.object(ai, "structured", side_effect=AiPaused(timezone.now(), "degrade_1")):
        r = api_for(editor).post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": "paused", "base_version": 1}, format="json"
        )
    assert r.status_code == 503 and error_code(r) == "ai_paused"
    assert quotas.usage(owner, poc)["ai_edits"]["used"] == before

    rv = api_for(editor).post(
        f"/api/v1/pocs/{poc.poc_id}/edits/visual",
        {"base_version": 1, "patch": [{"op": "replace", "path": "/branding/tagline", "value": "Works"}]},
        format="json",
    )
    assert rv.status_code == 201


@pytest.mark.django_db
def test_poc_t45_privacy_and_large_spec_slicing(seeded_templates: int) -> None:
    _, editor, _, poc = _setup(seeded_templates)
    secret = "TOP_SECRET_INSTRUCTION_XYZ"
    captured = {}
    orig = ai.structured

    def _spy(*args, **kwargs):
        captured["data_blocks"] = kwargs.get("data_blocks")
        captured["input"] = kwargs.get("input")
        return orig(*args, **kwargs)

    with mock.patch.object(ai, "structured", side_effect=_spy):
        r = api_for(editor).post(
            f"/api/v1/pocs/{poc.poc_id}/edits/chat", {"instruction": secret, "base_version": 1}, format="json"
        )
    assert r.status_code == 201
    assert [b["source"] for b in captured["data_blocks"]] == ["current_spec", "user_instruction"]
    assert secret not in json.dumps(captured["input"])

    for log in AuditLog.objects.filter(action__startswith="poc.chat_"):
        assert secret not in json.dumps(log.data)
    for ev in OutboxEvent.objects.filter(type__startswith="poc.edit_"):
        assert secret not in json.dumps(ev.payload)

    big = copy.deepcopy(good_spec("marketplace"))
    row0 = copy.deepcopy(big["sample_data"]["listing"][0])
    while len(json.dumps(big).encode()) < 305_000:
        rc = copy.deepcopy(row0)
        rc["id"] = f"big_{len(big['sample_data']['listing'])}"
        rc["summary"] = "X" * 2000
        big["sample_data"]["listing"].append(rc)
    sliced, was_sliced = chat_edits.slice_spec_for_prompt(big, "Update home title")
    assert was_sliced and len(sliced) <= 16_000
    assert s3.head_size(f"poc-previews/{poc.poc_id}/c{r.data['preview_id'].replace('-', '')}.json") is not None
    assert settings.S3_BUCKET
