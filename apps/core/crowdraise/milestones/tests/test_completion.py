# mypy: ignore-errors
"""MILE-T46 … MILE-T50: contract completion (F07)."""

from datetime import UTC, datetime, time, timedelta

import pytest

from crowdraise import contracts
from crowdraise.audit.models import AuditLog
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.disputes.models import Dispute
from crowdraise.funding.models import HeldPayment
from crowdraise.milestones import completion
from crowdraise.milestones.models import Milestone, StatementSnapshot
from crowdraise.milestones.tests.support import (
    active_contract,
    admin,
    drain,
    notifications_for,
    released,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


def _evaluate(dcc, contract):
    with dcc(execute=True):
        result = completion.evaluate(contract.pk)
    drain(dcc)
    return result


def _after_term(time_machine, contract):
    contract.refresh_from_db()
    time_machine.move_to(datetime.combine(contract.term_end_date, time(12), tzinfo=UTC) + timedelta(days=1))


def test_mile_t46_completes_after_term_end(dcc, time_machine):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    released(dcc, contract, 2)
    assert _evaluate(dcc, contract) == "term_not_ended"
    _after_term(time_machine, contract)
    assert _evaluate(dcc, contract) == "completed"
    contract.refresh_from_db()
    assert contract.status == "COMPLETED"
    snapshot = StatementSnapshot.objects.get(contract=contract)
    assert snapshot.data["released_gross_minor"] == 10_000_000 and snapshot.data["held_balance_minor"] == 0
    assert HeldPayment.objects.get(contract=contract).status == "closed"
    assert AuditLog.objects.filter(action="contract.completed_by_milestones", target_id=str(contract.pk)).count() == 1


def test_mile_t47_milestone_still_open(dcc, time_machine):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    _after_term(time_machine, contract)
    assert _evaluate(dcc, contract) == "milestones_open"
    assert Contract.objects.get(pk=contract.pk).status == "ACTIVE"


def test_mile_t48_stray_held_balance(dcc, time_machine):
    watcher = admin(["monitoring"])
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    Milestone.objects.filter(contract=contract, seq=2).update(status="released")  # money never left
    _after_term(time_machine, contract)
    assert _evaluate(dcc, contract) == "held_balance_nonzero"
    assert _evaluate(dcc, contract) == "held_balance_nonzero"
    assert notifications_for(watcher, "transfer.failed").count() == 1
    assert Contract.objects.get(pk=contract.pk).status == "ACTIVE"
    assert not StatementSnapshot.objects.filter(contract=contract).exists()


def test_mile_t49_hold_or_dispute_at_completion(dcc, time_machine):
    held = active_contract(dcc)
    disputed = active_contract(dcc)
    for contract in (held, disputed):
        released(dcc, contract, 1)
        released(dcc, contract, 2)
    with dcc(execute=True):
        contracts.set_hold(held, "admin", "Checking the closing documents.", Actor.admin(admin(["contracts"])))
    drain(dcc)
    Dispute.objects.create(
        subject_type="contract",
        subject_id=disputed.pk,
        contract=disputed,
        freezes_contract=True,
        raised_by=disputed.investor,
        other_party=disputed.founder,
        kind="standard",
        reason="The founder stopped answering about the launch.",
        currency="USD",
    )
    _after_term(time_machine, held)
    assert _evaluate(dcc, held) == "on_hold"
    assert _evaluate(dcc, disputed) == "dispute_open"
    assert Contract.objects.filter(pk__in=[held.pk, disputed.pk], status="ACTIVE").count() == 2


def test_mile_t50_completed_contract_is_left_alone(dcc, time_machine):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    released(dcc, contract, 2)
    _after_term(time_machine, contract)
    assert _evaluate(dcc, contract) == "completed"
    audit_rows = AuditLog.objects.count()
    snapshot = StatementSnapshot.objects.get(contract=contract)
    assert _evaluate(dcc, contract) == "not_active"
    assert AuditLog.objects.count() == audit_rows
    assert StatementSnapshot.objects.get(contract=contract).updated_at == snapshot.updated_at
