# mypy: ignore-errors
# ruff: noqa: S101
"""Stored checks, the AI review, its hold and the private briefings (LEGAL-T44 to T70)."""

import json
from typing import Any
from uuid import uuid4

import pytest

from crowdraise import contracts, legal
from crowdraise.audit.models import AuditLog
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.deals.models import Deal, DealStatus
from crowdraise.events.models import OutboxEvent
from crowdraise.jobs.models import Job
from crowdraise.legal import drafts, review, signing
from crowdraise.legal.constants import LEGAL_DISCLAIMER
from crowdraise.legal.models import AiReviewHold, ContractVersion, LegalBriefing, LegalRiskReport
from crowdraise.legal.readability import flesch_reading_ease
from crowdraise.legal.tests.helpers import API, BRIEFING, CLEAN, api, assert_error, assert_labelled, blocks, issues
from crowdraise.notifications.models import Notification
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db


def draft(contract: Any, worker: Any) -> ContractVersion:
    version = drafts.create_draft(contract.founder, contract.pk)
    worker.run()
    version.refresh_from_db()
    contract.refresh_from_db()
    return version


def get_draft(user: Any, contract: Any) -> dict[str, Any]:
    return api(user).get(f"{API}/contracts/{contract.pk}/draft").json()


def approve(user: Any, version: ContractVersion) -> Any:
    return api(user).post(
        f"{API}/contracts/{version.contract_id}/draft/approve",
        {"version": version.number, "pdf_sha256": version.pdf_sha256},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )


def briefing_of(user: Any, contract: Any) -> Any:
    return api(user).get(f"{API}/contracts/{contract.pk}/briefing")


def sent(kind: str) -> int:
    return Notification.objects.filter(type=kind).count()


@pytest.fixture
def good(ai: Any) -> Any:
    return ai.on("contract_review", CLEAN).on("legal_briefing", BRIEFING)


def test_legal_t55_clean_draft_is_checked_and_announced_once(good, worker, contract) -> None:
    version = draft(contract, worker)
    assert version.numeric_check["passed"] and version.numeric_check["checked_count"] > 0
    assert len(version.sha256) == 64 and version.review_report["passed"] is True
    assert set(blocks(good.prompts("contract_review")[0])) == {"contract_text", "deal_terms"}
    assert OutboxEvent.objects.filter(type="contract.draft_ready").count() == 1
    assert sent("contract.draft_ready") == 2 and not contract.on_hold
    job = Job.objects.get(kind="legal.review_version")
    review.run(job)
    worker.run()
    assert sent("contract.draft_ready") == 2 and len(good.prompts("contract_review")) == 1
    body = get_draft(contract.investor, contract)
    assert body["checks_complete"] is True and body["hold"] == {"active": False, "source": None}
    assert body["review_report"] == {"passed": True, "rounds": [{"round": 1, "issue_count": 0, "high_count": 0}]}
    assert body["disclaimer"] == LEGAL_DISCLAIMER


def test_legal_t39_versions_cannot_change(good, worker, contract) -> None:
    version = draft(contract, worker)
    version.content = "Something else."
    with pytest.raises(ValueError, match="cannot be changed"):
        version.save()
    with pytest.raises(ValueError, match="cannot be changed"):
        version.save(update_fields=["content"])


def test_legal_t57_changed_numbers_stop_approval(good, worker, contract) -> None:
    version = draft(contract, worker)
    text = version.content.replace("USD ", "EUR ")
    ContractVersion.objects.filter(pk=version.pk).update(content=text)
    details = assert_error(approve(contract.founder, version), 422, "numeric_mismatch")
    assert "investment_amount" in {row["term_key"] for row in details["mismatches"]}


def test_legal_t57_failed_review_stops_ai_drafts_until_edited(ai, worker, contract) -> None:
    ai.on("contract_review", issues("medium"), CLEAN).on("legal_briefing", BRIEFING)
    version = draft(contract, worker)
    assert not contract.on_hold  # medium does not hold (T62)
    assert assert_error(approve(contract.founder, version), 422, "review_not_passed") == {"issue_count": 1}
    edited = drafts.update_clauses(contract.founder, contract.pk, clauses=version.clauses)
    worker.run()
    edited.refresh_from_db()
    assert approve(contract.founder, edited).status_code == 200


def test_legal_t58_new_version_clears_approvals(good, worker, contract) -> None:
    version = draft(contract, worker)
    assert approve(contract.founder, version).status_code == 200
    worker.run()
    assert sent("contract.approved") == 1
    drafts.update_clauses(contract.investor, contract.pk, clauses=version.clauses)
    body = get_draft(contract.founder, contract)
    assert body["approvals"] == [] and body["approvals_reset_for"] == ["founder"]


def test_sending_waits_for_the_review(good, worker, contract) -> None:
    version = drafts.create_draft(contract.founder, contract.pk)
    for user in (contract.founder, contract.investor):
        assert approve(user, version).status_code == 200
    with pytest.raises(DomainError) as caught:
        signing.send(contract.founder, contract.pk)
    assert caught.value.code == "review_pending"


def test_review_can_be_restarted_after_a_failure(ai, worker, contract) -> None:
    url = f"{API}/contracts/{contract.pk}/draft/review"
    assert_error(api(contract.founder).post(url), 409, "not_draft")
    ai.on("contract_review", DomainError("ai_paused", "Paused.", 503))
    version = draft(contract, worker)
    assert version.review_report is None and sent("contract.draft_ready") == 0
    ai.on("contract_review", CLEAN).on("legal_briefing", BRIEFING)
    first = api(contract.investor).post(url)
    assert first.status_code == 202 and api(contract.founder).post(url).json()["job_id"] == first.json()["job_id"]
    worker.run()
    version.refresh_from_db()
    assert version.review_report["passed"]
    assert_error(api(contract.founder).post(url), 409, "already_reviewed")


def test_legal_t62_to_t64_high_issue_holds_once(ai, worker, contract, contracts_admin) -> None:
    ai.on("contract_review", issues("high", "low")).on("legal_briefing", BRIEFING)
    version = draft(contract, worker)
    assert contract.on_hold and contract.hold_source == "ai_review"
    assert AuditLog.objects.filter(action="legal.review_hold_applied").count() == 1
    body = get_draft(contract.founder, contract)
    assert body["hold"] == {"active": True, "source": "ai_review"}
    assert body["review_report"]["rounds"] == [{"round": 1, "issue_count": 2, "high_count": 1}]
    assert "ISSUE-TEXT" not in json.dumps(body) and "high-risk" not in json.dumps(body)
    assert_error(approve(contract.founder, version), 409, "contract_on_hold")

    contracts.clear_hold(contract, Actor.admin(contracts_admin), "Checked by an admin.")
    review.run(Job.objects.get(kind="legal.review_version"))
    contract.refresh_from_db()
    assert not contract.on_hold and AiReviewHold.objects.count() == 1
    assert approve(contract.founder, version).status_code == 200  # the admin's decision stands


def test_legal_t65_admin_report_and_return(ai, worker, contract, contracts_admin) -> None:
    ai.on("contract_review", issues("high")).on("legal_briefing", BRIEFING)
    draft(contract, worker)
    report = legal.get_review_report(contract)
    assert report["rounds"][0]["issues"][0]["explanation"] == "ISSUE-TEXT-high" and report["clauses"]
    with pytest.raises(PermissionError):
        legal.return_to_parties(contract, "A long enough reason.", contract.founder)
    with pytest.raises(DomainError):
        legal.return_to_parties(contract, " short ", contracts_admin)
    legal.return_to_parties(contract, "Please fix the payout clause.", contracts_admin)
    worker.run()
    row = Contract.objects.get(pk=contract.pk)
    assert row.status == "TERMINATED" and not row.on_hold
    assert Deal.objects.get(pk=contract.deal_id).status == DealStatus.OPEN and sent("contract.returned") == 2


def test_legal_t59_request_changes(good, worker, contract) -> None:
    version = draft(contract, worker)
    response = api(contract.investor).post(
        f"{API}/contracts/{contract.pk}/draft/request-changes",
        {"version": 1, "pdf_sha256": version.pdf_sha256, "reason": "Please lower the SECRET-REASON."},
        format="json",
        HTTP_IDEMPOTENCY_KEY="changes-1",
    )
    assert response.status_code == 200, response.content
    contract.refresh_from_db()
    assert contract.status == "TERMINATED"
    assert OutboxEvent.objects.filter(type="contract.changes_requested").count() == 1
    assert "SECRET-REASON" not in str(list(AuditLog.objects.filter(action__startswith="legal.").values()))


def test_legal_t66_t67_each_party_reads_only_their_own_briefing(
    ai, worker, contract, outsider, contracts_admin
) -> None:
    ai.on("contract_review", CLEAN).on("legal_briefing", BRIEFING)
    for party in ("founder", "investor"):
        LegalRiskReport.objects.create(
            deal=contract.deal,
            party=party,
            user=getattr(contract, party),
            terms_hash="h",
            source="current_terms",
            summary=f"REPORT-OF-{party}",
            jurisdiction="US-DE",
            ai_model="m",
            ai_prompt_version="p",
        )
    assert_error(briefing_of(contract.founder, contract), 404, "not_found")
    draft(contract, worker)
    for request in ai.prompts("legal_briefing"):
        party = request["input"]["party"]
        other = "investor" if party == "founder" else "founder"
        assert f"REPORT-OF-{party}" in json.dumps(request) and f"REPORT-OF-{other}" not in json.dumps(request)
    owners = Job.objects.filter(kind="legal.generate_briefing").values_list("owner_id", flat=True)
    assert set(owners) == {contract.founder_id, contract.investor_id}
    for party in ("founder", "investor"):
        body = briefing_of(getattr(contract, party), contract).json()
        assert_labelled(body)
        assert body["party"] == party and body["plain_text"].startswith(LEGAL_DISCLAIMER)
        assert body["reading_ease"] >= 50 and body["readability_ok"] is True
    for user in (outsider, contracts_admin):
        assert_error(briefing_of(user, contract), 404, "not_found")


@pytest.mark.parametrize(
    "change",
    [
        {"risks": ["You could lose USD 987,654.00."]},
        {"risks": ["You give up 91.70% of it."]},
        {"deadlines": [{"label": "Pay", "date": "2031-01-01"}]},
        {"plain_text": "This is a guaranteed return."},
    ],
)
def test_legal_t68_briefing_facts_must_be_in_the_contract(ai, worker, contract, change) -> None:
    ai.on("contract_review", CLEAN).on("legal_briefing", {**BRIEFING, **change})
    draft(contract, worker)
    codes = [job.error["code"] for job in Job.objects.filter(kind="legal.generate_briefing")]
    assert codes == ["ai_invalid_output"] * 2 and not LegalBriefing.objects.exists()
    assert len(ai.prompts("legal_briefing")) == 4


def test_legal_t69_readability(ai, worker, contract) -> None:
    hard = (
        "Notwithstanding antecedent representations, indemnification obligations necessitate comprehensive "
        "jurisdictional consideration regarding consequential liabilities."
    )
    assert flesch_reading_ease(hard) < 50 <= flesch_reading_ease(BRIEFING["plain_text"])
    assert flesch_reading_ease("") == 0
    ai.on("contract_review", CLEAN).on("legal_briefing", {**BRIEFING, "plain_text": hard})
    draft(contract, worker)
    assert len(ai.prompts("legal_briefing")) == 4  # one extra try for each party
    assert set(LegalBriefing.objects.values_list("readability_ok", flat=True)) == {False}


def test_legal_t70_a_new_version_gets_new_briefings(good, worker, contract) -> None:
    version = draft(contract, worker)
    drafts.update_clauses(contract.founder, contract.pk, clauses=version.clauses)
    worker.run()
    assert LegalBriefing.objects.count() == 4
    assert briefing_of(contract.investor, contract).json()["contract_version"] == 2


def ai_clauses(note: str) -> list[dict[str, str]]:
    return [{"id": "a", "title": "Investment", "category": "investment", "body": note}]


def test_legal_t34_failed_ai_draft_gets_one_second_round(ai, worker, contract, monkeypatch) -> None:
    calls = []

    def drafter(*args: Any, previous: Any = None, issues: Any = None) -> list[dict[str, str]]:
        calls.append(issues)
        return ai_clauses("First draft." if previous is None else "Second draft.")

    monkeypatch.setattr(drafts, "_try_ai_clauses", drafter)
    ai.on("contract_review", issues("medium"), CLEAN).on("legal_briefing", BRIEFING)
    draft(contract, worker)
    second = drafts.latest(contract)
    assert (second.number, second.draft_round, second.clauses[0]["body"]) == (2, 2, "Second draft.")
    assert calls[0] is None and calls[1][0]["explanation"] == "ISSUE-TEXT-medium"
    assert second.review_report["passed"] and [row["round"] for row in second.review_report["rounds"]] == [1, 2]
    assert sent("contract.draft_ready") == 2  # only the final version is announced


def test_legal_t35_at_most_two_rounds(ai, worker, contract, monkeypatch) -> None:
    monkeypatch.setattr(drafts, "_try_ai_clauses", lambda *args, **kwargs: ai_clauses("A draft."))
    ai.on("contract_review", issues("high")).on("legal_briefing", BRIEFING)
    draft(contract, worker)
    version = drafts.latest(contract)
    assert version.number == 2 and version.review_report["passed"] is False and contract.on_hold


def test_legal_t31_five_generated_drafts_a_day(good, contract) -> None:
    for number in range(5):
        version = drafts.create_draft(contract.founder, contract.pk, regenerate=number > 0)
    with pytest.raises(DomainError) as caught:
        drafts.create_draft(contract.founder, contract.pk, regenerate=True)
    assert caught.value.code == "rate_limited" and caught.value.details["limit"] == 5
    assert drafts.update_clauses(contract.founder, contract.pk, clauses=version.clauses).number == 6  # edits are free
