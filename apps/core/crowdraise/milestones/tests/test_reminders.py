# mypy: ignore-errors
"""MILE-T41 … MILE-T45: due reminders and overdue flags (F06)."""

from datetime import timedelta

import pytest

from crowdraise.milestones import outcomes
from crowdraise.milestones.models import Milestone
from crowdraise.milestones.tests.support import (
    active_contract,
    api,
    milestone,
    notifications_for,
    raise_dispute,
    reject,
    released,
    run_sweeps,
    set_applying,
    submitted,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


def _flag(contract):
    response = api(contract.investor).get(f"/api/v1/contracts/{contract.pk}")
    assert response.status_code == 200, response.content
    return response.json()["has_overdue_milestone"]


def test_mile_t41_due_reminder_once(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = milestone(contract)
    time_machine.move_to(m.due_at - timedelta(days=2))
    run_sweeps(dcc)
    run_sweeps(dcc)
    assert notifications_for(contract.founder, "milestone.due").count() == 1
    assert notifications_for(contract.investor, "milestone.due").count() == 0


def test_mile_t42_overdue_flag_once(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = milestone(contract)
    assert _flag(contract) is False
    time_machine.move_to(m.due_at + timedelta(minutes=1))
    run_sweeps(dcc)
    run_sweeps(dcc)
    for user in (contract.founder, contract.investor):
        assert notifications_for(user, "milestone.overdue").count() == 1
    assert milestone(contract).overdue_flagged_at is not None
    assert _flag(contract) is True


def test_mile_t43_released_before_due(dcc, time_machine):
    contract = active_contract(dcc, (10_000_000,))
    m = released(dcc, contract, 1)
    time_machine.move_to(m.due_at + timedelta(minutes=1))
    run_sweeps(dcc)
    assert notifications_for(contract.founder, "milestone.overdue").count() == 0
    assert notifications_for(contract.investor, "milestone.overdue").count() == 0
    assert _flag(contract) is False


def test_mile_t44_submitted_but_past_due(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = milestone(contract)
    time_machine.move_to(m.due_at - timedelta(days=1))
    submitted(dcc, contract)
    time_machine.move_to(m.due_at + timedelta(minutes=1))
    run_sweeps(dcc)
    [founder_note] = notifications_for(contract.founder, "milestone.overdue")
    [investor_note] = notifications_for(contract.investor, "milestone.overdue")
    assert "investor's decision is pending" in founder_note.body
    assert "waiting for your decision" in investor_note.body


def test_mile_t45_extension_resets_reminders(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = milestone(contract)
    time_machine.move_to(m.due_at - timedelta(days=1))
    run_sweeps(dcc)
    assert reject(dcc, submitted(dcc, contract)).status_code == 200
    time_machine.move_to(m.due_at + timedelta(minutes=1))
    run_sweeps(dcc)
    assert notifications_for(contract.founder, "milestone.due").filter(payload__milestone_id=str(m.pk)).count() == 1
    assert notifications_for(contract.founder, "milestone.overdue").filter(payload__milestone_id=str(m.pk)).count() == 1
    dispute = raise_dispute(dcc, "milestone", milestone(contract), contract.founder)
    new_due = m.due_at + timedelta(days=30)
    dispute = set_applying(dispute, "extension", new_due_at=new_due)
    with dcc(execute=True):
        outcomes.apply_outcome(milestone(contract), "extension", None, dispute)
    m = Milestone.objects.get(pk=m.pk)
    assert m.status == "pending" and m.due_at == new_due
    assert m.due_reminded_at is None and m.overdue_flagged_at is None
    from crowdraise.milestones.tests.support import close_dispute

    close_dispute(dispute)
    time_machine.move_to(new_due - timedelta(days=2))
    run_sweeps(dcc)
    time_machine.move_to(new_due + timedelta(minutes=1))
    run_sweeps(dcc)
    run_sweeps(dcc)
    mine = {"payload__milestone_id": str(m.pk)}  # milestone 2 falls due on the same day; count only milestone 1
    assert notifications_for(contract.founder, "milestone.due").filter(**mine).count() == 2
    assert notifications_for(contract.founder, "milestone.overdue").filter(**mine).count() == 2
    assert notifications_for(contract.investor, "milestone.overdue").filter(**mine).count() == 2
