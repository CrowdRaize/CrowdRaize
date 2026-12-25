# mypy: ignore-errors
"""FUND-T56 … FUND-T63: phase reminders and overdue default (FUND-F08). docs/12-fund/tests/README.md §5."""

from datetime import timedelta

import pytest
import time_machine
from django.utils import timezone

from crowdraise import contracts
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import deadlines
from crowdraise.funding.models import FundingPhase, Refund
from crowdraise.funding.tests.support import (
    drain,
    issue,
    make_contract,
    notifications_for,
    pay,
    phase,
    phased,
    run_deadlines,
    status,
)
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.providers import testing as provider_testing

pytestmark = pytest.mark.django_db
MINUTE = timedelta(minutes=1)


def reminders(contract):
    return notifications_for(contract.investor, "phase.due_reminder").count()


def defaults(contract):
    return contract.transitions.filter(event="funding_defaulted").count()


def test_fund_t56_each_reminder_once(dcc):
    contract = make_contract(dcc)
    p = phase(contract)
    start = deadlines.due_day_start(p)
    for when in (start - timedelta(days=3), start - timedelta(days=1), p.due_at):
        run_deadlines(dcc, when)
        run_deadlines(dcc, when)  # a repeated run sends nothing new
    assert reminders(contract) == 3
    assert phase(contract).reminders_sent == ["d-3", "d-1", "d0"]
    assert phase(contract).status == "instructions_sent"


def test_fund_t57_late_opening_sends_one_reminder(dcc):
    contract = make_contract(dcc)
    p = phase(contract)
    now = p.due_at - timedelta(hours=12)
    day = deadlines.due_day_start(p)
    reached = [key for key, days in (("d-3", 3), ("d-1", 1), ("d0", 0)) if now >= day - timedelta(days=days)]
    run_deadlines(dcc, now)
    run_deadlines(dcc, now + MINUTE)
    assert reminders(contract) == 1
    assert phase(contract).reminders_sent == reached and {"d-3", "d-1"} <= set(reached)


def test_fund_t58_overdue_one_minute_after_due(dcc):
    contract = make_contract(dcc)
    p = phase(contract)
    run_deadlines(dcc, p.due_at + MINUTE)
    run_deadlines(dcc, p.due_at + 2 * MINUTE)
    assert phase(contract).status == "overdue" and status(contract) == "AWAITING_FUNDING"
    assert notifications_for(contract.investor, "phase.overdue").count() == 1
    assert notifications_for(contract.founder, "phase.overdue").count() == 1


def test_fund_t59_default_after_grace(dcc):
    contract = make_contract(dcc)
    p = phase(contract)
    run_deadlines(dcc, p.due_at + timedelta(days=7))
    assert status(contract) == "AWAITING_FUNDING"
    run_deadlines(dcc, p.due_at + timedelta(days=7) + MINUTE)
    assert status(contract) == "TERMINATED" and defaults(contract) == 1
    changed = OutboxEvent.objects.get(
        type="contract.state_changed", payload__contract_id=str(contract.pk), payload__event="funding_defaulted"
    )
    inner = changed.payload["payload"]
    assert inner["phase_seq"] == 1 and inner["refund"] == "remaining" and inner["reason"] == "funding_default"

    two = make_contract(dcc, phased(4_000_000, 6_000_000), open_all=True)
    issue(dcc, two, 2)
    past = timezone.now() - timedelta(days=9)
    FundingPhase.objects.filter(contract=two).update(due_at=past)
    stats = run_deadlines(dcc, timezone.now())
    assert status(two) == "TERMINATED" and defaults(two) == 1 and stats.defaulted == 1
    assert set(FundingPhase.objects.filter(contract=two).values_list("status", flat=True)) == {"cancelled"}


@pytest.mark.parametrize(("days", "terminated"), [(3, False), (11, True)])
def test_fund_t60_ach_processing_pauses_default(dcc, days, terminated):
    contract = make_contract(dcc)
    p = phase(contract)
    with dcc(execute=True):
        fake_payments.simulate_processing(p.payment_request_ref)
    drain(dcc)
    now = p.due_at + timedelta(days=7, minutes=1)
    FundingPhase.objects.filter(pk=p.pk).update(payment_started_at=now - timedelta(days=days))
    run_deadlines(dcc, now)
    assert (status(contract) == "TERMINATED") is terminated
    if not terminated:
        assert phase(contract).status == "instructions_sent"  # clocks paused: not even overdue


def test_fund_t61_hold_resume_and_switch(dcc, admin, monkeypatch):
    contract = make_contract(dcc)
    FundingPhase.objects.filter(contract=contract).update(due_at=timezone.now() - timedelta(days=10))
    contracts.set_hold(contract, "funding", "Checking the investor's bank details.", Actor.admin(admin))
    stats = run_deadlines(dcc, timezone.now())
    assert (
        stats.paused == 1 and phase(contract).status == "instructions_sent" and status(contract) == "AWAITING_FUNDING"
    )

    cleared_at = timezone.now()
    with dcc(execute=True):
        contracts.clear_hold(Contract.objects.get(pk=contract.pk), Actor.admin(admin), "Bank details are fine.")
    drain(dcc)
    resume = phase(contract).timer_resume_at
    assert resume is not None and resume >= cleared_at + timedelta(hours=48)
    run_deadlines(dcc, cleared_at + timedelta(hours=47))
    assert status(contract) == "AWAITING_FUNDING"
    run_deadlines(dcc, resume + MINUTE)
    assert status(contract) == "TERMINATED"

    switched = make_contract(dcc)
    FundingPhase.objects.filter(contract=switched).update(due_at=timezone.now() - timedelta(days=10))
    monkeypatch.setenv("PROVIDER_PAYMENTS", "real")
    provider_testing.reset()
    stats = run_deadlines(dcc, timezone.now())
    assert (
        stats.paused == 1 and phase(switched).status == "instructions_sent" and status(switched) == "AWAITING_FUNDING"
    )


def test_fund_t62_paid_while_overdue_inside_grace(dcc):
    contract = make_contract(dcc)
    p = phase(contract)
    run_deadlines(dcc, p.due_at + MINUTE)
    assert phase(contract).status == "overdue"
    paid = pay(dcc, contract)
    assert paid.status == "paid" and status(contract) == "COOLING_OFF"
    run_deadlines(dcc, p.due_at + timedelta(days=8))
    assert status(contract) == "COOLING_OFF" and defaults(contract) == 0


def test_fund_t63_thirty_day_sweep_matches_the_model(dcc):
    """Every 6 hours for 30 days with the clock moved: reminders d-3, d-1, d0; overdue after D; default after
    D + 7 days; nothing after that (diagram in fund-module.md)."""
    start = timezone.now()
    contract = make_contract(dcc)
    p = phase(contract)
    timeline = []
    for step in range(1, 30 * 4 + 1):
        now = start + timedelta(hours=6 * step)
        with time_machine.travel(now, tick=False):
            run_deadlines(dcc, now)
        timeline.append((now, phase(contract).status, status(contract), reminders(contract)))
    for now, phase_status, contract_status, sent in timeline:
        if now <= p.due_at:
            assert (phase_status, contract_status) == ("instructions_sent", "AWAITING_FUNDING")
        elif now <= deadlines.default_at(p):
            assert (phase_status, contract_status) == ("overdue", "AWAITING_FUNDING")
            assert sent == 3
        else:
            assert (phase_status, contract_status) == ("cancelled", "TERMINATED")
    assert reminders(contract) == 3 and defaults(contract) == 1
    assert notifications_for(contract.investor, "phase.overdue").count() == 1
    assert Refund.objects.filter(contract=contract).count() == 0  # nothing was paid, nothing to give back
