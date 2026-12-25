# mypy: ignore-errors
"""MILE-T01 … MILE-T11: milestones from the signed contract and evidence submission (F01, F02)."""

import logging
import uuid
from datetime import UTC, datetime, time, timedelta

import pytest
from django.utils import timezone

from crowdraise import contracts
from crowdraise.audit.models import AuditLog
from crowdraise.contracts.models import Contract, ContractHold
from crowdraise.contracts.transitions import Actor
from crowdraise.disputes.models import Dispute
from crowdraise.events.models import OutboxEvent
from crowdraise.milestones import services
from crowdraise.milestones.models import Milestone
from crowdraise.milestones.tests.support import (
    TEXT,
    active_contract,
    admin,
    api,
    assert_balanced,
    drain,
    evidence_doc,
    make_contract,
    milestone,
    notifications_for,
    pay,
    submit,
    submitted,
    terms,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


def _rows(contract):
    return list(Milestone.objects.filter(contract=contract).order_by("seq"))


def test_mile_t01_two_milestones_created_once(dcc):
    body = terms((4_000_000, 6_000_000))
    contract = make_contract(dcc, body)
    rows = _rows(contract)
    assert [(m.seq, m.release_amount_minor, m.status) for m in rows] == [
        (1, 4_000_000, "pending"),
        (2, 6_000_000, "pending"),
    ]
    for m, item in zip(rows, body["milestones"], strict=True):
        expected = datetime.combine(datetime.fromisoformat(item["due_date"]).date(), time(23, 59, 59), tzinfo=UTC)
        assert m.due_at == expected
        assert m.currency == "USD" and m.released_amount_minor == 0
    # replaying the AWAITING_FUNDING event (and calling the service again) writes nothing new
    with dcc(execute=True):
        assert [m.pk for m in services.create_for_contract(contract.pk)] == [m.pk for m in rows]
    OutboxEvent.objects.filter(type="contract.state_changed").update(status="pending")
    drain(dcc)
    assert Milestone.objects.filter(contract=contract).count() == 2
    assert AuditLog.objects.filter(action="milestones.created", target_id=str(contract.pk)).count() == 1
    assert_balanced()


def test_mile_t02_lump_sum_without_milestones(dcc):
    with_end = make_contract(dcc, terms(term_days=200, milestones=[]))
    [m] = _rows(with_end)
    assert (m.seq, m.title, m.release_amount_minor) == (1, "Full release", 10_000_000)
    assert m.due_at == datetime.combine(with_end.term_end_date, time(23, 59, 59), tzinfo=UTC)

    start = timezone.now()
    without_end = make_contract(dcc, terms(term_days=None, milestones=[]))
    [m] = _rows(without_end)
    assert m.title == "Full release" and m.release_amount_minor == 10_000_000
    # FUND's helper walks the status without a transition row, so F01 counts from now (entered AWAITING_FUNDING)
    assert start + timedelta(days=90) <= m.due_at <= timezone.now() + timedelta(days=90)


@pytest.mark.parametrize(
    "problem",
    ["sum_differs", "repeated_seq", "decreasing_dates"],
)
def test_mile_t03_invalid_schedule_holds_the_contract(dcc, problem):
    watcher = admin(["contracts"])
    other = admin(["payouts"])
    body = terms((5_000_000, 5_000_000))
    if problem == "sum_differs":
        body["milestones"][1]["release_amount"] = 4_000_000
    elif problem == "repeated_seq":
        body["milestones"][1]["seq"] = 1
    else:
        first, second = body["milestones"]
        first["due_date"], second["due_date"] = second["due_date"], first["due_date"]
    contract = make_contract(dcc, body)
    assert not Milestone.objects.filter(contract=contract).exists()
    contract.refresh_from_db()
    assert contract.on_hold
    assert ContractHold.objects.filter(contract=contract, source="funding", cleared_at__isnull=True).exists()
    assert notifications_for(watcher, "milestone.schedule_invalid").count() == 1
    assert notifications_for(other, "milestone.schedule_invalid").count() == 0
    with dcc(execute=True):
        assert services.create_for_contract(contract.pk) == []
    drain(dcc)
    assert notifications_for(watcher, "milestone.schedule_invalid").count() == 1


def test_mile_t04_milestone_list_access(dcc, stranger):
    contract = active_contract(dcc, onboard=False)
    path = f"/api/v1/contracts/{contract.pk}/milestones"
    investor = api(contract.investor).get(path)
    assert investor.status_code == 200
    first = investor.json()["results"][0]
    assert (first["founder_fee_minor"], first["net_to_founder_minor"]) == (50_000, 4_950_000)
    assert first["payout_hold_until"] is None and first["release"] is None
    assert api(contract.founder).get(path).status_code == 200
    assert api(admin(["contracts"]), admin=True).get(path).status_code == 200
    denied = api(stranger).get(path)
    assert denied.status_code == 404 and denied.json()["error"]["code"] == "not_found"
    assert api(admin(["payouts"]), admin=True).get(path).status_code == 404


def test_mile_t05_submit_with_documents(dcc):
    contract = active_contract(dcc, onboard=False)
    docs = [evidence_doc(contract.founder), evidence_doc(contract.founder)]
    text = "x" * 40
    m = milestone(contract)
    before = timezone.now()
    response = submit(dcc, m, text=text, docs=[d.pk for d in docs])
    assert response.status_code == 200, response.content
    m.refresh_from_db()
    assert m.status == "submitted" and m.evidence["documents"] == [str(d.pk) for d in docs]
    assert m.review_deadline_at - m.submitted_at == timedelta(days=7) and m.submitted_at >= before - timedelta(
        seconds=5
    )
    assert notifications_for(contract.investor, "milestone.submitted").count() == 1
    assert response.json()["evidence"]["text"] == text
    for d in docs:
        assert api(contract.investor).get(f"/api/v1/files/{d.pk}").status_code == 200
    assert api(make_stranger()).get(f"/api/v1/files/{docs[0].pk}").status_code == 404


def make_stranger():
    from crowdraise.milestones.tests.support import make_investor

    return make_investor()


def test_mile_t06_submit_by_the_wrong_person(dcc, stranger):
    contract = active_contract(dcc, onboard=False)
    m = milestone(contract)
    investor = submit(dcc, m, user=contract.investor)
    assert (investor.status_code, investor.json()["error"]["code"]) == (403, "forbidden_role")
    other = submit(dcc, m, user=stranger)
    assert (other.status_code, other.json()["error"]["code"]) == (404, "not_found")
    assert milestone(contract).status == "pending"


def test_mile_t07_submit_validation(dcc):
    contract = active_contract(dcc, onboard=False)
    founder = contract.founder
    m = milestone(contract)
    someone = make_stranger()
    cases = [
        ({"text": "x" * 19}, "text"),
        ({"text": "x" * 5001}, "text"),
        ({"docs": [evidence_doc(founder).pk for _ in range(11)]}, "document_ids"),
        ({"docs": [evidence_doc(founder).pk] * 2}, "document_ids"),
        ({"docs": [evidence_doc(founder, scan="infected").pk]}, "document_ids"),
        ({"docs": [evidence_doc(someone).pk]}, "document_ids"),
        ({"docs": [evidence_doc(founder, kind="other").pk]}, "document_ids"),
        ({"docs": [uuid.uuid4()]}, "document_ids"),
    ]
    for kwargs, field in cases:
        docs = kwargs.get("docs")
        response = submit(dcc, m, text=kwargs.get("text", TEXT), docs=docs)
        assert response.status_code == 400, (kwargs, response.content)
        error = response.json()["error"]
        assert error["code"] == "validation_error" and field in error["details"]["fields"], error
    assert milestone(contract).status == "pending"


def test_mile_t08_contract_state_blocks_submission(dcc):
    cooling = make_contract(dcc, terms())
    pay(dcc, cooling)
    cooling.refresh_from_db()
    assert cooling.status == "COOLING_OFF"
    response = submit(dcc, milestone(cooling))
    assert (response.status_code, response.json()["error"]["code"]) == (409, "contract_not_active")

    held = active_contract(dcc, onboard=False)
    with dcc(execute=True):
        contracts.set_hold(held, "admin", "Checking the founder's documents.", Actor.admin(admin(["contracts"])))
    drain(dcc)
    response = submit(dcc, milestone(held))
    assert (response.status_code, response.json()["error"]["code"]) == (409, "contract_on_hold")

    disputed = active_contract(dcc, onboard=False)
    Dispute.objects.create(
        subject_type="contract",
        subject_id=disputed.pk,
        contract=disputed,
        freezes_contract=True,
        raised_by=disputed.investor,
        other_party=disputed.founder,
        kind="standard",
        reason="The founder stopped answering about the launch.",
        currency="USD",
    )
    response = submit(dcc, milestone(disputed))
    assert (response.status_code, response.json()["error"]["code"]) == (409, "dispute_open")


def test_mile_t09_submit_in_the_wrong_status(dcc):
    contract = active_contract(dcc)
    m = submitted(dcc, contract, 1)
    again = submit(dcc, m)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "invalid_status_transition")
    assert again.json()["error"]["details"] == {"status": "submitted"}
    Milestone.objects.filter(pk=m.pk).update(status="approved")
    approved = submit(dcc, m)
    assert (approved.status_code, approved.json()["error"]["code"]) == (409, "invalid_status_transition")


def test_mile_t10_idempotent_submission(dcc):
    contract = active_contract(dcc, onboard=False)
    m = milestone(contract)
    key = str(uuid.uuid4())
    first = submit(dcc, m, key=key)
    second = submit(dcc, m, key=key)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert notifications_for(contract.investor, "milestone.submitted").count() == 1
    missing = submit(dcc, milestone(contract, 2), key=None)
    assert (missing.status_code, missing.json()["error"]["code"]) == (400, "idempotency_key_required")


def test_mile_t11_evidence_text_stays_private(dcc, caplog):
    secret = "Confidential launch metrics: 1234 paying customers in week one."
    contract = active_contract(dcc, onboard=False)
    with caplog.at_level(logging.DEBUG):
        response = submit(dcc, milestone(contract), text=secret)
    assert response.status_code == 200
    for action, data in AuditLog.objects.values_list("action", "data"):
        assert secret not in str(data), action
    for type_, payload in OutboxEvent.objects.values_list("type", "payload"):
        assert secret not in str(payload), type_
    assert secret not in caplog.text
    for body, payload in notifications_for(contract.investor).values_list("body", "payload"):
        assert secret not in f"{body} {payload}"
    assert Contract.objects.get(pk=contract.pk).status == "ACTIVE"
