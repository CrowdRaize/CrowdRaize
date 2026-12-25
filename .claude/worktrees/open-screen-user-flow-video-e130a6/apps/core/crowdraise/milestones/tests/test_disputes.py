# mypy: ignore-errors
"""MILE-T56 … MILE-T66: milestone and release disputes and their outcomes (F10)."""

from datetime import timedelta

import pytest
from django.utils import timezone

from crowdraise.contracts.models import Contract, ReleaseAuthorization
from crowdraise.funding import fees, retries
from crowdraise.funding import held as held_mod
from crowdraise.funding.models import MoneyRetryRequest, Refund
from crowdraise.ledger.models import JournalEntry
from crowdraise.milestones import outcomes, releases
from crowdraise.milestones.models import Milestone, MilestoneExtension, OutcomeApplication, Payout, Release
from crowdraise.milestones.tests.support import (
    REASON,
    active_contract,
    admin,
    approve,
    close_dispute,
    drain,
    milestone,
    onboarded,
    post,
    raise_dispute,
    reject,
    released,
    set_applying,
    submit,
    submitted,
)
from crowdraise.payments.testing import _state, fake_payments
from crowdraise.platform.errors import DomainError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
CONFIRM = "Processor is back, finishing the outcome."


def _dispute_api(dcc, user, subject_type, obj):
    body = {"subject_type": subject_type, "subject_id": str(obj.pk), "reason": REASON}
    return post(dcc, user, "/disputes", body)


def _rejected(dcc, contract, seq=1):
    m = submitted(dcc, contract, seq)
    assert reject(dcc, m).status_code == 200
    return milestone(contract, seq)


def _apply(dcc, m, dispute, outcome, amounts=None, **kw):
    dispute = set_applying(dispute, outcome, amounts, **kw)
    with dcc(execute=True):
        application = outcomes.apply_outcome(
            milestone(Contract.objects.get(pk=m.contract_id), m.seq), outcome, amounts, dispute
        )
    drain(dcc)
    return application


def _calls(method):
    return [c for c in _state().items("calls") if c["method"] == method]


def _posted_release_without_payout(dcc):
    """A release posted while the founder has no payout account yet (transfer not done, payout not sent)."""
    contract = active_contract(dcc, onboard=False)
    released(dcc, contract, 1)
    rel = Release.objects.get(milestone=milestone(contract))
    assert rel.status == "posted"
    return contract, rel


def test_mile_t56_milestone_dispute_window(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = _rejected(dcc, contract)
    pending = _dispute_api(dcc, contract.founder, "milestone", milestone(contract, 2))
    assert pending.status_code == 422, pending.content
    ok = _dispute_api(dcc, contract.founder, "milestone", m)
    assert ok.status_code == 201, ok.content
    assert ok.json()["frozen_amount_minor"] == 5_000_000
    assert Contract.objects.get(pk=contract.pk).status == "DISPUTED"

    late = active_contract(dcc, onboard=False)
    m = _rejected(dcc, late)
    time_machine.move_to(m.decided_at + timedelta(days=14, minutes=1))
    closed = _dispute_api(dcc, late.founder, "milestone", m)
    assert (closed.status_code, closed.json()["error"]["code"]) == (422, "dispute_window_closed")


def test_mile_t57_release_dispute_holds_the_payout(dcc, time_machine):
    contract, rel = _posted_release_without_payout(dcc)
    ok = _dispute_api(dcc, contract.investor, "release", rel)
    assert ok.status_code == 201, ok.content
    onboarded(dcc, contract.founder)
    rel.refresh_from_db()
    payout = Payout.objects.get(release=rel)
    assert rel.status == "transferred"
    assert payout.status == "pending" and payout.waiting_reason == "release_dispute_open"

    late = active_contract(dcc)
    released(dcc, late, 1)
    old = Release.objects.get(milestone=milestone(late))
    time_machine.move_to(old.created_at + timedelta(days=14, minutes=1))
    closed = _dispute_api(dcc, late.investor, "release", old)
    assert (closed.status_code, closed.json()["error"]["code"]) == (422, "dispute_window_closed")


def test_mile_t58_no_normal_release_while_disputed(dcc):
    contract = active_contract(dcc)
    raise_dispute(dcc, "milestone", _rejected(dcc, contract, 1), contract.founder)
    m2 = milestone(contract, 2)
    Milestone.objects.filter(pk=m2.pk).update(status="approved")
    with dcc(execute=True):
        rel = releases.request_release(Milestone.objects.get(pk=m2.pk))
    drain(dcc)
    rel.refresh_from_db()
    assert rel.status == "pending" and rel.waiting_reason.startswith("not_authorized:"), rel.waiting_reason
    assert not JournalEntry.objects.filter(contract_id=contract.pk, kind="release").exists()


def test_mile_t59_full_release_outcome(dcc):
    contract = active_contract(dcc)
    m = _rejected(dcc, contract)
    dispute = raise_dispute(dcc, "milestone", m, contract.founder)
    application = _apply(dcc, m, dispute, "full_release")
    rel = Release.objects.get(milestone=m, dispute_id=dispute.pk)
    assert application.result["release_id"] == str(rel.pk)
    assert (rel.gross_minor, rel.fee_minor, rel.net_minor) == (5_000_000, 50_000, 4_950_000)
    auth = ReleaseAuthorization.objects.get(pk=rel.authorization_id)
    assert auth.dispute_id == dispute.pk and auth.consumed_at is not None
    assert milestone(contract).status == "released"


def test_mile_t60_partial_release_then_normal_release(dcc):
    contract = active_contract(dcc, (5_000_050, 4_999_950))
    m = _rejected(dcc, contract)
    dispute = raise_dispute(dcc, "milestone", m, contract.founder)
    _apply(dcc, m, dispute, "partial_release", {"release_minor": 2_000_050})
    m = milestone(contract)
    assert m.status == "partially_released" and m.released_amount_minor == 2_000_050
    close_dispute(dispute)
    again = submit(dcc, m)
    assert again.status_code == 200, again.content
    assert approve(dcc, milestone(contract)).status_code == 200
    rows = list(Release.objects.filter(milestone=m).order_by("created_at"))
    assert [r.gross_minor for r in rows] == [2_000_050, 3_000_000]
    assert [r.fee_minor for r in rows] == [20_001, 30_000]  # 20,000.5 rounds half up
    pct = fees.rates_for(contract).founder_pct
    assert all(r.fee_minor == fees.fee_at(r.gross_minor, pct) for r in rows)
    assert fees.collected(contract).founder_minor == 50_001
    assert milestone(contract).status == "released"


def test_mile_t61_refund_outcome(dcc):
    contract = active_contract(dcc)
    m = _rejected(dcc, contract)
    dispute = raise_dispute(dcc, "milestone", m, contract.founder)
    application = _apply(dcc, m, dispute, "refund")
    m = milestone(contract)
    assert m.status == "refunded" and m.refunded_amount_minor == 5_000_000
    refunds = Refund.objects.filter(idempotency_key__startswith=f"dispute:{dispute.pk}:refund")
    assert sum(r.amount_minor for r in refunds) == 5_000_000 == application.result["refunded_minor"]
    assert fees.collected(contract).founder_minor == 0
    assert not Release.objects.filter(milestone=m).exists()


def test_mile_t62_extension_outcome(dcc):
    contract = active_contract(dcc)
    m = _rejected(dcc, contract)
    dispute = raise_dispute(dcc, "milestone", m, contract.founder)
    new_due = timezone.now() + timedelta(days=45)
    _apply(dcc, m, dispute, "extension", new_due_at=new_due)
    m = milestone(contract)
    assert m.status == "pending" and m.due_at == new_due
    row = MilestoneExtension.objects.get(milestone=m)
    assert row.dispute_id == dispute.pk and row.new_due_at == new_due


def test_mile_t63_apply_twice_and_refusals(dcc):
    contract = active_contract(dcc)
    m = _rejected(dcc, contract)
    dispute = raise_dispute(dcc, "milestone", m, contract.founder)
    first = _apply(dcc, m, dispute, "full_release")
    entries = JournalEntry.objects.filter(contract_id=contract.pk).count()
    second = _apply(dcc, m, dispute, "full_release")
    assert first.pk == second.pk and OutcomeApplication.objects.filter(dispute_id=dispute.pk).count() == 1
    assert JournalEntry.objects.filter(contract_id=contract.pk).count() == entries

    other = active_contract(dcc)
    m2 = _rejected(dcc, other)
    open_dispute = raise_dispute(dcc, "milestone", m2, other.founder)
    with pytest.raises(DomainError) as not_applying:
        outcomes.apply_outcome(m2, "full_release", None, open_dispute)
    assert (not_applying.value.status, not_applying.value.code) == (409, "dispute_not_applying")

    third, rel = _posted_release_without_payout(dcc)
    release_dispute = set_applying(raise_dispute(dcc, "release", rel, third.investor), "extension")
    with pytest.raises(DomainError) as unsupported:
        outcomes.apply_outcome(milestone(third), "extension", None, release_dispute)
    assert (unsupported.value.status, unsupported.value.code) == (422, "outcome_not_supported")


def test_mile_t64_release_refund_before_payout(dcc):
    contract, rel = _posted_release_without_payout(dcc)
    dispute = raise_dispute(dcc, "release", rel, contract.investor)
    onboarded(dcc, contract.founder)
    rel.refresh_from_db()
    assert rel.status == "transferred" and Payout.objects.get(release=rel).status == "pending"
    application = _apply(dcc, rel.milestone, dispute, "refund")
    rel.refresh_from_db()
    assert rel.status == "reversed" and Payout.objects.get(release=rel).status == "reversed"
    assert len(_calls("reverse_transfer")) == 1
    fee_back = [c for c in _calls("move_to_financial_account") if c["kwargs"].get("source_ref") == rel.fee_move_ref]
    assert len(fee_back) == 1 and fee_back[0]["kwargs"]["amount_minor"] == 50_000
    assert JournalEntry.objects.filter(reverses=rel.journal_entry).count() == 1
    m = milestone(contract)
    assert m.status == "refunded" and m.released_amount_minor == 0 and m.refunded_amount_minor == 5_000_000
    assert application.result["refunded_minor"] == 5_000_000
    assert held_mod.balance(contract) == 5_000_000 >= 0


def test_mile_t65_release_refund_after_payout_sent(dcc):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    rel = Release.objects.get(milestone=milestone(contract))
    assert Payout.objects.get(release=rel).status == "sent"
    dispute = set_applying(raise_dispute(dcc, "release", rel, contract.investor), "refund")
    with pytest.raises(DomainError) as paid:
        outcomes.apply_outcome(milestone(contract), "refund", None, dispute)
    assert (paid.value.status, paid.value.code) == (422, "release_already_paid_out")


def test_mile_t66_provider_failure_during_outcome(dcc):
    reviewer = admin(["payouts", "disputes", "monitoring"])
    contract, rel = _posted_release_without_payout(dcc)
    dispute = raise_dispute(dcc, "release", rel, contract.investor)
    onboarded(dcc, contract.founder)
    dispute = set_applying(dispute, "refund")
    fake_payments.fail_next("reverse_transfer", times=2)
    with pytest.raises(outcomes.OutcomePending), dcc(execute=True):
        outcomes.apply_outcome(milestone(contract), "refund", None, dispute)
    drain(dcc)
    [request] = MoneyRetryRequest.objects.filter(kind="dispute_apply", ref_id=dispute.pk)
    assert not OutcomeApplication.objects.filter(dispute_id=dispute.pk).exists()
    with dcc(execute=True):
        retries.confirm(request, actor=reviewer, reason=CONFIRM)
    drain(dcc)
    assert OutcomeApplication.objects.filter(dispute_id=dispute.pk).count() == 1
    ok_reversals = [c for c in _calls("reverse_transfer") if not c.get("error")]
    assert len({c["kwargs"]["idempotency_key"] for c in ok_reversals}) == 1
    assert JournalEntry.objects.filter(reverses=Release.objects.get(pk=rel.pk).journal_entry).count() == 1
    assert Refund.objects.filter(idempotency_key__startswith=f"dispute:{dispute.pk}:refund").count() >= 1
    assert (
        sum(r.amount_minor for r in Refund.objects.filter(idempotency_key__startswith=f"dispute:{dispute.pk}:refund"))
        == 5_000_000
    )
    assert milestone(contract).status == "refunded"
