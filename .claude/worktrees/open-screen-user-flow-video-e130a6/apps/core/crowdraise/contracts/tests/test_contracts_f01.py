# mypy: ignore-errors
"""CNTR-F01 checks (the module test suite from tests/README.md is written later)."""

import pytest
from django.db import IntegrityError, connection, transaction

from crowdraise.accounts.models import Role
from crowdraise.auth.tests.factories import AdminFactory, UserFactory
from crowdraise.contracts.models import Contract, ContractTransition
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.deals.models import DealStatus
from crowdraise.events import emit
from crowdraise.events.testing import drain

pytestmark = pytest.mark.django_db(transaction=True)


def _run_agreed(deal, key=None):
    with transaction.atomic():
        emit("deal.agreed", {"deal_id": str(deal.pk), "summary_version": 1}, dedupe_key=key)
    drain()


def test_f01_agreed_deal_creates_draft_contract_once():
    deal = agreed_deal()
    _run_agreed(deal)
    contract = Contract.objects.get(deal=deal)
    assert contract.status == "DRAFT" and contract.status_version == 1
    assert contract.terms_snapshot["fees"] == {"investor_pct": "1.00", "founder_pct": "1.50"}
    assert contract.title == "Acme: Equity agreement"
    assert ContractTransition.objects.get(contract=contract).event == "created"
    deal.refresh_from_db()
    assert deal.status == DealStatus.CONTRACTING and deal.contract_id == contract.pk
    _run_agreed(deal, key="again")
    assert Contract.objects.filter(deal=deal).count() == 1


def test_f01_terms_are_immutable_but_title_is_not():
    deal = agreed_deal()
    _run_agreed(deal)
    contract = Contract.objects.get(deal=deal)
    Contract.objects.filter(pk=contract.pk).update(title="New title")
    with pytest.raises(Exception, match="contract_terms_immutable"), connection.cursor() as cursor:
        cursor.execute("UPDATE contracts_contract SET terms_snapshot = '{}'")


def test_f01_unsupported_currency_and_invalid_terms():
    from crowdraise.contracts import services
    from crowdraise.platform.errors import DomainError

    deal = agreed_deal(
        terms={"instrument": "equity", "investment_amount": 1, "funding_mode": "lump_sum", "currency": "EUR"}
    )
    with pytest.raises(DomainError) as exc:
        services.create_from_deal(deal, actor=None)
    assert exc.value.code == "unsupported_currency"
    bad = agreed_deal(terms={"instrument": "nope", "investment_amount": 0, "funding_mode": "x"})
    with pytest.raises(DomainError) as exc:
        services.create_from_deal(bad, actor=None)
    assert exc.value.code == "summary_invalid" and set(exc.value.details["fields"]) == {
        "instrument",
        "investment_amount",
        "funding_mode",
    }


def test_f01_api_visibility_and_admin_recovery_endpoint():
    deal = agreed_deal()
    _run_agreed(deal)
    contract = Contract.objects.get(deal=deal)
    founder, investor = deal.founder, deal.investor
    for user in (founder, investor):
        listing = client_for(user).get(f"{API}/contracts")
        assert listing.status_code == 200 and listing.json()["results"][0]["id"] == str(contract.pk)
    detail = client_for(founder).get(f"{API}/contracts/{contract.pk}")
    assert detail.status_code == 200
    assert "hold_reason" not in detail.json() and detail.json()["open_dispute"] is None
    assert client_for(UserFactory(role=Role.ENGINEER)).get(f"{API}/contracts").status_code == 403
    assert client_for(UserFactory(role=Role.INVESTOR)).get(f"{API}/contracts/{contract.pk}").status_code == 404
    assert client_for(founder).get(f"{API}/contracts?status=NOPE").status_code == 400
    body = {"deal_id": str(deal.pk), "reason": "Recover the missing contract."}
    headers = {"HTTP_IDEMPOTENCY_KEY": "k1"}
    assert client_for(founder).post(f"{API}/contracts", body, format="json", **headers).status_code == 403
    admin = AdminFactory(permissions=["contracts"])
    res = client_for(admin, mfa=True).post(f"{API}/contracts", body, format="json", **headers)
    assert res.status_code == 409 and res.json()["error"]["code"] == "contract_exists"
    admin_detail = client_for(admin).get(f"{API}/contracts/{contract.pk}")
    assert admin_detail.status_code == 200 and "hold_reason" in admin_detail.json()


def test_f01_only_one_open_contract_per_deal():
    deal = agreed_deal()
    _run_agreed(deal)
    contract = Contract.objects.get(deal=deal)
    with pytest.raises(IntegrityError):
        Contract.objects.create(
            deal=deal,
            summary_version=1,
            title="x",
            terms_snapshot=contract.terms_snapshot,
            currency="USD",
            funding_mode="lump_sum",
            founder=deal.founder,
            investor=deal.investor,
            startup=deal.startup,
        )


# ---- CNTR-F02 --------------------------------------------------------------------------------------------------


def _draft():
    deal = agreed_deal()
    _run_agreed(deal)
    return Contract.objects.get(deal=deal)


SEND = {"both_approved": True, "numeric_verification_passed": True}


def _sendable(contract):
    from crowdraise.onboarding.accreditation import service  # noqa: F401 - accreditation is checked for investors

    return contract


def test_f02_table_has_26_pairs_and_is_read_only():
    from crowdraise.contracts import transitions

    assert len(transitions.TABLE) == 26
    with pytest.raises(TypeError):
        transitions.TABLE[("DRAFT", "x")] = None
    assert transitions.allowed_events("TERMINATED") == []


def test_f02_illegal_and_version_conflict_and_hold(monkeypatch):
    from crowdraise.contracts import services
    from crowdraise.contracts.transitions import Actor
    from crowdraise.platform.errors import DomainError

    contract = _draft()
    with pytest.raises(DomainError) as exc:
        services.transition(contract.pk, "completed", actor=Actor.system(), payload={"all_milestones_released": True})
    assert exc.value.code == "illegal_transition" and exc.value.details == {"from": "DRAFT", "event": "completed"}
    with pytest.raises(DomainError) as exc:
        services.transition(contract.pk, "nope", actor=Actor.system())
    assert exc.value.code == "unknown_event"
    with pytest.raises(DomainError) as exc:
        services.transition(contract.pk, "cancel", actor=Actor.system(), payload={})
    assert exc.value.code == "invalid_transition_payload" and exc.value.details["missing"] == ["reason"]
    with pytest.raises(DomainError) as exc:
        services.transition(
            contract.pk, "cancel", actor=Actor.system(), payload={"reason": "x"}, expected_status_version=0
        )
    assert exc.value.code == "version_conflict"
    Contract.objects.filter(pk=contract.pk).update(on_hold=True)
    with pytest.raises(DomainError) as exc:
        services.transition(contract.pk, "send_for_signature", actor=Actor.system(), payload=SEND)
    assert exc.value.code == "contract_on_hold"
    contract.refresh_from_db()
    assert contract.status_version == 1


def test_f02_cancel_writes_history_event_and_notifications():
    from crowdraise.contracts import services
    from crowdraise.contracts.transitions import Actor
    from crowdraise.events.models import OutboxEvent
    from crowdraise.notifications.models import Notification

    contract = _draft()
    before = Notification.objects.count()
    out = services.transition(contract.pk, "cancel", actor=Actor.user(contract.founder), payload={"reason": "Changed"})
    assert out.status == "TERMINATED" and out.status_version == 2
    assert list(ContractTransition.objects.filter(contract=contract).values_list("event", flat=True)) == [
        "created",
        "cancel",
    ]
    assert OutboxEvent.objects.filter(type="contract.state_changed").count() == 1
    drain()
    assert Notification.objects.count() - before == 2
    founder = client_for(contract.founder)
    history = founder.get(f"{API}/contracts/{contract.pk}/history").json()
    assert [r["event"] for r in history["results"]] == ["created", "cancel"]
    assert history["results"][1]["label"] == "Cancelled" and history["results"][1]["actor_id"] == str(
        contract.founder.pk
    )
    investor_view = client_for(contract.investor).get(f"{API}/contracts/{contract.pk}/history").json()
    assert investor_view["results"][1]["actor_id"] is None
    assert client_for(UserFactory(role=Role.INVESTOR)).get(f"{API}/contracts/{contract.pk}/history").status_code == 404
    with pytest.raises(Exception, match="illegal_transition|cannot take"):
        services.transition(contract.pk, "cancel", actor=Actor.system(), payload={"reason": "again"})


# ---- CNTR-F03 / F04 -------------------------------------------------------------------------------------------


def _to_awaiting_funding(contract):
    from crowdraise.contracts import transitions
    from crowdraise.contracts.models import Contract

    Contract.objects.filter(pk=contract.pk).update(status="AWAITING_FUNDING", status_version=5)
    return transitions


def test_f04_cooling_off_timer_starts_and_elapses(time_machine):
    from datetime import timedelta

    from django.utils import timezone

    from crowdraise.contracts import cooling_off, services
    from crowdraise.contracts.transitions import Actor

    contract = _draft()
    _to_awaiting_funding(contract)
    out = services.transition(contract.pk, "lump_sum_paid", actor=Actor.webhook("psp"), payload={"phase_seq": 1})
    assert out.status == "COOLING_OFF" and out.cooling_off_ends_at - out.cooling_off_started_at == timedelta(days=14)
    assert cooling_off.fire_elapsed() == {"due": 0, "advanced": 0}
    time_machine.move_to(timezone.now() + timedelta(days=15))
    Contract.objects.filter(pk=contract.pk).update(on_hold=True)
    assert cooling_off.fire_elapsed() == {"due": 0, "advanced": 0}
    Contract.objects.filter(pk=contract.pk).update(on_hold=False)
    assert cooling_off.fire_elapsed() == {"due": 1, "advanced": 1}
    contract.refresh_from_db()
    assert contract.status == "ACTIVE" and contract.cooling_off_ends_at is not None
    assert cooling_off.fire_elapsed()["due"] == 0


def test_f04_dispute_return_keeps_the_original_timer():
    from crowdraise.contracts import services
    from crowdraise.contracts.transitions import Actor

    contract = _draft()
    _to_awaiting_funding(contract)
    first = services.transition(contract.pk, "lump_sum_paid", actor=Actor.webhook("psp"), payload={"phase_seq": 1})
    ends = first.cooling_off_ends_at
    services.transition(contract.pk, "dispute_raised", actor=Actor.system(), payload={"dispute_id": "d", "kind": "x"})
    back = services.transition(
        contract.pk,
        "dispute_resolved_continue",
        actor=Actor.system(),
        payload={"dispute_id": "d", "raised_from_status": "COOLING_OFF"},
    )
    assert back.status == "COOLING_OFF" and back.cooling_off_ends_at == ends


def test_f03_publishes_to_contract_and_both_dashboards(monkeypatch):
    from crowdraise.contracts import services
    from crowdraise.contracts.transitions import Actor
    from crowdraise.platform import rt

    sent = []
    contract = _draft()
    monkeypatch.setattr(rt, "_send", lambda channel, text: sent.append(channel))
    services.transition(contract.pk, "cancel", actor=Actor.system(), payload={"reason": "r"})
    assert sorted(sent) == sorted(
        [f"contract:{contract.pk}", f"dashboard:{contract.founder_id}", f"dashboard:{contract.investor_id}"]
    )
