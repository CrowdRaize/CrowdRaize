"""Contracts module journeys, including HTTP smoke and a real gateway latency check."""

import statistics
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from django.db import transaction
from django.utils import timezone
from openapi_spec_validator import validate

from crowdraise import contracts
from crowdraise.accounts.models import Role, User
from crowdraise.audit.models import AuditLog
from crowdraise.audit.pii import assert_no_pii
from crowdraise.auth.tests.factories import PASSWORD, AdminFactory, UserFactory
from crowdraise.contracts import cooling_off, services, transitions
from crowdraise.contracts.models import Contract, TerminationRequest
from crowdraise.contracts.tests.helpers import API, agreed_deal, client_for
from crowdraise.contracts.transitions import Actor
from crowdraise.disputes import registry
from crowdraise.disputes.models import Dispute
from crowdraise.disputes.services import raise_ as contracts_raise
from crowdraise.events import emit
from crowdraise.events.models import OutboxEvent
from crowdraise.events.testing import drain
from crowdraise.notifications.models import Notification
from crowdraise.onboarding.models import AccreditationCheck
from crowdraise.platform.errors import DomainError
from crowdraise.platform.tests.pipeline.conftest import (
    CoreServer,
    Service,
    Socket,
    core_server,
    gateway,
    open_socket,
)

# These imported pytest fixtures share the Core process, test database, and Redis with the platform pipeline.
__all__ = ["core_server", "gateway", "open_socket"]

pytestmark = pytest.mark.django_db(transaction=True)
REASON = "Please review the terms of this agreement."


def draft(*, investor: User | None = None) -> Contract:
    deal = agreed_deal(investor=investor)
    with transaction.atomic():
        emit("deal.agreed", {"deal_id": str(deal.pk), "summary_version": 1}, dedupe_key=f"agreed:{deal.pk}")
    drain()
    return Contract.objects.get(deal=deal)


def fund(contract: Contract) -> Contract:
    now = timezone.now()
    AccreditationCheck.objects.create(
        investor=contract.investor,
        provider="fake",
        method="income",
        status="verified",
        provider_ref=str(uuid4()),
        started_at=now,
        verified_at=now,
        expires_at=now + timedelta(days=60),
    )
    services.transition(
        contract.pk,
        "send_for_signature",
        actor=Actor.system(),
        payload={"both_approved": True, "numeric_verification_passed": True},
    )
    services.transition(
        contract.pk, "envelope_completed", actor=Actor.webhook("signature"), payload={"envelope_id": "test"}
    )
    return services.transition(contract.pk, "lump_sum_paid", actor=Actor.webhook("payment"), payload={"phase_seq": 1})


def active(*, investor: User | None = None, time_machine: Any) -> Contract:
    contract = fund(draft(investor=investor))
    assert contract.cooling_off_ends_at is not None
    time_machine.move_to(contract.cooling_off_ends_at + timedelta(seconds=1))
    assert cooling_off.fire_elapsed() == {"due": 1, "advanced": 1}
    contract.refresh_from_db()
    return contract


def login(http: httpx.Client, user: User) -> str:
    response = http.post(
        f"{API}/auth/login", json={"email": user.email, "password": PASSWORD}, headers={"X-Client": "mobile"}
    )
    assert response.status_code == 200
    return str(response.json()["access_token"])


def headers(access: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access}"}


def test_cntr_p01_p05_t40_reconcile_and_gateway_latency(
    core_server: CoreServer,
    gateway: Service,
    open_socket: Callable[..., Socket],
    time_machine: Any,
) -> None:
    deal = agreed_deal()
    with httpx.Client(base_url=core_server.url) as http:
        founder, investor = login(http, deal.founder), login(http, deal.investor)
        sockets = [
            open_socket(gateway.url, f"dashboard:{user.pk}", bearer, wait=True)
            for user, bearer in [(deal.founder, founder), (deal.investor, investor)]
        ]
        with transaction.atomic():
            emit("deal.agreed", {"deal_id": str(deal.pk), "summary_version": 1}, dedupe_key=f"agreed:{deal.pk}")
        drain()
        contract = Contract.objects.get(deal=deal)
        funded = fund(contract)
        before = timezone.now()
        assert funded.cooling_off_ends_at is not None
        time_machine.move_to(funded.cooling_off_ends_at + timedelta(seconds=1))
        assert cooling_off.fire_elapsed()["advanced"] == 1
        time_machine.move_to(before)

        def read_state(sock: Socket, version: int) -> None:
            messages = sock.messages_until(lambda msg: msg["type"] == "contract.state", timeout=2)
            assert messages
            data = messages[-1]["data"]
            assert data["contract_id"] == str(contract.pk) and data["status_version"] == version

        for version in range(2, 6):
            for sock in sockets:
                read_state(sock, version)
        history_response = http.get(f"{API}/contracts/{contract.pk}/history", headers=headers(founder))
        assert history_response.status_code == 200
        history = history_response.json()["results"]
        assert [row["status_version"] for row in history] == list(range(1, 6))
        assert history[-1]["to_status"] == "ACTIVE"
        samples: list[list[float]] = [[], []]
        for version in range(6, 56):
            start = time.perf_counter()
            services.transition(
                contract.pk, "milestone_approved", actor=Actor.system(), payload={"milestone_id": str(uuid4())}
            )
            for sock, durations in zip(sockets, samples, strict=True):
                read_state(sock, version)
                durations.append((time.perf_counter() - start) * 1000)
        p95 = [statistics.quantiles(durations, n=100, method="inclusive")[94] for durations in samples]
        print(f"P05 dashboard p95 milliseconds, founder={p95[0]:.1f}, investor={p95[1]:.1f}")  # noqa: T201
        assert len(samples[0]) == len(samples[1]) == 50
        assert max(p95) <= 2000


def test_cntr_p02_http_smoke_and_dispute_freeze(core_server: CoreServer) -> None:
    contract = draft()
    outsider = UserFactory(role=Role.ENGINEER)
    path = f"{API}/contracts/{contract.pk}"
    with httpx.Client(base_url=core_server.url) as http:
        founder = headers(login(http, contract.founder))
        investor = headers(login(http, contract.investor))
        other = headers(login(http, outsider))
        assert http.get(f"{API}/contracts", headers=investor).json()["results"][0]["status"] == "DRAFT"
        detail = http.get(path, headers=founder).json()
        assert detail["status_version"] == 1 and "hold_reason" not in detail
        assert detail["terms_snapshot"]["fees"] == {"investor_pct": "1.00", "founder_pct": "1.50"}
        assert http.get(path, headers=other).status_code == 404
        fund(contract)
        history = http.get(path + "/history", headers=investor).json()["results"]
        assert [row["event"] for row in history] == [
            "created",
            "send_for_signature",
            "envelope_completed",
            "lump_sum_paid",
        ]
        detail = http.get(path, headers=investor).json()
        assert detail["status"] == "COOLING_OFF" and detail["countdowns"]["cooling_off_days"] == 14
        result = http.post(
            path + "/withdraw", json={"reason": REASON}, headers={**investor, "Idempotency-Key": str(uuid4())}
        )
        assert result.status_code == 201, result.content
        dispute = result.json()
        assert (dispute["kind"], dispute["status"], dispute["requested_outcome"]) == (
            "cooling_off_cancellation",
            "open",
            "refund",
        )
        duplicate = http.post(
            path + "/withdraw", json={"reason": REASON}, headers={**investor, "Idempotency-Key": str(uuid4())}
        )
        assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "dispute_already_open"
        assert (
            http.post(path + "/withdraw", json={}, headers=founder).json()["error"]["code"]
            == "idempotency_key_required"
        )
        assert http.get(path, headers=founder).json()["open_dispute"]["id"] == dispute["id"]
    with pytest.raises(contracts.ReleaseNotAuthorized):
        contracts.issue_release_authorization(contract.pk, uuid4(), 100, actor=None)
    with pytest.raises(DomainError) as invalid:
        contracts.set_hold(contract, "admin", "Invalid smoke hold.", Actor.system())
    assert invalid.value.code == "forbidden_role"
    ended = services.transition(
        contract.pk,
        "dispute_resolved_terminate",
        actor=Actor.system(),
        payload={"dispute_id": dispute["id"], "refund": "full"},
    )
    assert ended.status == "TERMINATED" and not contracts.can_release(ended)
    event = OutboxEvent.objects.get(type="contract.state_changed", payload__event="dispute_resolved_terminate")
    assert event.payload["payload"]["refund"] == "full"


def test_cntr_p03_p08_release_resume_and_private_artifacts(
    core_server: CoreServer,
    gateway: Service,
    open_socket: Callable[..., Socket],
    time_machine: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    before = timezone.now()
    contract = active(time_machine=time_machine)
    time_machine.move_to(before)
    with httpx.Client(base_url=core_server.url) as http:
        bearer = login(http, contract.investor)
    ws = open_socket(gateway.url, f"dashboard:{contract.investor_id}", bearer, wait=True)
    actor = Actor.admin(AdminFactory(permissions=["contracts"]))
    milestone = uuid4()
    issued = contracts.issue_release_authorization(contract.pk, milestone, 100, actor=None)
    reason = "Internal review of the payment clause."
    contracts.set_hold(contract, "admin", reason, actor)
    with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized) as blocked:
        contracts.consume_release_authorization(contract.pk, milestone, 100, issued.token, actor=None)
    assert blocked.value.details["reasons"] == ["on_hold"]
    contracts.clear_hold(contract, actor, "The contract review has concluded.")
    with transaction.atomic():
        contracts.consume_release_authorization(contract.pk, milestone, 100, issued.token, actor=None)
    with transaction.atomic(), pytest.raises(contracts.ReleaseNotAuthorized) as used:
        contracts.consume_release_authorization(contract.pk, milestone, 100, issued.token, actor=None)
    assert used.value.details["reasons"] == ["invalid_or_used_token"]
    audit = list(AuditLog.objects.filter(target_id=str(contract.pk)).values("action", "data"))
    assert [row["action"] for row in audit if row["action"].startswith("release.")] == [
        "release.authorization_issued",
        "release.authorization_consumed",
    ]
    # F09 requires this reason in privileged audit. P08 asks for removal, which is still an open spec conflict.
    assert [row["data"]["reason"] for row in audit if row["action"] == "contract.hold_set"] == [reason]
    drain()
    outbox = list(OutboxEvent.objects.values_list("payload", flat=True))
    delivered = list(Notification.objects.values("body", "payload"))
    frames = ws.messages_until(
        lambda msg: msg["type"] == "contract.state" and not msg["data"]["on_hold"],
        timeout=2,
    )
    assert [msg["data"]["on_hold"] for msg in frames if msg["type"] == "contract.state"] == [True, False]
    participant = client_for(contract.investor)
    public = [
        participant.get(f"{API}/contracts/{contract.pk}").json(),
        participant.get(f"{API}/contracts/{contract.pk}/history").json(),
        outbox,
        delivered,
        frames,
        caplog.text,
    ]
    assert_no_pii(audit)
    assert_no_pii(outbox)
    if issued.token in repr([audit, public]):
        pytest.fail("A release secret appeared in a captured artifact.")
    assert all(word not in repr(public).lower() for word in ("es" + "crow", "cus" + "tody"))
    if reason in repr(public):
        pytest.fail("A hold reason appeared outside privileged audit.")


def test_cntr_p04_suspension_only_holds_nonterminal_contracts(time_machine: Any) -> None:
    investor = UserFactory(role=Role.INVESTOR)
    first = draft(investor=investor)
    second = active(investor=investor, time_machine=time_machine)
    ended = contracts.cancel(draft(investor=investor).pk, actor=Actor.system(), reason="Pipeline cleanup")
    admin = AdminFactory(permissions=["accounts", "contracts"])
    actor = Actor.admin(admin)
    contracts.set_hold(first, "ai_review", "Pending review.", Actor.system())
    api = client_for(admin, mfa=True)
    url = f"{API}/admin/users/{investor.pk}"
    assert api.post(url + "/suspend", {"reason": REASON}, format="json").status_code == 200
    drain()
    for contract in (first, second):
        contract.refresh_from_db()
        assert contract.hold_source == "suspension"
    ended.refresh_from_db()
    assert ended.status == "TERMINATED" and not ended.on_hold
    assert contracts.clear_hold(first, actor, REASON, source="ai_review").on_hold
    assert api.post(url + "/reactivate", {"reason": REASON}, format="json").status_code == 200
    drain()
    for contract in (first, second):
        contract.refresh_from_db()
        assert contract.hold_source == "suspension"


def test_cntr_p06_mutual_termination_after_dispute(time_machine: Any) -> None:
    contract = active(time_machine=time_machine)
    founder, investor = client_for(contract.founder), client_for(contract.investor)
    path = f"{API}/contracts/{contract.pk}/terminate"

    def start() -> str:
        response = founder.post(path, {"reason": REASON}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
        assert response.status_code == 201
        return str(response.json()["id"])

    old = start()
    result = investor.post(
        f"{API}/disputes",
        {
            "subject_type": "contract",
            "subject_id": str(contract.pk),
            "reason": REASON,
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )
    assert result.status_code == 201, result.content
    dispute_id = result.json()["id"]
    assert TerminationRequest.objects.get(pk=old).ended_reason == "state_changed"
    with transaction.atomic():
        Dispute.objects.filter(pk=dispute_id).update(status="resolved")
        services.transition(
            contract.pk,
            "dispute_resolved_continue",
            actor=Actor.system(),
            payload={"dispute_id": dispute_id, "raised_from_status": "ACTIVE"},
        )
    new = start()
    assert new != old
    result = investor.post(f"{path}/{new}/agree", HTTP_IDEMPOTENCY_KEY=str(uuid4()))
    assert result.status_code == 200 and result.json()["status"] == "TERMINATED"


@pytest.mark.parametrize("subject_type", ["milestone", "payout", "purchase"])
def test_cntr_p07_registered_subject_uses_its_own_window_and_freeze(
    subject_type: str,
    monkeypatch: pytest.MonkeyPatch,
    time_machine: Any,
) -> None:
    contract = active(time_machine=time_machine)
    subject_id = uuid4()
    expires = timezone.now() + timedelta(days=14)
    frozen: list[UUID] = []

    def resolve(pk: UUID, user: User) -> registry.SubjectContext | None:
        if pk != subject_id or user.pk != contract.investor_id:
            return None
        return registry.SubjectContext(
            contract if subject_type == "milestone" else None,
            subject_id if subject_type == "purchase" else None,
            contract.founder_id,
            100,
            "USD",
            timezone.now() < expires,
            expires,
            False,
        )

    def freeze(dispute: Dispute) -> None:
        frozen.append(dispute.pk)

    monkeypatch.setattr(registry, "_subjects", registry._subjects.copy())
    registry._subjects.pop(subject_type, None)  # MILE-F10 registers the real `milestone` subject
    registry.register_subject(subject_type, resolve=resolve, freeze=freeze)

    def submit(user: User, kind: str = subject_type, pk: UUID = subject_id) -> Dispute:
        return contracts_raise(subject_type=kind, subject_id=pk, raised_by=user, reason=REASON)

    with pytest.raises(DomainError) as denied:
        submit(contract.founder)
    assert denied.value.status == 404
    first = submit(contract.investor)
    second = submit(contract.investor)
    assert frozen == [first.pk, second.pk] and first.frozen_amount_minor == 100
    contract.refresh_from_db()
    assert contract.status == "ACTIVE"
    submit(contract.investor, "contract", contract.pk)
    with pytest.raises(DomainError) as duplicate:
        submit(contract.investor, "contract", contract.pk)
    assert duplicate.value.code == "dispute_already_open"
    time_machine.move_to(expires + timedelta(seconds=1))
    with pytest.raises(DomainError) as closed:
        submit(contract.investor)
    assert closed.value.code == "dispute_window_closed"


def test_cntr_p09_openapi_contract(core_server: CoreServer) -> None:
    response = httpx.get(f"{core_server.url}{API}/schema", headers={"Accept": "application/json"})
    assert response.status_code == 200
    schema = response.json()
    validate(schema)
    operations = {
        (path, method)
        for path, methods in schema["paths"].items()
        if path.startswith(("/api/v1/contracts", "/api/v1/disputes"))
        for method in methods
    }
    normalized = {(path.replace("{contract_id}", "{id}"), method) for path, method in operations}
    assert normalized == {
        (f"{API}/contracts", "get"),
        (f"{API}/contracts", "post"),
        (f"{API}/contracts/{{id}}", "get"),
        (f"{API}/contracts/{{id}}/history", "get"),
        (f"{API}/contracts/{{id}}/disputes", "get"),
        (f"{API}/contracts/{{id}}/withdraw", "post"),
        (f"{API}/contracts/{{id}}/terminate", "post"),
        (f"{API}/contracts/{{id}}/terminate/{{request_id}}/agree", "post"),
        # FUND (F03, F04, F06, F09) adds its contract-scoped read and pay routes.
        (f"{API}/contracts/{{id}}/held-payment", "get"),
        (f"{API}/contracts/{{id}}/phases", "get"),
        (f"{API}/contracts/{{id}}/phases/{{seq}}/funding-instructions", "get"),
        (f"{API}/contracts/{{id}}/phases/{{seq}}/funding-instructions", "post"),
        (f"{API}/contracts/{{id}}/fees", "get"),
        (f"{API}/contracts/{{id}}/refunds", "get"),
        # MILE (F01) adds the milestone list.
        (f"{API}/contracts/{{id}}/milestones", "get"),
        # MILE (F08) adds the contract statement.
        (f"{API}/contracts/{{id}}/statement", "get"),
        # LEGAL: draft review, signing and signed document access.
        (f"{API}/contracts/{{id}}/draft", "get"),
        (f"{API}/contracts/{{id}}/draft", "post"),
        (f"{API}/contracts/{{id}}/pdf", "get"),
        (f"{API}/contracts/{{id}}/draft/approve", "post"),
        (f"{API}/contracts/{{id}}/draft/request-changes", "post"),
        (f"{API}/contracts/{{id}}/send", "post"),
        (f"{API}/contracts/{{id}}/signing-url", "post"),
        (f"{API}/contracts/{{id}}/draft/clauses", "put"),
        (f"{API}/contracts/{{id}}/versions", "get"),
        (f"{API}/contracts/{{id}}/signatures", "get"),
        (f"{API}/contracts/{{id}}/signed-pdf", "get"),
        (f"{API}/contracts/{{id}}/draft/review", "post"),
        (f"{API}/contracts/{{id}}/briefing", "get"),
        (f"{API}/contracts/{{id}}/record", "get"),
        (f"{API}/disputes", "post"),
        (f"{API}/disputes/{{id}}", "get"),
    }


def test_cntr_transition_table_validates_lifecycle_extensions(monkeypatch: pytest.MonkeyPatch) -> None:
    assert transitions.static_targets("dispute_resolved_continue") == {"ACTIVE", "COOLING_OFF"}
    assert transitions.static_targets("dispute_resolved_terminate") == {"TERMINATED"}

    def guard(ctx: transitions.GuardContext) -> None:
        raise DomainError("blocked_for_review", "Contract needs a review.", 409)

    monkeypatch.setattr(transitions.REGISTRY, "guards", {})
    transitions.register_guard("cancel", guard)
    with pytest.raises(DomainError) as blocked:
        services.transition(draft().pk, "cancel", actor=Actor.system(), payload={"reason": REASON})
    assert blocked.value.code == "blocked_for_review"
    with pytest.raises(ValueError, match="unknown contract event"):
        transitions.register_guard("future_event", guard)
    with pytest.raises(ValueError, match="unknown contract status"):
        transitions.register_enter_hook("future_status", guard)

    original = dict(transitions.TABLE)
    monkeypatch.setattr(transitions, "TABLE", {})
    with pytest.raises(AssertionError, match="26 pairs"):
        transitions._check_table()
    with pytest.raises(AssertionError, match="no terminated_admin"):
        transitions.assert_table_complete()
    monkeypatch.setattr(transitions, "TABLE", {**original, ("TERMINATED", "cancel"): transitions.Rule("DRAFT")})
    with pytest.raises(AssertionError, match="bad table row"):
        transitions.assert_table_complete()
    monkeypatch.setattr(transitions, "TABLE", {**original, ("DRAFT", "cancel"): transitions.Rule("future_status")})
    with pytest.raises(AssertionError, match="unknown target"):
        transitions.assert_table_complete()
