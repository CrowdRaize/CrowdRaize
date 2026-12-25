# mypy: ignore-errors
"""FUND module pipeline checks P01 … P11 (docs/12-fund/architecture/fund.module.prompt.md §4): whole journeys
across F01 … F09 on real Postgres and Redis, the fake processor and `drain()`. Fixtures come from the test README
(`support.py`)."""

import json
from collections import Counter
from datetime import timedelta

import pytest
import time_machine
from django.db import transaction
from django.utils import timezone
from drf_spectacular.generators import SchemaGenerator
from openapi_spec_validator import validate

from crowdraise import contracts, ledger
from crowdraise.audit.models import AuditLog
from crowdraise.contracts import cooling_off
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import fees, held, refunds, retries, treasury, unmatched
from crowdraise.funding.models import FundingPhase, MoneyRetryRequest, Refund, TreasuryMove, UnmatchedPayment
from crowdraise.funding.tests.support import (
    WEBHOOK,
    account_balance,
    api,
    assert_no_forbidden_words,
    drain,
    held_payment,
    issue,
    make_contract,
    notifications_for,
    pay,
    phase,
    phased,
    run_deadlines,
    status,
    terminate,
)
from crowdraise.ledger.models import JournalEntry
from crowdraise.notifications.models import Notification
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db
MINUTE = timedelta(minutes=1)
REASON = "Checked with the investor and the bank."


def no_duplicate_notifications():
    """The same notice never reaches someone twice (two phases paid are two notices with different payloads)."""
    rows = Notification.objects.values_list("user_id", "type", "body", "payload")
    counts = Counter((u, t, b, json.dumps(p, sort_keys=True)) for u, t, b, p in rows)
    assert [key for key, n in counts.items() if n > 1] == []


def finish_cooling_off(dcc, contract):
    """The beat sweep, with the clock moved past the end (CNTR's guard reads the real time)."""
    ends = Contract.objects.get(pk=contract.pk).cooling_off_ends_at
    with time_machine.travel(ends + MINUTE, tick=False):
        with dcc(execute=True):
            cooling_off.fire_elapsed()
        drain(dcc)


# --- P01 ------------------------------------------------------------------------------------------------------------


def test_p01_lump_sum_sign_fund_cool_off_active(dcc):
    contract = make_contract(dcc)
    assert status(contract) == "AWAITING_FUNDING" and held_payment(contract).status == "open"
    pay(dcc, contract)
    assert status(contract) == "COOLING_OFF"
    finish_cooling_off(dcc, contract)
    assert status(contract) == "ACTIVE"
    assert held.balance(contract) == 10_000_000 == account_balance(contract)
    assert fees.collected(contract).investor_minor == 100_000
    assert notifications_for(contract.investor, "payment.succeeded").count() == 1
    assert notifications_for(contract.founder, "payment.succeeded").count() == 1
    assert notifications_for(contract.investor, "phase.funding_instructions").count() == 1
    no_duplicate_notifications()


# --- P02 ------------------------------------------------------------------------------------------------------------


def test_p02_phased_third_paid_late_inside_grace(dcc):
    contract = make_contract(dcc, phased(2_000_000, 3_000_000, 5_000_000), open_all=True)
    seen = []
    for seq in (1, 2):
        pay(dcc, contract, seq)
        seen.append(status(contract))
    third = phase(contract, 3)
    day = third.due_at.replace(hour=0, minute=0, second=0, microsecond=0)
    for when in (
        day - timedelta(days=3),
        day - timedelta(days=1),
        third.due_at,
        third.due_at + MINUTE,
        third.due_at + timedelta(days=3),
    ):
        run_deadlines(dcc, when)
        run_deadlines(dcc, when)
    assert phase(contract, 3).status == "overdue"
    pay(dcc, contract, 3)
    seen.append(status(contract))
    assert seen == ["PARTIALLY_FUNDED", "PARTIALLY_FUNDED", "COOLING_OFF"]
    reminders = notifications_for(contract.investor, "phase.due_reminder")
    assert reminders.count() == 3 and phase(contract, 3).reminders_sent == ["d-3", "d-1", "d0"]
    assert notifications_for(contract.investor, "phase.overdue").count() == 1
    assert notifications_for(contract.founder, "phase.overdue").count() == 1
    assert held.balance(contract) == 10_000_000
    no_duplicate_notifications()


# --- P03 ------------------------------------------------------------------------------------------------------------


def test_p03_phase_two_never_paid_defaults_and_refunds(dcc):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000), open_all=True)
    pay(dcc, contract, 1)
    second = phase(contract, 2)
    run_deadlines(dcc, second.due_at + MINUTE)
    assert status(contract) == "PARTIALLY_FUNDED" and phase(contract, 2).status == "overdue"
    run_deadlines(dcc, second.due_at + timedelta(days=7) + MINUTE)
    assert status(contract) == "TERMINATED"
    refund = Refund.objects.get(contract=contract)
    assert (refund.phase.seq, refund.amount_minor, refund.platform_fee_refunded_minor, refund.reason) == (
        1,
        4_000_000,
        40_000,
        "failed_funding",
    )
    assert refund.status == "succeeded" and held.balance(contract) == 0 and account_balance(contract) == 0
    assert held_payment(contract).status == "closed"
    assert notifications_for(contract.investor, "refund.completed").count() == 1


# --- P04 ------------------------------------------------------------------------------------------------------------


def test_p04_ach_return_in_cooling_off_then_repay_and_clear(dcc, admin):
    contract = make_contract(dcc)
    paid = pay(dcc, contract)
    with dcc(execute=True):
        fake_payments.simulate_ach_return(paid.payment_request_ref, "R01")
    drain(dcc)
    reloaded = Contract.objects.get(pk=contract.pk)
    assert reloaded.status == "COOLING_OFF" and reloaded.on_hold
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="return_reversal").count() == 1
    assert held.balance(contract) == 0 and phase(contract).failure_kind == "returned"
    for user in (contract.investor, contract.founder, admin):
        assert notifications_for(user, "payment.returned").count() == 1
    # The contract cannot elapse to ACTIVE while held.
    finish_cooling_off(dcc, contract)
    assert status(contract) == "COOLING_OFF"

    # The investor pays the phase again; then an Admin clears the hold and the contract carries on.
    repaid = pay(dcc, contract)
    assert repaid.status == "paid" and held.balance(contract) == 10_000_000 == account_balance(contract)
    assert status(contract) == "COOLING_OFF"
    with dcc(execute=True):
        contracts.clear_hold(Contract.objects.get(pk=contract.pk), Actor.admin(admin), "The investor paid again.")
    drain(dcc)
    finish_cooling_off(dcc, contract)
    assert status(contract) == "ACTIVE" and held.balance(contract) == 10_000_000
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="payment_in").count() == 2


# --- P05 ------------------------------------------------------------------------------------------------------------


def _webhook_story(dcc, settings):
    """One phase: request 1 processing then failed; request 2 processing, success, ACH return. Returns the contract
    and the five signed bodies, none delivered yet."""
    contract = make_contract(dcc, phased(4_000_000, 6_000_000))
    first = issue(dcc, contract, 1)
    settings.FAKE_PAYMENTS_DELIVER = False
    b1 = fake_payments.simulate_processing(first.payment_request_ref)
    b2 = fake_payments.simulate_failure(first.payment_request_ref)
    FundingPhase.objects.filter(pk=first.pk).update(request_expires_at=timezone.now())
    settings.FAKE_PAYMENTS_DELIVER = True
    second = issue(dcc, contract, 1)
    settings.FAKE_PAYMENTS_DELIVER = False
    b3 = fake_payments.simulate_processing(second.payment_request_ref)
    b4 = fake_payments.simulate_success(second.payment_request_ref)
    b5 = fake_payments.simulate_ach_return(second.payment_request_ref)
    settings.FAKE_PAYMENTS_DELIVER = True
    return contract, [b1, b2, b3, b4, b5]


def _deliver(dcc, sent):
    from django.test import Client

    with dcc(execute=True):
        response = Client().post(WEBHOOK, data=sent.body, content_type="application/json", headers=sent.headers)
    assert response.status_code == 200
    drain(dcc)


def _snapshot(contract):
    p = phase(contract, 1)
    return {
        "contract": (status(contract), Contract.objects.get(pk=contract.pk).on_hold),
        "phase": (p.status, p.failure_kind, p.failure_reason, p.paid_at is None, p.payment_started_at is None),
        "held": held.balance(contract),
        "account": account_balance(contract),
        "entries": sorted(JournalEntry.objects.filter(contract_id=contract.pk).values_list("kind", flat=True)),
        "moves": sorted(TreasuryMove.objects.filter(contract=contract).values_list("direction", "status")),
        "unmatched": UnmatchedPayment.objects.filter(contract_id=contract.pk).count(),
        "notes": sorted(
            Counter(
                Notification.objects.filter(payload__contract_id=str(contract.pk)).values_list("type", flat=True)
            ).items()
        ),
    }


def test_p05_duplicates_reordering_and_replays_end_the_same(dcc, settings):
    ordered, bodies = _webhook_story(dcc, settings)
    for sent in bodies:
        _deliver(dcc, sent)
    chaotic, mixed = _webhook_story(dcc, settings)
    b1, b2, b3, b4, b5 = mixed
    for sent in (b3, b4, b1, b4, b2, b3, b5, b4, b5, b2, b1):  # a return can only follow its success
        _deliver(dcc, sent)
    expected = _snapshot(ordered)
    assert expected["phase"][:2] == ("failed", "returned") and expected["held"] == 0
    assert _snapshot(chaotic) == expected


# --- P06 ------------------------------------------------------------------------------------------------------------


def test_p06_unmatched_payments_applied_and_refunded(dcc, admin):
    contract = make_contract(dcc)
    first = issue(dcc, contract)
    FundingPhase.objects.filter(pk=first.pk).update(request_expires_at=timezone.now())
    second = issue(dcc, contract)
    with dcc(execute=True):
        fake_payments.simulate_success(first.payment_request_ref)  # paid on a superseded request
    drain(dcc)
    item = UnmatchedPayment.objects.get(reason="superseded_request")
    with dcc(execute=True):
        unmatched.apply_to_phase(item, phase(contract), actor=admin, reason=REASON)
    drain(dcc)
    assert phase(contract).status == "paid" and status(contract) == "COOLING_OFF"
    with dcc(execute=True):
        fake_payments.simulate_success(second.payment_request_ref)  # and the current one as well
    drain(dcc)
    extra = UnmatchedPayment.objects.get(reason="already_paid")
    with dcc(execute=True):
        refunds.refund_unmatched(extra, actor=admin, reason="Paid twice, the second payment goes back.")
    drain(dcc)
    assert list(held.unmatched()) == []
    assert held.balance(contract) == 10_000_000 == account_balance(contract)
    assert fake_payments.payment_request(second.payment_request_ref)["refunded_minor"] == second.amount_due_minor
    assert fake_payments.payment_request(first.payment_request_ref)["refunded_minor"] == 0
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="payment_in").count() == 1


# --- P07 ------------------------------------------------------------------------------------------------------------


def test_p07_move_fails_twice_admin_confirms(dcc, admin):
    contract = make_contract(dcc)
    fake_payments.fail_next("move_to_financial_account", times=2)
    pay(dcc, contract)
    move = TreasuryMove.objects.get(contract=contract, direction="in")
    assert move.status == "failed"
    with dcc(execute=True):
        treasury.execute(move.pk)  # a late automatic attempt only makes sure an Admin was asked
        treasury.retry_stuck()
    assert MoneyRetryRequest.objects.filter(ref_id=move.pk).count() == 1
    request = MoneyRetryRequest.objects.get(ref_id=move.pk)
    with dcc(execute=True):
        retries.confirm(request, actor=admin, reason=REASON)
    drain(dcc)
    with pytest.raises(DomainError):
        retries.confirm(MoneyRetryRequest.objects.get(pk=request.pk), actor=admin, reason=REASON)
    move.refresh_from_db()
    assert move.status == "succeeded" and move.attempts == 3
    assert account_balance(contract) == 10_000_000  # moved once: a second move would show 20,000,000
    assert TreasuryMove.objects.filter(contract=contract, status="succeeded").count() == 1
    assert MoneyRetryRequest.objects.filter(ref_id=move.pk).count() == 1


# --- P08 ------------------------------------------------------------------------------------------------------------


def test_p08_hundred_thousand_dollars_end_to_end(dcc):
    contract = make_contract(dcc)
    p = pay(dcc, contract)
    assert (p.total_charged_minor, p.amount_due_minor) == (10_100_000, 10_100_500)
    assert fake_payments.payment_request(p.payment_request_ref)["amount_minor"] == 10_100_500
    assert held.balance(contract) == 10_000_000
    founder_fee = fees.founder_fee(10_000_000, contract)
    assert founder_fee == 100_000
    hp = held_payment(contract)
    with transaction.atomic():
        ledger.post(
            "release",
            ("milestone", None),
            [
                (hp.ledger_account, -10_000_000),
                (ledger.account("founder_payable", ("contract", contract.pk)), 10_000_000 - founder_fee),
                (ledger.account("platform_fees", ("platform", None)), founder_fee),
            ],
            f"release:{contract.pk}:1",
            contract_id=contract.pk,
            memo="Milestone 1 release (simulated MILE)",
        )
    assert held.balance(contract) == 0
    taken = fees.collected(contract)
    assert (taken.investor_minor, taken.founder_minor) == (100_000, 100_000)
    assert taken.investor_minor + taken.founder_minor == 200_000
    body = api(contract.founder).get(f"/api/v1/contracts/{contract.pk}/fees").json()
    assert body["founder_fees_taken_minor"] == 100_000 and body["investor_fees_paid_minor"] == 100_000


# --- P09 ------------------------------------------------------------------------------------------------------------


def test_p09_wording_and_privacy(dcc, admin, json_logs):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000), open_all=True)
    pay(dcc, contract, 1)
    with dcc(execute=True):
        fake_payments.simulate_ach_return(phase(contract, 1).payment_request_ref)
    drain(dcc)
    pay(dcc, contract, 1)
    terminate(dcc, contract, admin)
    for path in ("held-payment", "phases", "fees", "refunds", "phases/1/funding-instructions"):
        api(contract.investor).get(f"/api/v1/contracts/{contract.pk}/{path}")  # the wrapper checks each body

    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert_no_forbidden_words(json.dumps(schema))
    for body, payload in Notification.objects.values_list("body", "payload"):
        assert_no_forbidden_words(f"{body} {payload}")

    people = [contract.investor, contract.founder, admin]
    private = [v for u in people for v in (u.email, u.full_name) if v]
    money = AuditLog.objects.filter(action__regex=r"^(funding|ledger|fees|held_payment|money_retry)\.")
    texts = [json.dumps(d) for d in money.values_list("data", flat=True)]
    texts += [json.dumps(p) for p in OutboxEvent.objects.values_list("payload", flat=True)]
    texts += [json.dumps(line) for line in json_logs]
    joined = "\n".join(texts).lower()
    for value in private:
        assert value.lower() not in joined, f"{value!r} leaked"
    for word in ("routing_number", "account_number", "iban", "bank_account"):
        assert word not in joined
    assert_no_forbidden_words(joined)
    assert Refund.objects.filter(contract=contract, status="succeeded").count() >= 1


# --- P10 ------------------------------------------------------------------------------------------------------------

FUND_OPERATIONS = {
    ("/api/v1/contracts/{contract_id}/held-payment", "get"),
    ("/api/v1/contracts/{contract_id}/phases", "get"),
    ("/api/v1/contracts/{contract_id}/phases/{seq}/funding-instructions", "get"),
    ("/api/v1/contracts/{contract_id}/phases/{seq}/funding-instructions", "post"),
    ("/api/v1/contracts/{contract_id}/fees", "get"),
    ("/api/v1/contracts/{contract_id}/refunds", "get"),
    ("/api/v1/webhooks/payments", "post"),
    ("/api/v1/dev/fake-payments/{payment_request_id}/simulate", "post"),
}


def test_p10_openapi_contract():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    validate(schema)
    present = {(path, verb) for path, ops in schema["paths"].items() for verb in ops if verb in ("get", "post")}
    assert FUND_OPERATIONS <= present
    funding_paths = {p for p in schema["paths"] if "funding-instructions" in p or "payment-link" in p}
    assert not any("payment-link" in p for p in funding_paths)  # FUND-A11: payment-link is not built
    post = schema["paths"]["/api/v1/contracts/{contract_id}/phases/{seq}/funding-instructions"]["post"]
    assert any(p["name"] == "Idempotency-Key" and p.get("required") for p in post["parameters"])
    for path in ("phases", "refunds"):
        ok = schema["paths"][f"/api/v1/contracts/{{contract_id}}/{path}"]["get"]["responses"]["200"]
        ref = ok["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        assert set(schema["components"]["schemas"][ref]["properties"]) == {"results", "next_cursor"}
    documented = json.dumps(schema["paths"]["/api/v1/contracts/{contract_id}/phases/{seq}/funding-instructions"])
    for code in (
        "held_payments_disabled",
        "contract_on_hold",
        "phase_not_open",
        "invalid_status_transition",
        "method_not_allowed",
        "accreditation_required",
        "state_required",
    ):
        assert code in documented, code
