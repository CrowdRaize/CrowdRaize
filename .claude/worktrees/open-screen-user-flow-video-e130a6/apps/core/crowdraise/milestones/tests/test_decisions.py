# mypy: ignore-errors
"""MILE-T12 … MILE-T20: approval, rejection and escalation (F03)."""

import uuid
from datetime import timedelta

import pytest

from crowdraise.audit.models import AuditLog
from crowdraise.events.models import OutboxEvent
from crowdraise.milestones.models import Milestone
from crowdraise.milestones.tests.support import (
    REASON,
    active_contract,
    admin,
    api,
    approve,
    milestone,
    notifications_for,
    post,
    reject,
    run_sweeps,
    submit,
    submitted,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


def _code(response):
    return response.status_code, response.json()["error"]["code"]


def _decide_as_admin(dcc, user, m, body, **kw):
    return post(dcc, user, f"/admin/milestones/{m.pk}/decision", body, admin=True, **kw)


def test_mile_t12_reject_then_resubmit(dcc):
    contract = active_contract(dcc, onboard=False)
    m = submitted(dcc, contract)
    first_deadline = m.review_deadline_at
    response = reject(dcc, m)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "rejected" and response.json()["decision_reason"] == REASON
    [note] = notifications_for(contract.founder, "milestone.rejected")
    assert REASON in note.body
    row = api(contract.founder).get(f"/api/v1/contracts/{contract.pk}/milestones").json()["results"][0]
    assert row["status"] == "rejected" and row["decision_reason"] == REASON
    again = submit(dcc, milestone(contract))
    assert again.status_code == 200 and again.json()["status"] == "submitted"
    m.refresh_from_db()
    assert m.review_deadline_at >= first_deadline and m.decision_reason == "" and m.decided_at is None


@pytest.mark.parametrize("reason", [None, "x" * 9, "x" * 1001])
def test_mile_t13_reject_needs_a_reason(dcc, reason):
    contract = active_contract(dcc, onboard=False)
    m = submitted(dcc, contract)
    response = reject(dcc, m, reason)
    assert _code(response) == (400, "validation_error")
    assert "reason" in response.json()["error"]["details"]["fields"]
    assert milestone(contract).status == "submitted"


def test_mile_t14_approve(dcc):
    contract = active_contract(dcc, onboard=False)
    m = submitted(dcc, contract)
    response = approve(dcc, m)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "approved"
    assert notifications_for(contract.founder, "milestone.approved").count() == 1
    assert notifications_for(contract.investor, "milestone.approved").count() == 1
    assert OutboxEvent.objects.filter(type="milestone.approved", payload__milestone_id=str(m.pk)).count() == 1


def test_mile_t15_approve_twice(dcc):
    contract = active_contract(dcc, onboard=False)
    m = submitted(dcc, contract)
    key = str(uuid.uuid4())
    first = approve(dcc, m, key=key)
    replay = approve(dcc, m, key=key)
    assert first.status_code == replay.status_code == 200 and first.json() == replay.json()
    other = approve(dcc, m)
    assert _code(other) == (409, "invalid_status_transition")
    assert OutboxEvent.objects.filter(type="milestone.approved", payload__milestone_id=str(m.pk)).count() == 1
    assert notifications_for(contract.investor, "milestone.approved").count() == 1


def test_mile_t16_only_the_investor_decides(dcc, stranger):
    contract = active_contract(dcc, onboard=False)
    m = submitted(dcc, contract)
    assert _code(approve(dcc, m, user=contract.founder)) == (403, "forbidden_role")
    assert _code(approve(dcc, m, user=stranger)) == (404, "not_found")
    assert milestone(contract).status == "submitted"


def test_mile_t17_escalation_after_the_review_window(dcc, time_machine):
    watcher = admin(["contracts"])
    bystander = admin(["payouts"])
    contract = active_contract(dcc, onboard=False)
    m = submitted(dcc, contract)
    time_machine.move_to(m.review_deadline_at - timedelta(minutes=1))
    run_sweeps(dcc)
    assert milestone(contract).status == "submitted"
    time_machine.move_to(m.submitted_at + timedelta(days=7, minutes=1))
    run_sweeps(dcc)
    run_sweeps(dcc)
    m.refresh_from_db()
    assert m.status == "escalated" and m.escalated_at is not None
    assert AuditLog.objects.filter(action="milestone.escalated", target_id=str(m.pk)).count() == 1
    assert notifications_for(watcher, "milestone.escalated").count() == 1
    assert notifications_for(bystander, "milestone.escalated").count() == 0
    assert notifications_for(contract.founder, "milestone.escalated").count() == 1
    assert notifications_for(contract.investor, "milestone.escalated").count() == 1


def _escalated(dcc, time_machine, contract):
    m = submitted(dcc, contract)
    time_machine.move_to(m.submitted_at + timedelta(days=7, minutes=1))
    run_sweeps(dcc)
    m.refresh_from_db()
    assert m.status == "escalated"
    return m


def test_mile_t18_investor_cannot_decide_an_escalated_milestone(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = _escalated(dcc, time_machine, contract)
    assert _code(approve(dcc, m)) == (409, "milestone_escalated")
    assert _code(reject(dcc, m)) == (409, "milestone_escalated")


def test_mile_t19_admin_decision(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    m = _escalated(dcc, time_machine, contract)
    decider = admin(["contracts"])
    outsider = admin(["payouts"])
    denied = _decide_as_admin(dcc, outsider, m, {"decision": "approve", "reason": "The launch report is fine."})
    assert _code(denied) == (403, "forbidden_role")
    missing = _decide_as_admin(dcc, decider, m, {"decision": "reject"})
    assert _code(missing) == (400, "validation_error")
    assert "reason" in missing.json()["error"]["details"]["fields"]
    reason = "The launch report shows the agreed users."
    ok = _decide_as_admin(dcc, decider, m, {"decision": "approve", "reason": reason})
    assert ok.status_code == 200, ok.content
    assert ok.json()["status"] == "approved"
    row = AuditLog.objects.get(action="milestone.approved", target_id=str(m.pk))
    assert row.data["reason"] == reason and row.data["as_admin"] is True
    assert str(row.actor_id) == str(decider.pk)
    assert "An Admin approved" in notifications_for(contract.founder, "milestone.approved").get().body


def test_mile_t20_admin_escalated_list(dcc, time_machine):
    reader = admin(["contracts"])
    a = active_contract(dcc, onboard=False)
    b = active_contract(dcc, onboard=False)
    first = submitted(dcc, a)
    time_machine.move_to(first.submitted_at + timedelta(hours=1))
    second = submitted(dcc, b)
    time_machine.move_to(second.submitted_at + timedelta(days=7, minutes=1))
    run_sweeps(dcc)
    assert set(Milestone.objects.filter(status="escalated").values_list("pk", flat=True)) == {first.pk, second.pk}
    response = api(reader, admin=True).get("/api/v1/admin/milestones/escalated")
    assert response.status_code == 200, response.content
    body = response.json()
    assert set(body) == {"results", "next_cursor"} and body["next_cursor"] is None
    ids = [row["id"] for row in body["results"]]
    assert ids == [str(first.pk), str(second.pk)]
    row = body["results"][0]
    assert row["contract_id"] == str(a.pk) and row["review_deadline_at"] and row["status"] == "escalated"
    assert api(admin(["payouts"]), admin=True).get("/api/v1/admin/milestones/escalated").status_code == 403
