# mypy: ignore-errors
"""FUND-T35 … FUND-T44: payment webhooks and funding transitions (FUND-F05). docs/12-fund/tests/README.md §4."""

import threading
import time
import uuid

import pytest
from django.db import connections
from django.test import Client

from crowdraise.contracts.models import Contract
from crowdraise.funding import held, webhooks
from crowdraise.funding.models import FundingPhase, Refund, UnmatchedPayment
from crowdraise.funding.tests.support import (
    WEBHOOK,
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
    terminate,
)
from crowdraise.ledger.models import JournalEntry
from crowdraise.payments.models import PaymentEvent
from crowdraise.payments.testing import fake_payments

pytestmark = pytest.mark.django_db


def lines(entry):
    return sorted((p.account.kind, p.amount_minor) for p in entry.postings.select_related("account"))


def payment_ins(contract):
    return JournalEntry.objects.filter(contract_id=contract.pk, kind="payment_in")


def test_fund_t35_lump_sum_success(dcc):
    contract = make_contract(dcc)
    p = pay(dcc, contract)
    entry = payment_ins(contract).get()
    assert lines(entry) == sorted(
        [
            ("provider_clearing", -10_100_500),
            ("held_payments", 10_000_000),
            ("platform_fees", 100_000),
            ("processing_costs", 500),
        ]
    )
    assert p.status == "paid" and p.paid_at is not None and p.provider_ref
    assert status(contract) == "COOLING_OFF"
    assert notifications_for(contract.investor, "payment.succeeded").count() == 1
    assert notifications_for(contract.founder, "payment.succeeded").count() == 1
    assert PaymentEvent.objects.get(provider_event_id__isnull=False, result="applied").journal_entry_id == entry.pk


@pytest.mark.django_db(transaction=True)
def test_fund_t36_same_event_three_times_at_once_applies_once(dcc, settings):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    settings.FAKE_PAYMENTS_DELIVER = False
    sent = fake_payments.simulate_success(p.payment_request_ref)
    barrier = threading.Barrier(3)
    answers = []

    def post():
        try:
            barrier.wait()
            response = Client().post(WEBHOOK, data=sent.body, content_type="application/json", headers=sent.headers)
            answers.append((response.status_code, response.json()["status"]))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=post) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    drain(dcc)
    assert sorted(answers) == [(200, "duplicate"), (200, "duplicate"), (200, "processed")]
    assert payment_ins(contract).count() == 1
    assert contract.transitions.filter(event="lump_sum_paid").count() == 1
    assert status(contract) == "COOLING_OFF"


def test_fund_t37_phased_transitions(dcc):
    contract = make_contract(dcc, phased(2_000_000, 3_000_000, 5_000_000), open_all=True)
    seen = []
    for seq in (1, 2, 3):
        pay(dcc, contract, seq)
        seen.append(status(contract))
    assert seen == ["PARTIALLY_FUNDED", "PARTIALLY_FUNDED", "COOLING_OFF"]
    events = list(contract.transitions.order_by("status_version").values_list("event", flat=True))
    assert events[-3:] == ["phase_paid", "phase_paid", "final_phase_paid"]

    single = make_contract(dcc, phased(10_000_000))
    pay(dcc, single)
    assert status(single) == "COOLING_OFF"
    assert single.transitions.filter(event="lump_sum_paid").count() == 1


def test_fund_t38_processing_event_only_notes_the_start(dcc):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    with dcc(execute=True):
        fake_payments.simulate_processing(p.payment_request_ref)
    drain(dcc)
    after = phase(contract)
    assert after.payment_started_at is not None and after.status == "instructions_sent"
    assert payment_ins(contract).count() == 0 and held.balance(contract) == 0
    assert status(contract) == "AWAITING_FUNDING"


def test_fund_t39_failure_then_new_request_and_success(dcc):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    with dcc(execute=True):
        fake_payments.simulate_failure(p.payment_request_ref, "insufficient_funds")
    drain(dcc)
    failed = phase(contract)
    assert failed.status == "failed" and failed.failure_kind == "failed"
    assert failed.failure_reason == "Your bank account has insufficient funds."
    assert notifications_for(contract.investor, "payment.failed").count() == 1
    assert notifications_for(contract.founder, "payment.failed").count() == 1
    again = issue(dcc, contract)
    assert again.payment_request_ref != p.payment_request_ref and again.status == "instructions_sent"
    paid = pay(dcc, contract)
    assert paid.status == "paid" and status(contract) == "COOLING_OFF"


@pytest.mark.parametrize(("change", "reason"), [("amount", "amount_mismatch"), ("currency", "currency_mismatch")])
def test_fund_t40_mismatch_is_parked(dcc, admin, change, reason):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    data = success_data(contract, p)
    if change == "amount":
        data["amount_minor"] -= 1
    else:
        data["currency"] = "EUR"
    response = send_event(dcc, "payment_request.succeeded", data)
    assert response.status_code == 200 and response.json() == {"status": "processed", "result": "mismatch"}
    assert payment_ins(contract).count() == 0
    assert phase(contract).status == "instructions_sent" and status(contract) == "AWAITING_FUNDING"
    item = UnmatchedPayment.objects.get()
    assert item.reason == reason and item.status == "open" and item.contract_id == contract.pk
    assert notifications_for(admin, "payment.unmatched").count() == 1


def test_fund_t41_unmatched_reasons(dcc, admin):
    from django.utils import timezone

    contract = make_contract(dcc)
    old = issue(dcc, contract)
    FundingPhase.objects.filter(pk=old.pk).update(request_expires_at=timezone.now())
    new = issue(dcc, contract)
    assert new.payment_request_ref != old.payment_request_ref
    superseded = send_event(dcc, "payment_request.succeeded", success_data(contract, old))
    assert superseded.json()["result"] == "unmatched"

    pay(dcc, contract)
    second = send_event(dcc, "payment_request.succeeded", success_data(contract, phase(contract)))
    assert second.json()["result"] == "unmatched"

    unknown = success_data(contract, phase(contract))
    unknown["metadata"] = {**unknown["metadata"], "phase_id": str(uuid.uuid4())}
    assert send_event(dcc, "payment_request.succeeded", unknown).json()["result"] == "unmatched"

    reasons = sorted(UnmatchedPayment.objects.values_list("reason", flat=True))
    assert reasons == ["already_paid", "superseded_request", "unknown_reference"]
    assert payment_ins(contract).count() == 1


def test_fund_t42_late_payment_after_termination(dcc, admin):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    terminate(dcc, contract, admin)
    assert phase(contract).status == "cancelled"
    with dcc(execute=True):
        fake_payments.simulate_success(p.payment_request_ref)
    drain(dcc)
    record = PaymentEvent.objects.get(type="payment_request.succeeded")
    assert record.result == "late_accepted" and record.applied
    assert payment_ins(contract).count() == 1
    assert status(contract) == "TERMINATED"  # the contract state never changes for a late payment
    assert phase(contract).status == "refunded" and phase(contract).refunded_minor == 10_000_000  # F09 gave it back
    refund = Refund.objects.get(contract=contract)
    assert (
        refund.status == "succeeded"
        and refund.amount_minor == 10_000_000
        and refund.idempotency_key.startswith("late:")
    )
    assert held.balance(contract) == 0 and held_payment(contract).status == "closed"


def test_fund_t43_rejected_webhooks_store_nothing(dcc, monkeypatch):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    event = {
        "id": "evt_t43",
        "type": "payment_request.succeeded",
        "created": int(time.time()),
        "data": success_data(contract, p),
    }
    body, headers = fake_payments.signed_webhook(event)
    bad = Client().post(WEBHOOK, data=body + b" ", content_type="application/json", headers=headers)
    assert (bad.status_code, bad.json()["error"]["code"]) == (400, "invalid_signature")
    old_body, old_headers = fake_payments.signed_webhook(event, timestamp=int(time.time()) - 600)
    stale = Client().post(WEBHOOK, data=old_body, content_type="application/json", headers=old_headers)
    assert (stale.status_code, stale.json()["error"]["code"]) == (400, "stale_webhook")

    def boom(event, record):
        raise RuntimeError("handler failed")

    monkeypatch.setitem(webhooks._HANDLERS, "payment_request.succeeded", boom)
    failed = Client().post(WEBHOOK, data=body, content_type="application/json", headers=headers)
    assert (failed.status_code, failed.json()["error"]["code"]) == (500, "internal_error")
    assert PaymentEvent.objects.count() == 0 and payment_ins(contract).count() == 0


def test_fund_t44_illegal_transition_keeps_the_money(dcc, admin):
    contract = make_contract(dcc)
    p = issue(dcc, contract)
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    with dcc(execute=True):
        fake_payments.simulate_success(p.payment_request_ref)
    drain(dcc)
    record = PaymentEvent.objects.get(type="payment_request.succeeded")
    assert record.result == "applied_no_transition" and record.applied
    assert held.balance(contract) == 10_000_000 and phase(contract).status == "paid"
    assert status(contract) == "ACTIVE"
    assert notifications_for(admin, "transfer.failed").count() == 1
