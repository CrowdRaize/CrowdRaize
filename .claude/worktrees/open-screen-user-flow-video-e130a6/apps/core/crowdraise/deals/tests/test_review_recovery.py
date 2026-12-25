"""A failed advisory review must finish visibly without losing deterministic safety checks."""

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.deals import review, tasks
from crowdraise.deals.models import Deal, DealSummary
from crowdraise.platform import providers
from crowdraise.startups.tests.helpers import api, gateway

from .helpers import API, MILESTONES, fill_required, make_deal

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def offline_review(monkeypatch: pytest.MonkeyPatch, settings: Any) -> None:
    monkeypatch.setenv("PROVIDER_LLM", "fake")
    settings.EMAIL_FAKE_SMTP = False


def pending_summary(
    monkeypatch: pytest.MonkeyPatch, callbacks: Any, *, invalid_milestones: bool = False
) -> tuple[User, User, Deal, DealSummary]:
    founder, investor, deal = make_deal()
    overrides = {"milestones": [MILESTONES[0]]} if invalid_milestones else None
    fill_required(deal, founder, investor, overrides)
    providers.get("llm").script("/v1/llm/structured", gateway({"fields": []}))
    monkeypatch.setattr(tasks.review_llm, "apply_async", lambda *args, **kwargs: None)
    with callbacks(execute=True):
        response = api(founder).post(f"{API}{deal.pk}/summary")
    assert response.status_code == 201
    return founder, investor, deal, DealSummary.objects.get(deal=deal)


def test_missing_review_schema_finishes_as_unavailable(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any, settings: Any, tmp_path: Path
) -> None:
    founder, _, deal, row = pending_summary(monkeypatch, django_capture_on_commit_callbacks)
    # Reproduce the missing schema in the old Core/worker Docker image, using the real schema reader.
    settings.SCHEMAS_DIR = str(tmp_path)
    review.run_llm(str(row.pk))
    row.refresh_from_db()
    assert row.review_status == "llm_unavailable"
    assert api(founder).post(f"{API}{deal.pk}/summary/{row.version}/confirm").status_code == 200


def test_unexpected_review_failure_preserves_blocking_findings(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any, json_logs: list[dict[str, Any]]
) -> None:
    founder, _, deal, row = pending_summary(monkeypatch, django_capture_on_commit_callbacks, invalid_milestones=True)
    findings = row.review_findings

    def crash(*args: Any) -> Any:
        raise RuntimeError("Do not log model responses or party data")

    monkeypatch.setattr(review, "_ask", crash)
    review.run_llm(str(row.pk))
    row.refresh_from_db()
    assert row.review_status == "llm_unavailable"
    assert row.review_findings == findings
    response = api(founder).post(f"{API}{deal.pk}/summary/{row.version}/confirm")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "summary_invalid"
    assert all("Do not log model responses or party data" not in str(event) for event in json_logs)


def test_polling_recovers_a_review_abandoned_by_a_worker(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any, published: Any
) -> None:
    founder, _, deal, row = pending_summary(monkeypatch, django_capture_on_commit_callbacks)
    DealSummary.objects.filter(pk=row.pk).update(created_at=timezone.now() - dt.timedelta(seconds=121))
    response = api(founder).get(f"{API}{deal.pk}/summary")
    assert response.status_code == 200
    assert response.json()["review_status"] == "llm_unavailable"
    row.refresh_from_db()
    assert row.review_status == "llm_unavailable"
    assert any(
        event == "summary.updated" and data["review_status"] == "llm_unavailable" for _, event, data in published
    )


def test_polling_leaves_a_recent_review_pending(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any
) -> None:
    founder, _, deal, row = pending_summary(monkeypatch, django_capture_on_commit_callbacks)
    response = api(founder).get(f"{API}{deal.pk}/summary")
    assert response.json()["review_status"] == "pending"
    assert api(founder).post(f"{API}{deal.pk}/summary/{row.version}/confirm").status_code == 409


def test_expiry_cannot_overwrite_a_worker_completion(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any
) -> None:
    _, _, _, row = pending_summary(monkeypatch, django_capture_on_commit_callbacks)
    row.created_at = timezone.now() - dt.timedelta(seconds=121)
    DealSummary.objects.filter(pk=row.pk).update(created_at=row.created_at, review_status="complete")
    assert review.expire_pending(row) is False
    row.refresh_from_db()
    assert row.review_status == "complete"


def test_late_worker_result_cannot_replace_expired_review(
    monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any
) -> None:
    _, _, _, row = pending_summary(monkeypatch, django_capture_on_commit_callbacks)

    def complete_after_expiry(*args: Any) -> list[dict[str, Any]]:
        DealSummary.objects.filter(pk=row.pk).update(review_status="llm_unavailable")
        return [review.finding("late", "low", "Late advisory result", source="llm")]

    monkeypatch.setattr(review, "_ask", complete_after_expiry)
    review.run_llm(str(row.pk))
    row.refresh_from_db()
    assert row.review_status == "llm_unavailable"
    assert all(finding["id"] != "late" for finding in row.review_findings)
