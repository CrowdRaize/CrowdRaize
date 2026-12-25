# mypy: ignore-errors
"""Shared setup for the FUND module tests (docs/12-fund/tests/README.md §1).

Fixtures are imported by the `conftest.py` of `ledger/tests`, `payments/tests` and `funding/tests`. Helpers that need
the on-commit capture take `dcc` (`django_capture_on_commit_callbacks`) so payment webhooks, Celery tasks (eager) and
outbox events all run inside the test, in order.
"""

import logging
import time
import uuid
from collections.abc import Iterator
from datetime import timedelta
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command
from django.db import transaction
from django.test import Client
from django.utils import timezone

from crowdraise import contracts, events, payments
from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import AdminFactory, UserFactory
from crowdraise.contracts import services as contract_services
from crowdraise.contracts.models import Contract
from crowdraise.contracts.tests.helpers import agreed_deal, client_for
from crowdraise.contracts.transitions import Actor
from crowdraise.deals.models import DealSummary
from crowdraise.events import testing as event_testing
from crowdraise.funding import deadlines, services
from crowdraise.funding.models import FundingPhase, HeldPayment
from crowdraise.notifications.models import Notification
from crowdraise.onboarding.models import AccreditationCheck, PersonalDetails
from crowdraise.payments.testing import fake_payments

WEBHOOK = "/api/v1/webhooks/payments"
FORBIDDEN_WORDS = ("escrow", "custody")
ONE = {"investor_fee_pct": "1.00", "founder_fee_pct": "1.00"}
MILESTONES = [{"seq": 1, "title": "Launch", "release_amount": 10_000_000, "due_date": "2027-06-01"}]
LUMP = {
    "instrument": "equity",
    "investment_amount": 10_000_000,
    "funding_mode": "lump_sum",
    "cooling_off_days": 14,
    "milestones": MILESTONES,
}


def phased(*amounts: int, first_due_days: int = 20, gap_days: int = 30) -> dict[str, Any]:
    """Phased terms: phase n is due `first_due_days + (n-1) * gap_days` days from today (end of day UTC)."""
    amounts = amounts or (4_000_000, 6_000_000)
    first = (timezone.now() + timedelta(days=first_due_days)).date()
    return {
        **LUMP,
        "investment_amount": sum(amounts),
        "funding_mode": "phased",
        "milestones": [{**MILESTONES[0], "release_amount": sum(amounts)}],
        "funding_phases": [
            {"seq": i, "amount": a, "due_date": (first + timedelta(days=gap_days * (i - 1))).isoformat()}
            for i, a in enumerate(amounts, start=1)
        ],
    }


# --- people --------------------------------------------------------------------------------------------------------


def make_investor() -> Any:
    """Active, US (CA), with a current accreditation."""
    user = UserFactory(role=Role.INVESTOR, country="US")
    PersonalDetails.objects.update_or_create(user=user, defaults={"state": "CA"})
    now = timezone.now()
    AccreditationCheck.objects.create(
        investor=user,
        provider="fake",
        method=AccreditationCheck.Method.values[0],
        status="verified",
        provider_ref=f"r-{user.pk}",
        started_at=now,
        verified_at=now,
        expires_at=now + timedelta(days=400),
    )
    return user


def make_founder() -> Any:
    user = UserFactory(role=Role.FOUNDER, country="US")
    PersonalDetails.objects.update_or_create(user=user, defaults={"state": "NY"})
    return user


def expire_accreditation(user: Any) -> None:
    past = timezone.now() - timedelta(days=1)
    AccreditationCheck.objects.filter(investor=user).update(expires_at=past)


def set_country(user: Any, country: str) -> None:
    type(user).objects.filter(pk=user.pk).update(country=country)
    user.refresh_from_db()


def api(user: Any, *, admin: bool = False) -> Any:
    """Signed-in client; every JSON response is checked for forbidden words."""
    client = client_for(user, mfa=admin)
    for verb in ("get", "post"):
        original = getattr(client, verb)

        def checked(*args: Any, _call: Any = original, **kwargs: Any) -> Any:
            response = _call(*args, **kwargs)
            assert_no_forbidden_words(response.content.decode(errors="replace"))
            return response

        setattr(client, verb, checked)
    return client


# --- running things ------------------------------------------------------------------------------------------------


def drain(dcc: Any) -> None:
    """Dispatch outbox events and run the on-commit work they queue, until nothing is left."""
    for _ in range(20):
        with dcc(execute=True):
            if not event_testing.drain():
                return
    raise AssertionError("events kept coming")


def emit_state(dcc: Any, contract: Contract, to: str, frm: str, event: str, *, payload: Any = None) -> None:
    with dcc(execute=True), transaction.atomic():
        body = {"contract_id": str(contract.pk), "from": frm, "to": to, "event": event}
        if payload is not None:
            body["payload"] = payload
        events.emit("contract.state_changed", body, dedupe_key=f"test:{contract.pk}:{to}")
    drain(dcc)


def make_contract(
    dcc: Any,
    terms: dict[str, Any] | None = None,
    *,
    status: str = "AWAITING_FUNDING",
    fee_rates: dict[str, str] | None = ONE,
    open_all: bool = False,
    investor: Any = None,
    founder: Any = None,
) -> Contract:
    """A CNTR contract from an agreed deal, walked DRAFT → PENDING_SIGNATURES → AWAITING_FUNDING with the real
    `contract.state_changed` events (fee freeze, held payment, phases, instructions). `open_all` opens later phases."""
    deal = agreed_deal(
        terms=dict(terms or LUMP), investor=investor or make_investor(), founder=founder or make_founder()
    )
    DealSummary.objects.filter(deal=deal).update(fee_rates=fee_rates or {})
    contract = contract_services.create_from_deal(deal, actor=None)
    drain(dcc)
    return advance(dcc, contract, status, open_all=open_all)


def advance(dcc: Any, contract: Contract, to: str = "AWAITING_FUNDING", *, open_all: bool = False) -> Contract:
    """Walk a DRAFT contract on to `to` (PENDING_SIGNATURES or AWAITING_FUNDING) with the real events."""
    if to == "DRAFT":
        return Contract.objects.get(pk=contract.pk)
    Contract.objects.filter(pk=contract.pk).update(status="PENDING_SIGNATURES")
    emit_state(dcc, contract, "PENDING_SIGNATURES", "DRAFT", "sent_for_signature")
    if to == "PENDING_SIGNATURES":
        return Contract.objects.get(pk=contract.pk)
    Contract.objects.filter(pk=contract.pk).update(status="AWAITING_FUNDING")
    emit_state(dcc, contract, "AWAITING_FUNDING", "PENDING_SIGNATURES", "all_signed")
    if open_all:  # later phases open now; the 10-minute beat issues their instructions
        FundingPhase.objects.filter(contract=contract).update(opens_at=timezone.now() - timedelta(days=1))
        with dcc(execute=True):
            services.open_due_phases()
        drain(dcc)
    return Contract.objects.get(pk=contract.pk)


def phase(contract: Contract, seq: int = 1) -> FundingPhase:
    return FundingPhase.objects.get(contract=contract, seq=seq)


def issue(dcc: Any, contract: Contract, seq: int = 1) -> FundingPhase:
    with dcc(execute=True):
        return services.issue_instructions(phase(contract, seq).pk, automatic=False)


def pay(dcc: Any, contract: Contract, seq: int = 1) -> FundingPhase:
    """Instructions (reused when live), `simulate_success`, then drain. Returns the refreshed phase."""
    p = issue(dcc, contract, seq)
    with dcc(execute=True):
        assert fake_payments.simulate_success(p.payment_request_ref).delivered_status == 200
    drain(dcc)
    return phase(contract, seq)


def terminate(dcc: Any, contract: Contract, admin: Any, *, refund: str = "remaining") -> None:
    with dcc(execute=True):
        contracts.transition(
            contract.pk,
            "terminated_admin",
            actor=Actor.admin(admin),
            payload={"reason": "Ending this contract for the test.", "refund": refund},
        )
    drain(dcc)


def success_data(contract: Contract, p: FundingPhase, **changes: Any) -> dict[str, Any]:
    """The `data` of a `payment_request.succeeded` event for phase `p`, as the processor would send it."""
    hp = held_payment(contract)
    data = {
        "payment_request_id": p.payment_request_ref,
        "charge_id": f"chg_{uuid.uuid4().hex[:10]}",
        "amount_minor": p.amount_due_minor,
        "currency": p.currency,
        "method": "ach_debit",
        "metadata": {
            "kind": "funding",
            "contract_id": str(contract.pk),
            "phase_id": str(p.pk),
            "seq": str(p.seq),
            "transfer_group": hp.transfer_group,
            "investor_id": str(contract.investor_id),
        },
        "failure_code": None,
        "return_code": None,
        "fee_minor": 0,
    }
    data.update(changes)
    return data


def send_event(dcc: Any, type_: str, data: dict[str, Any], *, event_id: str | None = None) -> Any:
    """Sign and post one webhook event, then drain. Returns the HTTP response."""
    event = {"id": event_id or f"evt_{uuid.uuid4().hex[:12]}", "type": type_, "created": int(time.time()), "data": data}
    body, headers = fake_payments.signed_webhook(event)
    with dcc(execute=True):
        response = Client().post(WEBHOOK, data=body, content_type="application/json", headers=headers)
    drain(dcc)
    return response


def run_deadlines(dcc: Any, now: Any) -> Any:
    with dcc(execute=True):
        stats = deadlines.process(now)
    drain(dcc)
    return stats


def status(contract: Contract) -> str:
    return Contract.objects.get(pk=contract.pk).status


def held_payment(contract: Contract) -> HeldPayment:
    return HeldPayment.objects.get(contract=contract)


def account_balance(contract: Contract) -> int:
    """The fake processor's financial account balance of the contract."""
    return payments.provider().financial_account_balance(held_payment(contract).financial_account_id)


def notifications_for(user: Any, type_: str | None = None) -> Any:
    qs = Notification.objects.filter(user=user)
    return qs.filter(type=type_) if type_ else qs


def super_admin() -> Any:
    return AdminFactory(super=True)


# --- invariants ----------------------------------------------------------------------------------------------------


def assert_no_forbidden_words(text: str) -> None:
    lowered = text.lower()
    for word in FORBIDDEN_WORDS:
        assert word not in lowered, f"{word!r} found in: {text[:300]}"


def assert_balanced() -> None:
    """`manage.py ledger_check`: every entry balances (raises CommandError otherwise)."""
    out = StringIO()
    call_command("ledger_check", stdout=out)
    assert "ok: every entry balances" in out.getvalue() or "no ledger entries" in out.getvalue()


class _Words(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


# --- fixtures ------------------------------------------------------------------------------------------------------


@pytest.fixture
def fund_env(settings: Any) -> Iterator[None]:
    """Eager Celery, fake processor reset, client delivery; after the test: ledger balanced, no forbidden words."""
    from config.celery import app

    settings.FAKE_PAYMENTS_STORE = "memory"
    settings.FAKE_PAYMENTS_DELIVER = True
    settings.FAKE_PAYMENTS_DELIVERY = "client"
    fake_payments.reset()
    words = _Words()
    root = logging.getLogger()
    root.addHandler(words)
    app.conf.task_always_eager = True
    try:
        yield
        assert_balanced()
        for message in words.messages:
            assert_no_forbidden_words(message)
        for body, payload in Notification.objects.values_list("body", "payload"):
            assert_no_forbidden_words(f"{body} {payload}")
    finally:
        app.conf.task_always_eager = False
        root.removeHandler(words)
        fake_payments.reset()


@pytest.fixture
def dcc(django_capture_on_commit_callbacks: Any) -> Any:
    return django_capture_on_commit_callbacks


@pytest.fixture
def admin() -> Any:
    return super_admin()


@pytest.fixture
def stranger() -> Any:
    return make_investor()
