# mypy: ignore-errors
"""FUND-T50 … FUND-T55: treasury moves, ACH returns and unmatched payments (FUND-F07). README §4."""

import uuid

import pytest
from django.utils import timezone

from crowdraise import ledger
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import held, retries, returns, unmatched
from crowdraise.funding.models import FundingPhase, MoneyRetryRequest, TreasuryMove, UnmatchedPayment
from crowdraise.funding.tasks import execute_treasury_move_task
from crowdraise.funding.tests.support import (
    account_balance,
    drain,
    held_payment,
    issue,
    make_contract,
    notifications_for,
    pay,
    phase,
    phased,
    send_event,
    status,
    success_data,
)
from crowdraise.ledger.models import JournalEntry
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db
REASON = "Checked with the investor's bank."


def moves(contract, direction="in"):
    return TreasuryMove.objects.filter(contract=contract, direction=direction)


def test_fund_t50_only_the_phase_amount_moves(dcc):
    contract = make_contract(dcc)
    pay(dcc, contract)
    move = moves(contract).get()
    assert move.status == "succeeded" and move.amount_minor == 10_000_000 and move.attempts == 1
    assert account_balance(contract) == 10_000_000  # not the fee or the processing cost
    assert held.moved_minor(contract) == 10_000_000 and held.unmoved_minor(contract) == 0
    assert held.releasable_minor(contract) == held.balance(contract) == 10_000_000


def test_fund_t51_move_retries(dcc, admin, settings, monkeypatch):
    delays = []
    original = execute_treasury_move_task.apply_async

    def spy(*args, **kwargs):
        delays.append(kwargs.get("countdown"))
        return original(*args, **kwargs)

    monkeypatch.setattr(execute_treasury_move_task, "apply_async", spy)

    once = make_contract(dcc)
    fake_payments.fail_next("move_to_financial_account", times=1)
    pay(dcc, once)
    move = moves(once).get()
    assert move.status == "succeeded" and move.attempts == 2
    assert delays == [settings.MONEY_RETRY_DELAY_SECONDS]
    assert not MoneyRetryRequest.objects.filter(ref_id=move.pk).exists()

    twice = make_contract(dcc)
    fake_payments.fail_next("move_to_financial_account", times=2)
    pay(dcc, twice)
    move = moves(twice).get()
    assert move.status == "failed" and move.attempts == 2
    request = MoneyRetryRequest.objects.get(ref_id=move.pk)
    assert request.kind == "transfer" and request.status == "awaiting_confirmation"
    assert notifications_for(admin, "transfer.failed").count() == 1
    assert account_balance(twice) == 0 and held.releasable_minor(twice) == 0
    with dcc(execute=True):
        retries.confirm(request, actor=admin, reason=REASON)
    drain(dcc)
    move.refresh_from_db()
    request.refresh_from_db()
    assert move.status == "succeeded" and move.attempts == 3 and request.status == "retried"
    assert account_balance(twice) == 10_000_000


def return_payment(dcc, contract, seq=1, code="R01"):
    with dcc(execute=True):
        fake_payments.simulate_ach_return(phase(contract, seq).payment_request_ref, code)
    drain(dcc)


def test_fund_t52_ach_return_after_success(dcc, admin):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000))
    pay(dcc, contract, 1)
    assert status(contract) == "PARTIALLY_FUNDED"
    payment_in = JournalEntry.objects.get(contract_id=contract.pk, kind="payment_in")
    return_payment(dcc, contract)
    reversal = JournalEntry.objects.get(contract_id=contract.pk, kind="return_reversal")
    assert reversal.reverses_id == payment_in.pk
    assert sorted((p.account_id, -p.amount_minor) for p in reversal.postings.all()) == sorted(
        (p.account_id, p.amount_minor) for p in payment_in.postings.all()
    )
    assert held.balance(contract) == 0
    p = phase(contract)
    assert (p.status, p.failure_kind) == ("failed", "returned")
    assert p.failure_reason == "Your bank returned this payment after it cleared: insufficient funds."
    out = moves(contract, "out_reversal").get()
    assert out.status == "succeeded" and account_balance(contract) == 0 and held.moved_minor(contract) == 0
    assert notifications_for(contract.investor, "payment.returned").count() == 1
    assert notifications_for(contract.founder, "payment.returned").count() == 1
    assert notifications_for(admin, "payment.returned").count() == 1
    assert status(contract) == "PARTIALLY_FUNDED" and not contract.__class__.objects.get(pk=contract.pk).on_hold


def test_fund_t53_return_after_contract_moved_on_or_into_negative(dcc, admin):
    moved_on = make_contract(dcc)
    pay(dcc, moved_on)
    versions = moved_on.transitions.count()
    return_payment(dcc, moved_on)
    reloaded = moved_on.__class__.objects.get(pk=moved_on.pk)
    assert reloaded.status == "COOLING_OFF" and reloaded.on_hold and reloaded.hold_source == "funding"
    assert moved_on.transitions.exclude(event="hold_set").count() == versions  # a hold row, no status change
    assert moved_on.transitions.filter(event="hold_set").count() == 1
    assert notifications_for(admin, "contract.held").count() == 1

    negative = make_contract(dcc, phased(4_000_000, 6_000_000))
    pay(dcc, negative, 1)
    hp = held_payment(negative)
    founder = ledger.account("founder_payable", ("contract", negative.pk))
    ledger.post(
        "release",
        ("test", None),
        [(hp.ledger_account, -1_000), (founder, 1_000)],
        "t53-release",
        contract_id=negative.pk,
    )
    return_payment(dcc, negative)
    reloaded = negative.__class__.objects.get(pk=negative.pk)
    assert held.balance(negative) == -1_000
    assert reloaded.status == "PARTIALLY_FUNDED" and reloaded.on_hold


def test_fund_t54_replays_change_nothing(dcc, admin):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000))
    pay(dcc, contract, 1)
    return_payment(dcc, contract)
    event = OutboxEvent.objects.get(type="payment.return_received")
    assert returns.handle_return(dict(event.payload)) == "return_applied"  # already handled, nothing done
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="return_reversal").count() == 1
    assert moves(contract, "out_reversal").count() == 1

    p = issue(dcc, contract, 1)
    send_event(dcc, "payment_request.succeeded", success_data(contract, p, amount_minor=1))
    parked = OutboxEvent.objects.get(type="payment.event_unapplied")
    assert unmatched.park(dict(parked.payload)).pk == UnmatchedPayment.objects.get().pk
    assert UnmatchedPayment.objects.count() == 1
    assert notifications_for(admin, "payment.unmatched").count() == 1


def test_fund_t55_admin_resolves_unmatched_payments(dcc, admin):
    contract = make_contract(dcc)
    old = issue(dcc, contract)
    FundingPhase.objects.filter(pk=old.pk).update(request_expires_at=timezone.now())
    issue(dcc, contract)
    send_event(dcc, "payment_request.succeeded", success_data(contract, old))  # superseded, right amount
    send_event(dcc, "payment_request.succeeded", success_data(contract, old, amount_minor=5))  # wrong amount
    zero = success_data(contract, old, amount_minor=0)
    zero["metadata"] = {**zero["metadata"], "phase_id": str(uuid.uuid4())}
    send_event(dcc, "payment_request.succeeded", zero)
    right = UnmatchedPayment.objects.get(reason="superseded_request")
    wrong = UnmatchedPayment.objects.get(reason="amount_mismatch")
    empty = UnmatchedPayment.objects.get(reason="unknown_reference")

    with pytest.raises(DomainError) as exc:
        unmatched.apply_to_phase(wrong, phase(contract), actor=admin, reason=REASON)
    assert (exc.value.status, exc.value.code) == (422, "cannot_apply")

    with dcc(execute=True):
        applied = unmatched.apply_to_phase(right, phase(contract), actor=admin, reason=REASON)
    drain(dcc)
    assert applied.status == "applied" and phase(contract).status == "paid" and status(contract) == "COOLING_OFF"
    again = unmatched.apply_to_phase(right, phase(contract), actor=admin, reason=REASON)
    assert again.status == "applied"
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="payment_in").count() == 1
    assert held.balance(contract) == 10_000_000

    with pytest.raises(DomainError) as money:
        unmatched.dismiss(wrong, actor=admin, reason=REASON)
    assert (money.value.status, money.value.code) == (422, "cannot_dismiss")
    assert unmatched.dismiss(empty, actor=admin, reason=REASON).status == "dismissed"


def test_fund_t74_returned_phase_can_be_paid_again_after_cooling_off(dcc, admin):
    """Regression for module check P04: after an ACH return put a COOLING_OFF contract on hold, the investor can pay
    the returned phase again (only while the return hold is the only hold); no CNTR transition, no false alert."""
    contract = make_contract(dcc)
    paid = pay(dcc, contract)
    with dcc(execute=True):
        fake_payments.simulate_ach_return(paid.payment_request_ref)
    drain(dcc)
    assert status(contract) == "COOLING_OFF" and phase(contract).failure_kind == "returned"
    alerts_before = notifications_for(admin, "transfer.failed").count()

    other = contract.__class__.objects.get(pk=contract.pk)
    from crowdraise import contracts
    from crowdraise.contracts.transitions import Actor

    contracts.set_hold(other, "admin", "Reviewing the account.", Actor.admin(admin))
    with pytest.raises(DomainError) as refused:
        issue(dcc, contract)
    assert refused.value.code == "invalid_status_transition"  # another hold: no repay
    contracts.clear_hold(
        contract.__class__.objects.get(pk=contract.pk), Actor.admin(admin), "Admin review done.", source="admin"
    )

    repaid = pay(dcc, contract)
    assert repaid.status == "paid" and repaid.failure_kind is None
    from crowdraise.payments.models import PaymentEvent

    assert PaymentEvent.objects.filter(result="applied_repaid").count() == 1
    assert status(contract) == "COOLING_OFF" and contract.__class__.objects.get(pk=contract.pk).on_hold
    assert held.balance(contract) == 10_000_000 == account_balance(contract)
    assert notifications_for(admin, "transfer.failed").count() == alerts_before
    assert not contract.transitions.filter(event="lump_sum_paid").count() > 1
