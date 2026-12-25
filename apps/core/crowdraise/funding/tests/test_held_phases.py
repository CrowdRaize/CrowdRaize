# mypy: ignore-errors
"""FUND-T17 … FUND-T34: held payment and funding phases (FUND-F03, FUND-F04). docs/12-fund/tests/README.md §3."""

from datetime import timedelta

import pytest
import time_machine
from django.db import transaction
from django.utils import timezone

from crowdraise import contracts, events, ledger
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import services
from crowdraise.funding.models import FundingPhase, HeldPayment
from crowdraise.funding.tasks import create_held_payment_task, open_due_phases_task
from crowdraise.funding.tests.support import (
    api,
    drain,
    expire_accreditation,
    held_payment,
    make_contract,
    make_investor,
    notifications_for,
    pay,
    phase,
    phased,
    set_country,
    status,
    terminate,
)
from crowdraise.ledger.models import LedgerAccount
from crowdraise.onboarding.models import AccreditationCheck, PersonalDetails
from crowdraise.payments.state import FakeState
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.providers import testing as provider_testing

pytestmark = pytest.mark.django_db
API = "/api/v1/contracts/{}"


def held_url(contract):
    return API.format(contract.pk) + "/held-payment"


def instructions_url(contract, seq=1):
    return API.format(contract.pk) + f"/phases/{seq}/funding-instructions"


def iso(value):
    return value.isoformat().replace("+00:00", "Z")


# --- F03: held payment ---------------------------------------------------------------------------------------------


def test_fund_t17_awaiting_funding_opens_one_held_payment_even_when_replayed(dcc):
    contract = make_contract(dcc)
    with dcc(execute=True), transaction.atomic():
        events.emit(
            "contract.state_changed",
            {"contract_id": str(contract.pk), "from": "PENDING_SIGNATURES", "to": "AWAITING_FUNDING"},
            dedupe_key=f"replay:{contract.pk}",
        )
    drain(dcc)
    rows = HeldPayment.objects.filter(contract=contract)
    assert rows.count() == 1
    hp = rows.get()
    assert hp.status == "open" and hp.financial_account_id and hp.transfer_group and hp.ledger_account_id
    assert LedgerAccount.objects.filter(kind="held_payments", owner_type="contract", owner_id=contract.pk).count() == 1
    assert OutboxEvent.objects.filter(type="held_payment.created", payload__contract_id=str(contract.pk)).count() == 1


def _awaiting_without_held(dcc):
    contract = make_contract(dcc, status="PENDING_SIGNATURES")
    Contract.objects.filter(pk=contract.pk).update(status="AWAITING_FUNDING")
    return contract


def test_fund_t18_processor_failures_are_retried_then_logged(dcc, json_logs):
    contract = _awaiting_without_held(dcc)
    fake_payments.fail_next("create_held_payment", times=2)
    with dcc(execute=True):
        create_held_payment_task.apply(args=(str(contract.pk),))
    assert held_payment(contract).status == "open"

    other = _awaiting_without_held(dcc)
    fake_payments.fail_next("create_held_payment", times=6)
    with dcc(execute=True):
        result = create_held_payment_task.apply(args=(str(other.pk),))
    assert result.failed()
    assert held_payment(other).status == "creating" and not held_payment(other).financial_account_id
    assert any(line.get("event") == "held_payment.create_failed" for line in json_logs)
    # The processor is back (its circuit breaker has closed again) and the backfill finishes it.
    provider_testing.reset()
    FakeState().delete("fail", "create_held_payment")  # the open breaker kept the 6th failure from being used
    with dcc(execute=True):
        assert services.backfill() >= 1
    assert held_payment(other).status == "open"


def test_fund_t19_held_payment_endpoint_visibility(dcc, stranger):
    contract = make_contract(dcc)
    hp = held_payment(contract)
    expected = {"contract_id": str(contract.pk), "balance_minor": 0, "currency": "USD", "status": "open", "ready": True}
    for user in (contract.investor, contract.founder):
        response = api(user).get(held_url(contract))
        assert response.status_code == 200 and response.json() == expected
        assert hp.financial_account_id not in response.content.decode()
        assert hp.transfer_group not in response.content.decode()
    hidden = api(stranger).get(held_url(contract))
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "not_found")
    allowed = AdminFactory(permissions=["contracts"])
    assert api(allowed, admin=True).get(held_url(contract)).json() == expected
    other_area = AdminFactory(permissions=["kyc", "marketplace"])
    response = api(other_area, admin=True).get(held_url(contract))
    assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")


def test_fund_t20_held_balance_after_payment_equals_phase_amount(dcc):
    contract = make_contract(dcc)
    paid = pay(dcc, contract)
    assert api(contract.investor).get(held_url(contract)).json()["balance_minor"] == paid.amount_minor == 10_000_000
    assert ledger.balance(held_payment(contract).ledger_account) == 10_000_000


def test_fund_t21_termination_closes_only_an_empty_held_payment(dcc, admin):
    empty = make_contract(dcc)
    terminate(dcc, empty, admin)
    assert held_payment(empty).status == "closed"
    assert api(empty.investor).get(held_url(empty)).json()["status"] == "closed"

    funded = make_contract(dcc)
    pay(dcc, funded)
    terminate(dcc, funded, admin, refund="none")
    assert held_payment(funded).status == "open"
    assert ledger.balance(held_payment(funded).ledger_account) == 10_000_000


# --- F04: phases -----------------------------------------------------------------------------------------------------


def test_fund_t22_lump_sum_phase(dcc):
    before = timezone.now()
    contract = make_contract(dcc)
    rows = list(FundingPhase.objects.filter(contract=contract))
    assert len(rows) == 1
    p = rows[0]
    assert p.seq == 1 and p.amount_minor == 10_000_000 and p.investor_fee_minor == 100_000
    assert before + timedelta(days=14) <= p.due_at <= timezone.now() + timedelta(days=14)
    assert p.status == "instructions_sent" and p.payment_request_ref and p.checkout_url


def test_fund_t23_phased_rows_and_opening(dcc):
    contract = make_contract(dcc, phased(3_000_000, 3_000_000, 4_000_000, first_due_days=10, gap_days=30))
    rows = list(FundingPhase.objects.filter(contract=contract).order_by("seq"))
    assert [p.amount_minor for p in rows] == [3_000_000, 3_000_000, 4_000_000]
    assert rows[0].status == "instructions_sent"
    for p in rows[1:]:
        assert p.status == "scheduled"
        assert p.opens_at == p.due_at - timedelta(days=7)
        assert (p.due_at.hour, p.due_at.minute, p.due_at.second) == (23, 59, 59)
    with time_machine.travel(rows[1].opens_at + timedelta(minutes=1), tick=False), dcc(execute=True):
        open_due_phases_task.apply()
    drain(dcc)
    assert [p.status for p in FundingPhase.objects.filter(contract=contract).order_by("seq")] == [
        "instructions_sent",
        "instructions_sent",
        "scheduled",
    ]


def _with_bad_terms(dcc, mutate):
    """CNTR does not check the phase list (NEGO-F12 does); a deal that still got through is what FUND must catch."""
    terms = phased(3_000_000, 7_000_000)
    mutate(terms)
    return make_contract(dcc, terms)


@pytest.mark.parametrize("problem", ["sum", "dates"])
def test_fund_t24_invalid_phases_hold_the_contract(dcc, admin, problem):
    def mutate(terms):
        phases = [dict(p) for p in terms["funding_phases"]]
        if problem == "sum":
            phases[1]["amount"] = 6_000_000
        else:
            phases[1]["due_date"] = phases[0]["due_date"]
        terms["funding_phases"] = phases

    contract = _with_bad_terms(dcc, mutate)
    assert FundingPhase.objects.filter(contract=contract).count() == 0
    assert contract.on_hold and contract.hold_source == "funding"
    assert notifications_for(admin, "contract.held").count() == 1


def test_fund_t25_funding_instructions_as_investor_founder_stranger(dcc, stranger):
    contract = make_contract(dcc)
    p = phase(contract)
    response = api(contract.investor).get(instructions_url(contract))
    assert response.status_code == 200
    assert response.json() == {
        "phase_seq": 1,
        "phase_amount_minor": 10_000_000,
        "platform_fee_minor": 100_000,
        "processing_cost_minor": 500,
        "total_charged_minor": 10_100_000,
        "amount_due_minor": 10_100_500,
        "platform_fee_investor_pct": "1.00",
        "currency": "USD",
        "due_at": iso(p.due_at),
        "checkout_url": p.checkout_url,
        "expires_at": iso(p.request_expires_at),
        "payment_methods": ["us_bank_account"],
        "status": "instructions_sent",
    }
    founder = api(contract.founder).get(instructions_url(contract))
    assert (founder.status_code, founder.json()["error"]["code"]) == (403, "forbidden_role")
    hidden = api(stranger).get(instructions_url(contract))
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "not_found")


@pytest.mark.parametrize(
    ("change", "code"),
    [("accreditation", "accreditation_required"), ("country", "country_not_supported"), ("state", "state_required")],
)
def test_fund_t26_ineligible_investor_cannot_fund(dcc, change, code):
    contract = make_contract(dcc)
    investor = contract.investor
    if change == "accreditation":
        expire_accreditation(investor)
    elif change == "country":
        set_country(investor, "CA")
    else:
        PersonalDetails.objects.filter(user=investor).update(state="")
    got = api(investor).get(instructions_url(contract))
    posted = api(investor).post(instructions_url(contract), {}, format="json", headers={"Idempotency-Key": "k"})
    for response in (got, posted):
        assert (response.status_code, response.json()["error"]["code"]) == (403, code)


def test_fund_t27_post_idempotency_and_method(dcc):
    contract = make_contract(dcc)
    FundingPhase.objects.filter(contract=contract).update(request_expires_at=timezone.now() - timedelta(minutes=1))
    client = api(contract.investor)
    before = len(fake_payments_calls("create_payment_request"))
    first = client.post(instructions_url(contract), {}, format="json", headers={"Idempotency-Key": "pay-1"})
    second = client.post(instructions_url(contract), {}, format="json", headers={"Idempotency-Key": "pay-1"})
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len(fake_payments_calls("create_payment_request")) == before + 1
    assert phase(contract).request_count == 2
    missing = client.post(instructions_url(contract), {}, format="json")
    assert (missing.status_code, missing.json()["error"]["code"]) == (400, "idempotency_key_required")
    card = client.post(instructions_url(contract), {"method": "card"}, format="json", headers={"Idempotency-Key": "c"})
    assert (card.status_code, card.json()["error"]["code"]) == (422, "method_not_allowed")


def fake_payments_calls(method):
    from crowdraise.payments.fake import FakePaymentProvider

    return [name for name, _ in FakePaymentProvider().calls if name == method]


def _post(contract, seq, key):
    return api(contract.investor).post(
        instructions_url(contract, seq), {}, format="json", headers={"Idempotency-Key": key}
    )


def test_fund_t28_phase_status_rules(dcc, admin):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000, first_due_days=5, gap_days=30))
    early = _post(contract, 2, "early")
    assert (early.status_code, early.json()["error"]["code"]) == (409, "phase_not_open")
    assert early.json()["error"]["details"]["opens_at"] == iso(phase(contract, 2).opens_at)
    pay(dcc, contract, 1)
    paid = _post(contract, 1, "paid")
    assert (paid.status_code, paid.json()["error"]["code"]) == (409, "invalid_status_transition")
    assert paid.json()["error"]["details"] == {"status": "paid"}
    FundingPhase.objects.filter(contract=contract, seq=2).update(status="cancelled")
    cancelled = _post(contract, 2, "cancelled")
    assert (cancelled.status_code, cancelled.json()["error"]["code"]) == (409, "invalid_status_transition")


def test_fund_t29_hold_and_contract_status(dcc, admin):
    contract = make_contract(dcc)
    FundingPhase.objects.filter(contract=contract).update(request_expires_at=timezone.now())
    contracts.set_hold(contract, "funding", "Checking the payment details.", Actor.admin(admin))
    held = _post(contract, 1, "hold")
    assert (held.status_code, held.json()["error"]["code"]) == (409, "contract_on_hold")
    contracts.clear_hold(Contract.objects.get(pk=contract.pk), Actor.admin(admin), "Checked, all fine.")
    Contract.objects.filter(pk=contract.pk).update(status="DRAFT")
    draft = _post(contract, 1, "draft")
    assert (draft.status_code, draft.json()["error"]["code"]) == (409, "invalid_status_transition")
    assert draft.json()["error"]["details"] == {"status": "DRAFT"}


def test_fund_t30_gate(dcc, monkeypatch):
    contract = make_contract(dcc)
    FundingPhase.objects.filter(contract=contract).update(request_expires_at=timezone.now())
    works = _post(contract, 1, "fake-off")  # HELD_PAYMENTS_ENABLED is off by default; the fake works anyway
    assert works.status_code == 200 and works.json()["status"] == "instructions_sent"
    FundingPhase.objects.filter(contract=contract).update(request_expires_at=timezone.now())
    monkeypatch.setenv("PROVIDER_PAYMENTS", "real")
    provider_testing.reset()
    off = _post(contract, 1, "real-off")
    assert (off.status_code, off.json()["error"]["code"]) == (409, "held_payments_disabled")


def test_fund_t31_blocked_until_accreditation_verified(dcc):
    investor = make_investor()
    expire_accreditation(investor)
    contract = make_contract(dcc, investor=investor)
    p = phase(contract)
    assert p.status == "scheduled" and p.blocked_reason == "accreditation_required" and not p.payment_request_ref
    blocked = api(contract.investor).get(API.format(contract.pk) + "/phases").json()["results"][0]["blocked_reason"]
    assert blocked == "accreditation_required"
    hidden = api(contract.founder).get(API.format(contract.pk) + "/phases").json()["results"][0]["blocked_reason"]
    assert hidden is None
    AccreditationCheck.objects.filter(investor=investor).update(expires_at=timezone.now() + timedelta(days=300))
    with dcc(execute=True), transaction.atomic():
        events.emit("accreditation.verified", {"user_id": str(investor.pk)}, dedupe_key=f"acc:{investor.pk}")
    drain(dcc)
    p = phase(contract)
    assert p.status == "instructions_sent" and p.blocked_reason == ""


def test_fund_t32_pass_through_off_means_no_processing_cost(dcc, settings):
    settings.FUND_PASS_THROUGH_PROCESSING_COSTS = False
    contract = make_contract(dcc)
    p = phase(contract)
    assert p.processing_cost_minor == 0 and p.amount_due_minor == 10_100_000
    assert fake_payments.payment_request(p.payment_request_ref)["amount_minor"] == 10_100_000


def test_fund_t33_termination_cancels_unpaid_phases(dcc, admin):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000))
    pay(dcc, contract, 1)
    terminate(dcc, contract, admin)
    statuses = dict(FundingPhase.objects.filter(contract=contract).values_list("seq", "status"))
    assert statuses[2] == "cancelled"
    assert statuses[1] == "refunded"  # paid phases are left for refunds (F09), never cancelled
    assert status(contract) == "TERMINATED"


def test_fund_t34_phase_list_shape(dcc, stranger, settings):
    contract = make_contract(dcc, phased(4_000_000, 6_000_000))
    body = api(contract.founder).get(API.format(contract.pk) + "/phases").json()
    assert set(body) == {"results", "next_cursor"} and body["next_cursor"] is None
    first, second = body["results"]
    p = phase(contract, 1)
    assert first == {
        "seq": 1,
        "amount_minor": 4_000_000,
        "investor_fee_minor": 40_000,
        "processing_cost_minor": 500,
        "total_charged_minor": 4_040_000,
        "amount_due_minor": 4_040_500,
        "currency": "USD",
        "due_at": iso(p.due_at),
        "opens_at": iso(p.opens_at),
        "grace_ends_at": iso(p.due_at + timedelta(days=settings.FUNDING_GRACE_DAYS)),
        "status": "instructions_sent",
        "payment_started_at": None,
        "paid_at": None,
        "failure_reason": None,
        "failure_kind": None,
        "blocked_reason": None,
        "refunded_minor": 0,
    }
    assert second["seq"] == 2 and second["status"] == "scheduled"
    assert settings.FUNDING_GRACE_DAYS == 7
    hidden = api(stranger).get(API.format(contract.pk) + "/phases")
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "not_found")
