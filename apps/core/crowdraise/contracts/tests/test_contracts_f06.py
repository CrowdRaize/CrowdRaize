from typing import Any
from uuid import uuid4

import pytest

from crowdraise.contracts import services
from crowdraise.contracts.models import Contract
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.events.models import OutboxEvent

pytestmark = pytest.mark.django_db


def post(user: Any, path: str, body: dict[str, str] | None = None) -> Any:
    return client_for(user).post(API + path, body or {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))


def test_cntr_f06_mutual_termination() -> None:
    contract = services.create_from_deal(agreed_deal(), actor=None)
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    path = f"/contracts/{contract.pk}/terminate"
    data = {"reason": "Both parties want to conclude the agreement."}
    result = post(contract.investor, path, data)
    assert result.status_code == 201, result.content
    assert post(contract.investor, path, data).json()["error"]["code"] == "termination_request_exists"
    agree = f"{path}/{result.json()['id']}/agree"
    assert post(contract.investor, agree).json()["error"]["code"] == "cannot_agree_own_request"
    result = post(contract.founder, agree)
    assert result.status_code == 200 and result.json()["status"] == "TERMINATED"
    event = OutboxEvent.objects.get(type="contract.state_changed", payload__event="terminated_mutual")
    assert event.payload["payload"]["refund"] == "remaining"


def test_cntr_f06_expired_and_disputed_requests() -> None:
    from django.utils import timezone

    from crowdraise.contracts.models import TerminationRequest
    from crowdraise.contracts.tasks import expire_termination_requests
    from crowdraise.disputes.services import raise_

    contract = services.create_from_deal(agreed_deal(), actor=None)
    Contract.objects.filter(pk=contract.pk).update(status="ACTIVE")
    path = f"/contracts/{contract.pk}/terminate"
    data = {"reason": "Please conclude this agreement."}
    row_id = post(contract.investor, path, data).json()["id"]
    TerminationRequest.objects.filter(pk=row_id).update(expires_at=timezone.now())
    assert expire_termination_requests() == 1
    assert expire_termination_requests() == 0
    expired = post(contract.founder, f"{path}/{row_id}/agree")
    assert expired.json()["error"]["code"] == "termination_request_expired"
    new_id = post(contract.investor, path, data).json()["id"]
    raise_(subject_type="contract", subject_id=contract.pk, raised_by=contract.founder, reason=data["reason"])
    assert TerminationRequest.objects.get(pk=new_id).ended_reason == "state_changed"
    assert post(contract.founder, f"{path}/{new_id}/agree").json()["error"]["code"] == "termination_request_closed"


def test_cntr_f06_hold_admin_and_abandon(caplog: pytest.LogCaptureFixture) -> None:
    from django.db import transaction

    from crowdraise.auth.tests.factories import AdminFactory
    from crowdraise.events import emit
    from crowdraise.events.testing import drain

    data = {"reason": "Please conclude this agreement."}
    admin = AdminFactory(permissions=["contracts"])
    for status, refund in [("DRAFT", "none"), ("ACTIVE", "remaining")]:
        contract = services.create_from_deal(agreed_deal(), actor=None)
        path = f"/contracts/{contract.pk}/terminate"
        Contract.objects.filter(pk=contract.pk).update(status=status)
        if status == "ACTIVE":
            row_id = post(contract.founder, path, data).json()["id"]
            detail = client_for(contract.investor).get(f"{API}/contracts/{contract.pk}").json()
            assert detail["pending_termination"]["id"] == row_id
            Contract.objects.filter(pk=contract.pk).update(on_hold=True)
            assert post(contract.founder, path, data).json()["error"]["code"] == "contract_on_hold"
            assert post(contract.investor, f"{path}/{row_id}/agree").json()["error"]["code"] == "contract_on_hold"
        result = client_for(admin, mfa=True).post(API + path, data, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        assert result.status_code == 200, result.content
        assert result.json()["status"] == "TERMINATED"
        event = OutboxEvent.objects.get(
            type="contract.state_changed", payload__event="terminated_admin", payload__contract_id=str(contract.pk)
        )
        assert event.payload["payload"]["refund"] == refund
    for status, expected in [("DRAFT", "TERMINATED"), ("AWAITING_FUNDING", "AWAITING_FUNDING")]:
        contract = services.create_from_deal(agreed_deal(), actor=None)
        Contract.objects.filter(pk=contract.pk).update(status=status)
        with transaction.atomic():
            emit("deal.abandoned", {"deal_id": str(contract.deal_id), "abandoned_by": "investor"})
        drain()
        contract.refresh_from_db()
        assert contract.status == expected
    assert "contract.abandon_ignored" in caplog.text
