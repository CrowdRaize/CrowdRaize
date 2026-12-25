# mypy: ignore-errors
"""FUND-T10 … FUND-T16: payment provider interface and the fake (FUND-F02). docs/12-fund/tests/README.md §2."""

import json
import time

import pytest
from django.test import Client

from crowdraise import payments
from crowdraise.funding.tests.support import api, make_investor
from crowdraise.payments import signing
from crowdraise.payments.api.urls import build_urlpatterns
from crowdraise.payments.errors import InvalidSignature, StaleEvent
from crowdraise.payments.testing import fake_payments
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError
from crowdraise.platform.providers import testing as provider_testing

pytestmark = pytest.mark.django_db

WEBHOOK = "/api/v1/webhooks/payments"


def request(*, amount=10_000, method="ach_debit", currency="USD", kind="test", investor_id="", key="pr-1"):
    return payments.provider().create_payment_request(
        amount_minor=amount,
        currency=currency,
        method=method,
        metadata={"kind": kind, "investor_id": investor_id},
        success_url="https://app.test/ok",
        cancel_url="https://app.test/cancel",
        idempotency_key=key,
    )


def test_fund_t10_same_key_same_result_different_args_conflict():
    p = payments.provider()
    first = p.create_held_payment(contract_id="c-1", currency="USD", idempotency_key="held:c-1")
    again = p.create_held_payment(contract_id="c-1", currency="USD", idempotency_key="held:c-1")
    assert again == first
    with pytest.raises(DomainError) as exc:
        p.create_held_payment(contract_id="c-2", currency="USD", idempotency_key="held:c-1")
    assert (exc.value.status, exc.value.code) == (409, "idempotency_conflict")


def test_fund_t11_payment_request_method_and_currency_rules():
    with pytest.raises(DomainError) as card:
        request(method="card", kind="funding")
    assert (card.value.status, card.value.code) == (422, "method_not_allowed")
    ach = request(kind="funding", key="pr-ach")
    assert ach.status == "requires_payment_method" and ach.method == "ach_debit" and ach.amount_minor == 10_000
    with pytest.raises(DomainError) as eur:
        request(currency="EUR", key="pr-eur")
    assert (eur.value.status, eur.value.code) == (422, "currency_not_supported")


def _cost(amount):
    return payments.provider().estimate_processing_cost(amount_minor=amount, currency="USD", method="ach_debit")


def test_fund_t12_processing_cost_estimate(settings):
    """README expects 100,000 → 800, which contradicts F02 §3's own formula `min(0.8 %, cap 500)` (reported in the
    F02 Implementation Report). The formula is implemented: 0.8 % of 100,000 is 800 before the cap, 500 after it."""
    assert _cost(10_000_000) == 500
    assert _cost(100_000) == 500
    assert _cost(50_000) == 400
    settings.FAKE_ACH_FEE_CAP_MINOR = 10**9
    assert _cost(100_000) == 800


def _event_body() -> bytes:
    event = {"id": "evt_t13", "type": "payment_request.processing", "created": int(time.time()), "data": {}}
    return json.dumps(event, separators=(",", ":")).encode()


def test_fund_t13_webhook_signature_checks():
    p = payments.provider()
    body = _event_body()
    good = signing.sign(body)
    assert p.verify_webhook(payload=body, headers=good).id == "evt_t13"
    with pytest.raises(InvalidSignature) as tampered:
        p.verify_webhook(payload=body.replace(b"t13", b"t14"), headers=good)
    assert tampered.value.code == "invalid_signature"
    with pytest.raises(StaleEvent) as stale:
        p.verify_webhook(payload=body, headers=signing.sign(body, timestamp=int(time.time()) - 360))
    assert stale.value.code == "stale_webhook"
    with pytest.raises(InvalidSignature) as missing:
        p.verify_webhook(payload=body, headers={})
    assert missing.value.code == "invalid_signature"
    # The same answers through the endpoint, as 400s.
    client = Client()
    old = signing.sign(body, timestamp=int(time.time()) - 360)
    for headers, code in [(dict(good), None), (old, "stale_webhook"), ({}, "invalid_signature")]:
        response = client.post(WEBHOOK, data=body, content_type="application/json", headers=headers)
        if code is None:
            assert response.status_code == 200
        else:
            assert (response.status_code, response.json()["error"]["code"]) == (400, code)


def test_fund_t14_financial_account_moves_and_refunds(settings):
    settings.FAKE_PAYMENTS_DELIVER = False
    p = payments.provider()
    held = p.create_held_payment(contract_id="c-14", currency="USD", idempotency_key="held:c-14")
    pr = request(amount=1_000, key="pr-14")
    fake_payments.simulate_success(pr.id)
    move = p.move_to_financial_account(
        financial_account_id=held.financial_account_id,
        amount_minor=900,
        currency="USD",
        transfer_group=held.transfer_group,
        source_ref="chg",
        idempotency_key="mv-14",
    )
    assert move.status == "succeeded"
    assert p.financial_account_balance(held.financial_account_id) == 900

    def refund(amount, key):
        return p.refund(
            payment_request_id=pr.id,
            amount_minor=amount,
            currency="USD",
            source_financial_account_id=held.financial_account_id,
            transfer_group=held.transfer_group,
            reason="requested_by_customer",
            idempotency_key=key,
        )

    within = refund(400, "re-14a")
    assert within.status == "succeeded"
    assert p.financial_account_balance(held.financial_account_id) == 500
    beyond = refund(600, "re-14b")
    assert (beyond.status, beyond.failure_code) == ("failed", "insufficient_funds")
    assert p.financial_account_balance(held.financial_account_id) == 500
    out = p.move_from_financial_account(
        financial_account_id=held.financial_account_id,
        amount_minor=501,
        currency="USD",
        transfer_group=held.transfer_group,
        idempotency_key="mv-14-out",
    )
    assert (out.status, out.failure_code) == ("failed", "insufficient_funds")
    fake_payments.fail_next("refund")
    with pytest.raises(ProviderError):
        refund(100, "re-14c")
    assert refund(100, "re-14c").status == "succeeded"  # the failed call stored nothing
    assert p.financial_account_balance(held.financial_account_id) == 400


def test_fund_t15_real_payments_provider_is_not_configured(monkeypatch):
    monkeypatch.setenv("PROVIDER_PAYMENTS", "real")
    provider_testing.reset()
    with pytest.raises(DomainError) as exc:
        payments.provider()
    assert (exc.value.status, exc.value.code) == (503, "provider_not_configured")


def test_fund_t16_dev_simulate_endpoint(settings, admin, stranger):
    settings.FAKE_PAYMENTS_DELIVER = False
    investor = make_investor()
    mine = request(investor_id=str(investor.pk), key="pr-16a")
    other = request(investor_id=str(investor.pk), key="pr-16b")
    url = "/api/v1/dev/fake-payments/{}/simulate"
    ok = api(investor).post(url.format(mine.id), {"outcome": "success"}, format="json")
    assert ok.status_code == 200 and ok.json() == {"payment_request_id": mine.id, "status": "succeeded"}
    hidden = api(stranger).post(url.format(other.id), {"outcome": "success"}, format="json")
    assert (hidden.status_code, hidden.json()["error"]["code"]) == (404, "not_found")
    by_admin = api(admin, admin=True).post(url.format(other.id), {"outcome": "failure"}, format="json")
    assert by_admin.status_code == 200 and by_admin.json()["status"] == "failed"

    settings.DEBUG, settings.ENV = False, "production"
    names = [p.name for p in build_urlpatterns()]
    assert names == ["webhook-payments"]
