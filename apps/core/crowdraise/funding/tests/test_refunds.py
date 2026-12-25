# mypy: ignore-errors
"""FUND-T64 … FUND-T73: refunds (FUND-F09). docs/12-fund/tests/README.md §6."""

import uuid
from datetime import timedelta

import pytest
from django.db import transaction
from django.utils import timezone
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crowdraise import ledger
from crowdraise.contracts.models import Contract
from crowdraise.funding import held, refunds, retries
from crowdraise.funding.models import FundingPhase, MoneyRetryRequest, Refund, UnmatchedPayment
from crowdraise.funding.tests.support import (
    account_balance,
    api,
    drain,
    emit_state,
    held_payment,
    issue,
    make_contract,
    make_investor,
    notifications_for,
    pay,
    phase,
    phased,
    run_deadlines,
    status,
    terminate,
)
from crowdraise.ledger.models import JournalEntry
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db
REASON = "Bank is reachable again, refund once more."


def refund_entries(contract):
    return JournalEntry.objects.filter(contract_id=contract.pk, kind="refund")


def test_fund_t64_terminating_a_paid_lump_sum_refunds_everything(dcc, admin):
    contract = make_contract(dcc)
    p = pay(dcc, contract)
    terminate(dcc, contract, admin)
    refund = Refund.objects.get(contract=contract)
    assert (refund.amount_minor, refund.platform_fee_refunded_minor, refund.total_refunded_minor) == (
        10_000_000,
        100_000,
        10_100_000,
    )
    assert refund.status == "succeeded" and refund.reason == "termination"
    lines = sorted((x.account.kind, x.amount_minor) for x in refund.journal_entry.postings.select_related("account"))
    assert lines == sorted(
        [("held_payments", -10_000_000), ("platform_fees", -100_000), ("provider_clearing", 10_100_000)]
    )
    p.refresh_from_db()
    assert held.balance(contract) == 0 and p.status == "refunded" and p.fee_refunded_minor == 100_000
    assert held_payment(contract).status == "closed"
    assert fake_payments.payment_request(p.payment_request_ref)["refunded_minor"] == 10_100_000
    assert notifications_for(contract.investor, "refund.completed").count() == 1
    assert notifications_for(contract.founder, "refund.completed").count() == 1


def test_fund_t65_partial_refund_newest_first(dcc):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000), open_all=True)
    pay(dcc, contract, 1)
    pay(dcc, contract, 2)
    with dcc(execute=True):
        rows = refunds.refund_amount(contract, 7_000_000, "admin", idempotency_key="t65")
    drain(dcc)
    assert [(r.phase.seq, r.amount_minor, r.platform_fee_refunded_minor) for r in rows] == [
        (2, 6_000_000, 60_000),
        (1, 1_000_000, 10_000),
    ]
    assert set(Refund.objects.filter(contract=contract).values_list("status", flat=True)) == {"succeeded"}
    with dcc(execute=True):
        again = refunds.refund_amount(contract, 7_000_000, "admin", idempotency_key="t65")
    assert sorted(r.pk for r in again) == sorted(r.pk for r in rows)
    assert Refund.objects.filter(contract=contract).count() == 2 and refund_entries(contract).count() == 2
    with pytest.raises(DomainError) as exc:
        refunds.refund_amount(contract, 3_000_001, "admin", idempotency_key="t65-big")
    assert (exc.value.status, exc.value.code) == (422, "refund_exceeds_held_balance")
    assert held.balance(contract) == 3_000_000
    statuses = dict(FundingPhase.objects.filter(contract=contract).values_list("seq", "refunded_minor"))
    assert statuses == {1: 1_000_000, 2: 6_000_000}


def test_fund_t66_default_refunds_only_paid_phases(dcc):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000), open_all=True)
    pay(dcc, contract, 1)
    issue(dcc, contract, 2)
    FundingPhase.objects.filter(contract=contract, seq=2).update(due_at=timezone.now() - timedelta(days=9))
    run_deadlines(dcc, timezone.now())
    assert status(contract) == "TERMINATED"
    rows = list(Refund.objects.filter(contract=contract).values_list("phase__seq", "amount_minor", "reason", "status"))
    assert rows == [(1, 4_000_000, "failed_funding", "succeeded")]
    assert held.balance(contract) == 0 and phase(contract, 2).status == "cancelled"


def test_fund_t67_nothing_held_nothing_refunded(dcc, admin):
    contract = make_contract(dcc)
    pay(dcc, contract)
    hp = held_payment(contract)
    founder = ledger.account("founder_payable", ("contract", contract.pk))
    ledger.post(
        "release",
        ("test", None),
        [(hp.ledger_account, -10_000_000), (founder, 10_000_000)],
        "t67-release",
        contract_id=contract.pk,
    )
    terminate(dcc, contract, admin)
    assert Refund.objects.filter(contract=contract).count() == 0
    assert held_payment(contract).status == "closed"


@pytest.mark.parametrize(
    ("event", "inner", "reason"),
    [
        ("terminated_mutual", {"refund": "remaining", "reason": "Both sides agreed to end it."}, "termination"),
        ("terminated_admin", {"refund": "remaining", "reason": "Ended by an admin."}, "termination"),
        ("funding_defaulted", {"refund": "remaining", "phase_seq": 1}, "failed_funding"),
        (
            "dispute_resolved_terminate",
            {"refund": "full", "dispute_kind": "cooling_off_cancellation"},
            "cooling_off_cancellation",
        ),
        ("dispute_resolved_terminate", {"refund": "full", "dispute_kind": "breach"}, "dispute_decision"),
    ],
)
def test_fund_t68_reason_mapping(dcc, event, inner, reason):
    contract = make_contract(dcc)
    pay(dcc, contract)
    before = status(contract)
    Contract.objects.filter(pk=contract.pk).update(status="TERMINATED")
    emit_state(dcc, contract, "TERMINATED", before, event, payload=inner)
    refund = Refund.objects.get(contract=contract)
    assert refund.reason == reason and refund.status == "succeeded"


def test_fund_t68_refund_none_keeps_the_money(dcc):
    contract = make_contract(dcc)
    pay(dcc, contract)
    Contract.objects.filter(pk=contract.pk).update(status="TERMINATED")
    emit_state(dcc, contract, "TERMINATED", "COOLING_OFF", "terminated_admin", payload={"refund": "none"})
    assert Refund.objects.filter(contract=contract).count() == 0 and held.balance(contract) == 10_000_000


def test_fund_t69_provider_failures(dcc, admin, settings, monkeypatch):
    from crowdraise.funding.tasks import execute_refund_task

    delays = []
    original = execute_refund_task.apply_async

    def spy(*args, **kwargs):
        delays.append(kwargs.get("countdown"))
        return original(*args, **kwargs)

    monkeypatch.setattr(execute_refund_task, "apply_async", spy)
    once = make_contract(dcc)
    pay(dcc, once)
    fake_payments.fail_next("refund", times=1)
    terminate(dcc, once, admin)
    refund = Refund.objects.get(contract=once)
    assert refund.status == "succeeded" and refund.attempts == 1
    assert [d for d in delays if d] == [settings.MONEY_RETRY_DELAY_SECONDS]  # first try at once, retry after the delay
    assert refund_entries(once).count() == 1

    twice = make_contract(dcc)
    pay(dcc, twice)
    fake_payments.fail_next("refund", times=2)
    terminate(dcc, twice, admin)
    refund = Refund.objects.get(contract=twice)
    request = MoneyRetryRequest.objects.get(ref_id=refund.pk)
    assert refund.status == "failed" and request.kind == "refund" and request.status == "awaiting_confirmation"
    assert refund_entries(twice).count() == 0 and held.balance(twice) == 10_000_000
    assert notifications_for(admin, "transfer.failed").count() >= 1
    with dcc(execute=True):
        retries.confirm(request, actor=admin, reason=REASON)
    drain(dcc)
    refund.refresh_from_db()
    assert refund.status == "succeeded" and refund_entries(twice).count() == 1 and held.balance(twice) == 0
    with pytest.raises(DomainError):
        retries.confirm(MoneyRetryRequest.objects.get(pk=request.pk), actor=admin, reason=REASON)
    assert refund_entries(twice).count() == 1


def test_fund_t70_refund_comes_out_of_the_financial_account(dcc):
    contract = make_contract(dcc)
    pay(dcc, contract)
    assert account_balance(contract) == 10_000_000
    with dcc(execute=True):
        [refund] = refunds.refund_amount(contract, 2_500_000, "admin", idempotency_key="t70")
    drain(dcc)
    refund.refresh_from_db()
    assert refund.moved_back_minor == 2_500_000
    assert account_balance(contract) == 7_500_000
    assert held.moved_minor(contract) == 7_500_000 == held.balance(contract) == held.releasable_minor(contract)


def test_fund_t71_refund_list(dcc, admin, stranger):
    contract = make_contract(dcc)
    url = f"/api/v1/contracts/{contract.pk}/refunds"
    empty = api(contract.investor).get(url)
    assert empty.status_code == 200 and empty.json() == {"results": [], "next_cursor": None}
    pay(dcc, contract)
    terminate(dcc, contract, admin)
    investor_row = api(contract.investor).get(url).json()["results"][0]
    assert investor_row["amount_minor"] == 10_000_000
    assert investor_row["platform_fee_refunded_minor"] == 100_000 and investor_row["total_refunded_minor"] == 10_100_000
    assert investor_row["status"] == "succeeded" and investor_row["reason"] == "termination"
    founder_row = api(contract.founder).get(url).json()["results"][0]
    assert founder_row["amount_minor"] == 10_000_000
    assert founder_row["platform_fee_refunded_minor"] is None and founder_row["total_refunded_minor"] is None
    hidden = api(stranger).get(url)
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "not_found")
    assert api(admin, admin=True).get(url).status_code == 200


def test_fund_t72_refund_unmatched(dcc, admin):
    contract = make_contract(dcc)
    old = issue(dcc, contract)
    FundingPhase.objects.filter(pk=old.pk).update(request_expires_at=timezone.now())
    issue(dcc, contract)
    with dcc(execute=True):
        fake_payments.simulate_success(old.payment_request_ref)  # the old request was paid anyway: superseded
    drain(dcc)
    item = UnmatchedPayment.objects.get(reason="superseded_request")
    entries = JournalEntry.objects.count()
    with dcc(execute=True):
        refund = refunds.refund_unmatched(item, actor=admin, reason="Paid the old request, give it back.")
    item.refresh_from_db()
    assert refund.status == "succeeded" and refund.phase_id is None
    assert refund.amount_minor == old.amount_due_minor and item.status == "refunded"
    assert JournalEntry.objects.count() == entries
    assert fake_payments.payment_request(old.payment_request_ref)["refunded_minor"] == old.amount_due_minor
    assert held.balance(contract) == 0


OPS = st.lists(
    st.tuples(st.sampled_from(["pay", "release", "refund"]), st.integers(1, 3), st.integers(1, 6_000_000)),
    min_size=1,
    max_size=8,
)


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=OPS)
def test_fund_t73_refunds_never_exceed_what_was_paid(dcc, ops):
    contract = make_contract(dcc, phased(2_000_000, 3_000_000, 5_000_000), open_all=True, investor=make_investor())
    hp = held_payment(contract)
    founder = ledger.account("founder_payable", ("contract", contract.pk))
    for number, (op, seq, amount) in enumerate(ops):
        if op == "pay" and phase(contract, seq).status != "paid":
            pay(dcc, contract, seq)
        elif op == "release":
            room = held.balance(contract)
            if room > 0:
                take = min(amount, room)
                with transaction.atomic():
                    ledger.post(
                        "release",
                        ("test", None),
                        [(hp.ledger_account, -take), (founder, take)],
                        f"t73:{uuid.uuid4()}",
                        contract_id=contract.pk,
                    )
        elif op == "refund":
            try:
                with dcc(execute=True):
                    refunds.refund_amount(contract, amount, "admin", idempotency_key=f"t73:{contract.pk}:{number}")
            except DomainError as exc:
                assert exc.code in ("refund_exceeds_held_balance", "refund_unallocated")
            drain(dcc)
        assert held.balance(contract) >= 0
        for p in FundingPhase.objects.filter(contract=contract):
            assert 0 <= p.refunded_minor <= p.amount_minor and 0 <= p.fee_refunded_minor <= p.investor_fee_minor
        paid = sum(p.amount_minor for p in FundingPhase.objects.filter(contract=contract, paid_at__isnull=False))
        done = Refund.objects.filter(contract=contract, status="succeeded")
        assert sum(r.amount_minor for r in done) <= paid
        fees_paid = sum(
            p.investor_fee_minor for p in FundingPhase.objects.filter(contract=contract, paid_at__isnull=False)
        )
        assert sum(r.platform_fee_refunded_minor for r in done) <= fees_paid
