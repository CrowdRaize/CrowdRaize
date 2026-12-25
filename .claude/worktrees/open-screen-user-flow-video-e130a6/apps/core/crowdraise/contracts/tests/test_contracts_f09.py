import pytest

from crowdraise import contracts
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.contracts import services
from crowdraise.contracts.models import ContractHold
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.contracts.transitions import Actor
from crowdraise.events.models import OutboxEvent
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db(transaction=True)


def test_cntr_f09_overlapping_holds_history_and_terminal_cleanup() -> None:
    contract = services.create_from_deal(agreed_deal(), actor=None)
    admin = AdminFactory(permissions=["contracts"])
    private = "Clause four requires additional review."
    held = contracts.set_hold(contract, "ai_review", private, Actor.system("legal"))
    assert held.status == "DRAFT" and held.on_hold and held.status_version == contract.status_version + 1
    replay = contracts.set_hold(contract, "ai_review", private, Actor.system("legal"))
    assert replay.status_version == held.status_version
    payloads = list(
        OutboxEvent.objects.filter(type="notification.requested", payload__event_type="contract.held").values_list(
            "payload", flat=True
        )
    )
    assert len(payloads) == 2 and private not in str(payloads)
    assert OutboxEvent.objects.filter(type="contract.held").count() == 1
    path = f"{API}/contracts/{contract.pk}"
    detail = client_for(contract.investor).get(path).json()
    assert detail["on_hold"] and detail["hold_source"] == "ai_review"
    assert "holds" not in detail and "hold_reason" not in detail
    assert client_for(admin, mfa=True).get(path).json()["holds"][0]["reason"] == private
    history = client_for(contract.investor).get(path + "/history").json()["results"]
    assert history[-1]["label"] == "Placed on hold" and history[-1]["source"] == "ai_review"
    assert private not in str(history)
    for actor in (Actor.system(), Actor.user(contract.investor)):
        with pytest.raises(DomainError) as error:
            contracts.clear_hold(contract, actor, "Reviewed and cleared.")
        assert error.value.code == "forbidden_role"
    contracts.set_hold(contract.pk, "suspension", "account_suspended", Actor.system())
    remaining = contracts.clear_hold(contract, Actor.admin(admin), "Reviewed and cleared.", source="ai_review")
    assert remaining.on_hold and remaining.hold_source == "suspension"
    ended = contracts.terminate_by_admin(contract.pk, admin=admin, reason="End the held agreement.")
    assert not ended.on_hold and not ended.hold_reason and not ended.hold_source
    assert ContractHold.objects.get(contract=contract, source="suspension").clear_reason == "contract_ended"


def test_cntr_f09_suspension_events() -> None:
    from crowdraise.events.testing import drain

    admin = AdminFactory(permissions=["accounts"])
    first = services.create_from_deal(agreed_deal(), actor=None)
    second = services.create_from_deal(agreed_deal(investor=first.investor), actor=None)
    api = client_for(admin, mfa=True)
    path = f"{API}/admin/users/{first.investor_id}"
    response = api.post(path + "/suspend", {"reason": "Account requires a policy review."}, format="json")
    assert response.status_code == 200, response.content
    drain()
    for contract in (first, second):
        contract.refresh_from_db()
        assert contract.hold_source == "suspension"
    third = services.create_from_deal(agreed_deal(investor=first.investor), actor=None)
    drain()
    third.refresh_from_db()
    assert third.hold_source == "suspension"
    response = api.post(path + "/reactivate", {"reason": "Account review has been completed."}, format="json")
    assert response.status_code == 200, response.content
    drain()
    for contract in (first, second, third):
        contract.refresh_from_db()
        assert contract.on_hold


def test_cntr_f09_hold_sensitive_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    from uuid import uuid4

    from django.utils import timezone

    from crowdraise.contracts import cooling_off
    from crowdraise.contracts.models import Contract
    from crowdraise.onboarding import eligibility

    contract = services.create_from_deal(agreed_deal(), actor=None)
    admin = Actor.admin(AdminFactory(permissions=["contracts"]))
    contracts.set_hold(contract, "admin", "Review required.", admin)
    args = {"both_approved": True, "numeric_verification_passed": True}
    with pytest.raises(DomainError) as error:
        services.transition(contract.pk, "send_for_signature", actor=Actor.system(), payload=args)
    assert error.value.code == "contract_on_hold"
    contracts.clear_hold(contract, admin, "Review has concluded.")
    monkeypatch.setattr(eligibility, "require_accreditation_check", lambda user: None)
    signed = services.transition(contract.pk, "send_for_signature", actor=Actor.system(), payload=args)
    assert signed.status == "PENDING_SIGNATURES" and not signed.on_hold

    Contract.objects.filter(pk=contract.pk).update(status="COOLING_OFF", cooling_off_ends_at=timezone.now())
    contracts.set_hold(contract, "admin", "Review required.", admin)
    assert cooling_off.fire_elapsed() == {"due": 0, "advanced": 0}
    with pytest.raises(DomainError) as error:
        services.transition(contract.pk, "cooling_off_elapsed", actor=Actor.system())
    assert error.value.code == "contract_on_hold"
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    contract.refresh_from_db()
    assert not contracts.can_release(contract)
    with pytest.raises(contracts.ReleaseNotAuthorized) as blocked:
        contracts.issue_release_authorization(contract.pk, uuid4(), 100, actor=contract.founder)
    assert blocked.value.details["reasons"] == ["on_hold"]
    result = client_for(contract.investor).post(
        f"{API}/contracts/{contract.pk}/terminate",
        {"reason": "Please end the agreement."},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )
    assert result.json()["error"]["code"] == "contract_on_hold"
