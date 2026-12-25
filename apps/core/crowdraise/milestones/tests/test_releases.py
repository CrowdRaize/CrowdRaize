# mypy: ignore-errors
"""MILE-T26 … MILE-T40: release execution with authorization and payouts (F05)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crowdraise import contracts, ledger
from crowdraise.accounts import status as account_status
from crowdraise.contracts.models import Contract, ContractTransition, ReleaseAuthorization
from crowdraise.contracts.transitions import Actor
from crowdraise.funding import fees, retries
from crowdraise.funding import held as held_mod
from crowdraise.funding.models import MoneyRetryRequest
from crowdraise.funding.tests.support import account_balance
from crowdraise.ledger.models import JournalEntry, Posting
from crowdraise.milestones import payouts, releases
from crowdraise.milestones.models import Milestone, Payout, Release
from crowdraise.milestones.tests.support import (
    active_contract,
    admin,
    api,
    approve,
    drain,
    make_contract,
    milestone,
    notifications_for,
    onboarded,
    pay,
    released,
    run_sweeps,
    submitted,
    terms,
    to_active,
)
from crowdraise.payments.testing import _state, fake_payments

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
CONFIRM = "Processor is back, trying the transfer again."


def _release(contract, seq=1):
    return Release.objects.get(milestone=milestone(contract, seq), dispute_id__isnull=True)


def _calls(method):
    return [c for c in _state().items("calls") if c["method"] == method]


def _postings(entry):
    return sorted(
        (p.account.kind, p.amount_minor) for p in Posting.objects.filter(entry=entry).select_related("account")
    )


def _pay_out(dcc, release):
    payout = Payout.objects.get(release=release)
    with dcc(execute=True):
        fake_payments.simulate_payout_paid(payout.provider_ref)
    drain(dcc)
    payout.refresh_from_db()
    return payout


def test_mile_t26_approval_releases_milestone_one(dcc):
    contract = active_contract(dcc)
    m = released(dcc, contract, 1)
    rel = _release(contract)
    assert (rel.gross_minor, rel.fee_minor, rel.net_minor) == (5_000_000, 50_000, 4_950_000)
    assert rel.status == "transferred" and rel.transfer_ref and rel.fee_move_ref
    assert m.status == "released" and m.released_amount_minor == 5_000_000
    assert _postings(rel.journal_entry) == [
        ("founder_payable", 4_950_000),
        ("held_payments", -5_000_000),
        ("platform_fees", 50_000),
    ]
    assert rel.journal_entry.kind == "release" and rel.journal_entry.contract_id == contract.pk
    auth = ReleaseAuthorization.objects.get(pk=rel.authorization_id)
    assert auth.consumed_at is not None and auth.amount_minor == 5_000_000 and auth.dispute_id is None
    assert ContractTransition.objects.filter(contract=contract, event="milestone_approved").count() == 1
    assert len(_calls("transfer_to_connected_account")) == 1
    assert len([c for c in _calls("move_from_financial_account") if c["kwargs"]["amount_minor"] == 50_000]) == 1
    assert Payout.objects.get(release=rel).status == "sent"
    assert notifications_for(contract.founder, "release.completed").count() == 1
    assert notifications_for(contract.investor, "release.completed").count() == 1
    assert account_balance(contract) == 5_000_000


def test_mile_t27_payout_paid(dcc):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    rel = _release(contract)
    payout = _pay_out(dcc, rel)
    rel.refresh_from_db()
    assert payout.status == "paid" and payout.paid_at and rel.status == "paid_out"
    assert payout.journal_entry.kind == "payout"
    assert _postings(payout.journal_entry) == [("founder_payable", -4_950_000), ("provider_clearing", 4_950_000)]
    founder_payable = ledger.account("founder_payable", ("user", contract.founder_id), "USD")
    assert ledger.balance(founder_payable) == 0


def test_mile_t28_both_milestones_paid(dcc):
    contract = active_contract(dcc)
    for seq in (1, 2):
        released(dcc, contract, seq)
        _pay_out(dcc, _release(contract, seq))
    assert held_mod.balance(contract) == 0
    assert fees.collected(contract).founder_minor == 100_000
    assert account_balance(contract) == 0


def test_mile_t29_fee_rounding_three_milestones(dcc):
    contract = active_contract(dcc, (3_333_333, 3_333_333, 3_333_334))
    for seq in (1, 2, 3):
        released(dcc, contract, seq)
    rows = list(Release.objects.filter(contract=contract).order_by("milestone__seq"))
    assert [r.fee_minor for r in rows] == [33_333, 33_333, 33_333]
    assert sum(r.net_minor + r.fee_minor for r in rows) == 10_000_000
    assert held_mod.balance(contract) == 0


@settings(
    max_examples=4,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(
    amounts=st.lists(st.integers(min_value=1, max_value=3_000_000), min_size=1, max_size=10),
    rate=st.decimals(min_value=Decimal("0.00"), max_value=Decimal("10.00"), places=2),
)
def test_mile_t30_fees_half_up_per_release(dcc, amounts, rate):
    contract = make_contract(
        dcc, terms(tuple(amounts), term_days=None), fee_rates={"investor_fee_pct": "1.00", "founder_fee_pct": f"{rate}"}
    )
    pay(dcc, contract)
    contract = to_active(dcc, contract)
    for m in Milestone.objects.filter(contract=contract).order_by("seq"):
        with dcc(execute=True):
            releases.request_release(m)
        drain(dcc)
    rows = list(Release.objects.filter(contract=contract))
    assert len(rows) == len(amounts)
    pct = fees.rates_for(contract).founder_pct
    for row in rows:
        assert row.fee_minor == fees.fee_at(row.gross_minor, pct)
        expected = int((Decimal(row.gross_minor) * pct / 100).quantize(Decimal("1"), rounding="ROUND_HALF_UP"))
        assert row.fee_minor == expected
    assert fees.collected(contract).founder_minor == sum(r.fee_minor for r in rows)
    assert held_mod.balance(contract) == 0


@pytest.mark.django_db(transaction=True)
def test_mile_t31_concurrent_release_requests(dcc):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections, transaction

    from crowdraise import events

    contract = active_contract(dcc)
    m = milestone(contract)
    Milestone.objects.filter(pk=m.pk).update(status="approved")
    barrier = Barrier(10)

    def worker():
        try:
            barrier.wait(timeout=10)
            return releases.request_release(Milestone.objects.get(pk=m.pk)).pk
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=10) as pool:
        ids = {f.result(timeout=60) for f in [pool.submit(worker) for _ in range(10)]}
    payload = {"contract_id": str(contract.pk), "milestone_id": str(m.pk), "seq": 1, "amount_minor": 5_000_000}
    for n in range(2):
        with transaction.atomic():
            events.emit("milestone.approved", payload, dedupe_key=f"test-duplicate:{m.pk}:{n}")
    drain(dcc)
    assert len(ids) == 1
    assert Release.objects.filter(milestone=m).count() == 1
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="release").count() == 1
    assert ReleaseAuthorization.objects.filter(milestone_id=m.pk, consumed_at__isnull=False).count() == 1
    assert Milestone.objects.get(pk=m.pk).released_amount_minor == 5_000_000


@pytest.mark.parametrize("state", ["DISPUTED", "on_hold", "COOLING_OFF", "TERMINATED"])
def test_mile_t32_contract_state_at_release_time(dcc, state):
    contract = active_contract(dcc)
    m = milestone(contract)
    Milestone.objects.filter(pk=m.pk).update(status="approved")
    if state == "on_hold":
        with dcc(execute=True):
            contracts.set_hold(contract, "admin", "Checking a report.", Actor.admin(admin(["contracts"])))
        drain(dcc)
    else:
        Contract.objects.filter(pk=contract.pk).update(status=state)
    with dcc(execute=True):
        rel = releases.request_release(Milestone.objects.get(pk=m.pk))
    drain(dcc)
    rel.refresh_from_db()
    assert not JournalEntry.objects.filter(contract_id=contract.pk, kind="release").exists()
    if state == "TERMINATED":
        assert rel.status == "failed" and rel.last_error == "contract_terminated"
    else:
        assert rel.status == "pending" and rel.waiting_reason.startswith("not_authorized:"), rel.waiting_reason
    assert Milestone.objects.get(pk=m.pk).released_amount_minor == 0


def test_mile_t33_funds_not_moved_yet(dcc):
    reviewer = admin(["payouts", "monitoring"])
    contract = make_contract(dcc, terms())
    fake_payments.fail_next("move_to_financial_account", times=2)
    pay(dcc, contract)
    contract = to_active(dcc, contract)
    onboarded(dcc, contract.founder)
    m = submitted(dcc, contract)
    assert approve(dcc, m).status_code == 200
    rel = _release(contract)
    assert rel.status == "pending" and rel.waiting_reason == "funds_not_moved"
    assert not JournalEntry.objects.filter(contract_id=contract.pk, kind="release").exists()
    request = MoneyRetryRequest.objects.get(kind="transfer", contract_id=contract.pk)
    with dcc(execute=True):
        retries.confirm(request, actor=reviewer, reason=CONFIRM)
    drain(dcc)
    run_sweeps(dcc)
    rel.refresh_from_db()
    assert rel.status == "transferred" and rel.waiting_reason == ""
    assert Payout.objects.get(release=rel).status == "sent"


def test_mile_t34_founder_without_payout_account(dcc):
    contract = active_contract(dcc, onboard=False)
    released(dcc, contract, 1)
    rel = _release(contract)
    assert rel.status == "posted" and rel.waiting_reason == "no_active_payout_account"
    founder_payable = ledger.account("founder_payable", ("user", contract.founder_id), "USD")
    assert ledger.balance(founder_payable) == 4_950_000
    assert not Payout.objects.filter(release=rel).exists()
    onboarded(dcc, contract.founder)
    run_sweeps(dcc)
    rel.refresh_from_db()
    assert rel.status == "transferred"
    payout = _pay_out(dcc, rel)
    assert payout.status == "paid" and ledger.balance(founder_payable) == 0


def test_mile_t35_suspended_founder(dcc):
    # A suspension also places CNTR's `suspension` hold, so a release not yet posted waits on the contract; the
    # payout-level reason shows when the release was posted before the suspension (here: no payout account yet).
    boss = admin(["accounts"])
    contract = active_contract(dcc, onboard=False)
    released(dcc, contract, 1)
    rel = _release(contract)
    assert rel.status == "posted" and rel.waiting_reason == "no_active_payout_account"
    with dcc(execute=True):
        account_status.set_status(contract.founder, "suspended", actor=boss, reason="Identity check pending.")
    drain(dcc)
    with dcc(execute=True):
        payouts.start_onboarding(contract.founder)
    drain(dcc)
    rel.refresh_from_db()
    payout = Payout.objects.get(release=rel)
    assert rel.status == "transferred"
    assert payout.status == "pending" and payout.waiting_reason == "founder_suspended"
    with dcc(execute=True):
        account_status.set_status(contract.founder, "active", actor=boss, reason="Identity check passed.")
    drain(dcc)
    payout.refresh_from_db()
    assert payout.status == "sent" and payout.waiting_reason == ""


def test_mile_t36_transfer_failures(dcc):
    reviewer = admin(["payouts"])
    once = active_contract(dcc)
    fake_payments.fail_next("transfer_to_connected_account", times=1)
    released(dcc, once, 1)
    assert _release(once).status == "transferred"
    assert not MoneyRetryRequest.objects.filter(contract_id=once.pk).exists()

    twice = active_contract(dcc)
    fake_payments.fail_next("transfer_to_connected_account", times=2)
    released(dcc, twice, 1)
    rel = _release(twice)
    assert rel.status == "failed" and rel.attempts == 2
    [request] = MoneyRetryRequest.objects.filter(contract_id=twice.pk)
    assert (request.kind, request.ref_type, request.ref_id) == ("payout", "release_transfer", rel.pk)
    assert account_balance(twice) == 10_000_000
    with dcc(execute=True):
        retries.confirm(request, actor=reviewer, reason=CONFIRM)
    drain(dcc)
    rel.refresh_from_db()
    assert rel.status == "transferred"
    assert account_balance(twice) == 5_000_000  # one transfer and one fee move, never two


def test_mile_t37_payout_creation_failures(dcc):
    reviewer = admin(["payouts"])
    contract = active_contract(dcc)
    fake_payments.fail_next("create_payout", times=2)
    released(dcc, contract, 1)
    payout = Payout.objects.get(release=_release(contract))
    assert payout.status == "failed"
    assert len(_calls("create_payout")) == 2
    [request] = MoneyRetryRequest.objects.filter(kind="payout", ref_type="payout", ref_id=payout.pk)
    assert request.auto_retried is True
    run_sweeps(dcc)
    assert len(_calls("create_payout")) == 2  # no third automatic attempt
    fake_payments.fail_next("create_payout", times=1)
    with dcc(execute=True):
        retries.confirm(request, actor=reviewer, reason=CONFIRM)
    drain(dcc)
    follow_up = MoneyRetryRequest.objects.filter(ref_id=payout.pk, status="awaiting_confirmation").get()
    assert follow_up.pk != request.pk and follow_up.auto_retried is False
    assert len(_calls("create_payout")) == 3


def test_mile_t38_payout_failed_after_sent(dcc):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    payout = Payout.objects.get(release=_release(contract))
    first_ref = payout.provider_ref
    with dcc(execute=True):
        fake_payments.simulate_payout_failed(first_ref)
    drain(dcc)
    payout.refresh_from_db()
    assert payout.status == "sent" and payout.provider_ref != first_ref  # one automatic resend
    assert not MoneyRetryRequest.objects.filter(ref_id=payout.pk).exists()
    with dcc(execute=True):
        fake_payments.simulate_payout_failed(payout.provider_ref)
    drain(dcc)
    payout.refresh_from_db()
    assert payout.status == "failed" and payout.journal_entry is None
    assert MoneyRetryRequest.objects.filter(kind="payout", ref_type="payout", ref_id=payout.pk).count() == 1
    assert not JournalEntry.objects.filter(contract_id=contract.pk, kind="payout").exists()
    assert notifications_for(contract.founder, "payout.failed").count() >= 1


def test_mile_t39_transport_error_reuses_the_key(dcc):
    contract = active_contract(dcc)
    fake_payments.fail_next("transfer_to_connected_account", times=1, error="timeout")
    released(dcc, contract, 1)
    calls = _calls("transfer_to_connected_account")
    assert len(calls) == 2
    assert calls[0]["kwargs"]["idempotency_key"] == calls[1]["kwargs"]["idempotency_key"]
    assert account_balance(contract) == 5_000_000
    assert _release(contract).status == "transferred"


def test_mile_t40_payout_lists(dcc):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    mine = api(contract.founder).get("/api/v1/payouts").json()
    assert [row["amount_minor"] for row in mine["results"]] == [4_950_000] and mine["next_cursor"] is None
    assert mine["results"][0]["milestone_seq"] == 1 and mine["results"][0]["status"] == "sent"
    assert api(contract.investor).get("/api/v1/payouts").json()["results"] == []
    ok = api(admin(["payouts"]), admin=True).get("/api/v1/admin/payouts")
    assert ok.status_code == 200 and len(ok.json()["results"]) == 1
    denied = api(admin(["contracts"]), admin=True).get("/api/v1/admin/payouts")
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "forbidden_role")
    assert timezone.now() - timedelta(days=1) < Payout.objects.get().created_at
