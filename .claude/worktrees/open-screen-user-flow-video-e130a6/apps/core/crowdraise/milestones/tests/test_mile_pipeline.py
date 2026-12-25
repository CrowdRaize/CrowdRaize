# mypy: ignore-errors
"""MILE module pipeline checks P01 … P09 (docs/13-mile/architecture/mile.module.prompt.md §4): whole journeys across
F01 … F11 on real Postgres and Redis, the fake processor and `drain()`, with the test README fixtures (`support.py`).
P10 (regression) is the whole backend suite run, reported in the module report."""

import json
import re
from collections import Counter
from datetime import UTC, datetime, time, timedelta

import pytest
from django.db import connection, transaction
from drf_spectacular.generators import SchemaGenerator
from openapi_spec_validator import validate

from crowdraise import contracts, events
from crowdraise.audit.models import AuditLog
from crowdraise.contracts.transitions import Actor
from crowdraise.events.models import OutboxEvent
from crowdraise.funding import fees, retries
from crowdraise.funding import held as held_mod
from crowdraise.funding.models import MoneyRetryRequest, Refund
from crowdraise.funding.tests.support import account_balance
from crowdraise.ledger.models import JournalEntry
from crowdraise.milestones import outcomes, releases
from crowdraise.milestones.models import Milestone, Payout, PayoutAccount, PayoutAccountChange, Release
from crowdraise.milestones.tests.support import (
    active_contract,
    admin,
    api,
    approve,
    assert_no_forbidden_words,
    close_dispute,
    drain,
    make_contract,
    milestone,
    notifications_for,
    onboarded,
    pay,
    post,
    raise_dispute,
    reject,
    released,
    run_sweeps,
    set_applying,
    submit,
    submitted,
    terms,
    to_active,
)
from crowdraise.notifications.models import Notification
from crowdraise.payments.testing import _state, fake_payments

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
CONFIRM = "Processor is back, trying the money step again."


def no_duplicate_notifications():
    rows = Notification.objects.values_list("user_id", "type", "body", "payload")
    counts = Counter((u, t, b, json.dumps(p, sort_keys=True)) for u, t, b, p in rows)
    assert [key for key, n in counts.items() if n > 1] == []


def calls(method):
    return [c for c in _state().items("calls") if c["method"] == method]


def pay_out(dcc, contract):
    with dcc(execute=True):
        for payout in Payout.objects.filter(release__contract=contract, status="sent"):
            fake_payments.simulate_payout_paid(payout.provider_ref)
    drain(dcc)


def complete(dcc, time_machine, contract):
    contract.refresh_from_db()
    time_machine.move_to(datetime.combine(contract.term_end_date, time(12), tzinfo=UTC) + timedelta(days=1))
    run_sweeps(dcc)
    contract.refresh_from_db()
    return contract


def held_never_negative(contract):
    assert held_mod.balance(contract) >= 0


def ledger_sum(contract, account_kind, entry_kind):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COALESCE(SUM(p.amount_minor), 0) FROM ledger_posting p "
            "JOIN ledger_journalentry e ON e.id = p.entry_id JOIN ledger_ledgeraccount a ON a.id = p.account_id "
            "WHERE e.contract_id = %s AND a.kind = %s AND e.kind = %s",
            [contract.pk, account_kind, entry_kind],
        )
        return int(cursor.fetchone()[0])


# --- P01 ------------------------------------------------------------------------------------------------------------


def test_p01_hundred_thousand_dollars_two_milestones_to_completion(dcc, time_machine):
    contract = make_contract(dcc, terms((5_000_000, 5_000_000)))
    p = pay(dcc, contract)
    assert (p.total_charged_minor, p.amount_due_minor) == (10_100_000, 10_100_500)  # 101,000.00 + processing cost
    contract = to_active(dcc, contract)
    onboarded(dcc, contract.founder)
    for seq in (1, 2):
        released(dcc, contract, seq)
        pay_out(dcc, contract)
    paid = Payout.objects.filter(release__contract=contract, status="paid")
    assert sum(x.amount_minor for x in paid) == 9_900_000  # 99,000.00 to the founder
    assert fees.collected(contract).founder_minor == 100_000  # 1,000.00
    assert held_mod.balance(contract) == 0 and account_balance(contract) == 0
    contract = complete(dcc, time_machine, contract)
    assert contract.status == "COMPLETED"
    body = api(contract.investor).get(f"/api/v1/contracts/{contract.pk}/statement").json()
    assert body["final"] is True
    assert body["funded_minor"] == ledger_sum(contract, "held_payments", "payment_in") == 10_000_000
    assert body["released_gross_minor"] == -ledger_sum(contract, "held_payments", "release") == 10_000_000
    assert body["paid_out_minor"] == -ledger_sum(contract, "founder_payable", "payout") == 9_900_000
    assert body["fees"]["founder_minor"] == ledger_sum(contract, "platform_fees", "release") == 100_000
    assert body["held_balance_minor"] == 0
    for user, type_, n in (
        (contract.founder, "milestone.approved", 2),
        (contract.investor, "milestone.submitted", 2),
        (contract.founder, "release.completed", 2),
        (contract.founder, "payout.sent", 2),
    ):
        assert notifications_for(user, type_).count() == n, type_
    no_duplicate_notifications()


# --- P02 ------------------------------------------------------------------------------------------------------------


def test_p02_reject_resubmit_escalate_admin_approves(dcc, time_machine):
    decider = admin(["contracts"])
    contract = active_contract(dcc)
    assert reject(dcc, submitted(dcc, contract)).status_code == 200
    m = submitted(dcc, contract)
    time_machine.move_to(m.submitted_at + timedelta(days=7, minutes=1))
    run_sweeps(dcc)
    assert milestone(contract).status == "escalated"
    reason = "The launch report shows the agreed customers."
    response = post(
        dcc, decider, f"/admin/milestones/{m.pk}/decision", {"decision": "approve", "reason": reason}, admin=True
    )
    assert response.status_code == 200, response.content
    assert Release.objects.filter(milestone=m).count() == 1
    assert milestone(contract).status == "released"
    row = AuditLog.objects.get(action="milestone.approved", target_id=str(m.pk))
    assert row.data["reason"] == reason and str(row.actor_id) == str(decider.pk)
    assert notifications_for(contract.investor, "milestone.submitted").count() == 2  # first one was rejected
    assert notifications_for(contract.founder, "milestone.approved").count() == 1


# --- P03 ------------------------------------------------------------------------------------------------------------


def test_p03_release_blocked_three_ways_in_a_row(dcc, time_machine):
    reviewer = admin(["payouts", "monitoring"])
    contract = make_contract(dcc, terms())
    fake_payments.fail_next("move_to_financial_account", times=2)
    pay(dcc, contract)
    contract = to_active(dcc, contract)
    account = onboarded(dcc, contract.founder)
    with dcc(execute=True):  # the account goes restricted: no active payout account
        fake_payments.simulate_account_updated(account.provider_account_id, payouts_enabled=False)
    drain(dcc)
    m = submitted(dcc, contract)
    assert approve(dcc, m).status_code == 200
    rel = Release.objects.get(milestone=m)
    assert (rel.status, rel.waiting_reason) == ("pending", "funds_not_moved")  # block 1

    request = MoneyRetryRequest.objects.get(kind="transfer", contract_id=contract.pk)
    with dcc(execute=True):
        retries.confirm(request, actor=reviewer, reason=CONFIRM)
    drain(dcc)
    run_sweeps(dcc)
    rel.refresh_from_db()
    assert (rel.status, rel.waiting_reason) == ("posted", "no_active_payout_account")  # block 2

    with dcc(execute=True):  # enabled again, with a new bank account: block 3 starts with the change
        fake_payments.simulate_account_updated(
            account.provider_account_id, payouts_enabled=True, external_account_id="ba_new", bank_last4="4321"
        )
    drain(dcc)
    rel.refresh_from_db()
    payout = Payout.objects.get(release=rel)
    assert payout.status == "pending" and payout.waiting_reason == "payout_account_change_hold"
    change = PayoutAccountChange.objects.get(user=contract.founder)
    time_machine.move_to(change.release_hold_until + timedelta(minutes=1))
    run_sweeps(dcc)
    run_sweeps(dcc)
    assert Release.objects.filter(milestone=m).count() == 1
    assert Payout.objects.filter(release__contract=contract).count() == 1
    assert Payout.objects.get(release=rel).status == "sent"
    assert len({c["kwargs"]["idempotency_key"] for c in calls("create_payout")}) == 1


# --- P04 ------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_p04_duplicate_clicks_replays_and_concurrent_sweeps(dcc):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    contract = active_contract(dcc)
    m1 = submitted(dcc, contract, 1)
    key = "p04-same-click"
    first, again = approve(dcc, m1, key=key), approve(dcc, m1, key=key)
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert approve(dcc, m1).status_code == 409
    payload = {"contract_id": str(contract.pk), "milestone_id": str(m1.pk), "seq": 1, "amount_minor": 5_000_000}
    for n in range(3):
        with transaction.atomic():
            events.emit("milestone.approved", payload, dedupe_key=f"p04-replay:{m1.pk}:{n}")
    drain(dcc)

    boss = admin(["contracts"])
    with dcc(execute=True):
        contracts.set_hold(contract, "admin", "Checking a report.", Actor.admin(boss))
    drain(dcc)
    m2 = milestone(contract, 2)
    Milestone.objects.filter(pk=m2.pk).update(status="approved")
    with dcc(execute=True):
        releases.request_release(Milestone.objects.get(pk=m2.pk))
    drain(dcc)
    assert Release.objects.get(milestone=m2).status == "pending"
    with dcc(execute=True):
        contracts.clear_hold(contract, Actor.admin(boss), "The report checked out fine.")
    drain(dcc)
    barrier = Barrier(6)

    def sweep():
        try:
            barrier.wait(timeout=10)
            releases.process_pending()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=6) as pool:
        for f in [pool.submit(sweep) for _ in range(6)]:
            f.result(timeout=120)
    drain(dcc)
    for m in (m1, m2):
        assert Release.objects.filter(milestone=m).count() == 1
        assert JournalEntry.objects.filter(kind="release", ref_id=Release.objects.get(milestone=m).pk).count() <= 1
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="release").count() == 2
    assert Payout.objects.filter(release__contract=contract).count() == 2
    # sweeps racing on the same posted release may each call the provider, always with the release's own key, so
    # the processor moves the money once (the balances below)
    assert len({c["kwargs"]["idempotency_key"] for c in calls("transfer_to_connected_account")}) == 2
    assert held_mod.balance(contract) == 0 and account_balance(contract) == 0


# --- P05 ------------------------------------------------------------------------------------------------------------


def test_p05_milestone_dispute_partial_release_then_completion(dcc, time_machine):
    contract = active_contract(dcc)
    assert reject(dcc, submitted(dcc, contract)).status_code == 200
    dispute = raise_dispute(dcc, "milestone", milestone(contract), contract.founder)
    dispute = set_applying(dispute, "partial_release", {"release_minor": 2_000_000})
    with dcc(execute=True):
        outcomes.apply_outcome(milestone(contract), "partial_release", {"release_minor": 2_000_000}, dispute)
    drain(dcc)
    assert milestone(contract).status == "partially_released"
    close_dispute(dispute)
    assert submit(dcc, milestone(contract)).status_code == 200
    assert approve(dcc, milestone(contract)).status_code == 200
    released(dcc, contract, 2)
    rows = Milestone.objects.filter(contract=contract)
    assert sum(r.released_amount_minor + r.refunded_amount_minor for r in rows) == 10_000_000
    assert held_mod.balance(contract) == 0
    assert complete(dcc, time_machine, contract).status == "COMPLETED"


# --- P06 ------------------------------------------------------------------------------------------------------------


def test_p06_release_dispute_refund_then_contract_continues(dcc, time_machine):
    contract = active_contract(dcc, onboard=False)
    released(dcc, contract, 1)
    rel = Release.objects.get(milestone=milestone(contract))
    dispute = raise_dispute(dcc, "release", rel, contract.investor)
    onboarded(dcc, contract.founder)
    held_never_negative(contract)
    dispute = set_applying(dispute, "refund")
    with dcc(execute=True):
        outcomes.apply_outcome(milestone(contract), "refund", None, dispute)
    drain(dcc)
    held_never_negative(contract)
    rel.refresh_from_db()
    assert rel.status == "reversed"
    assert JournalEntry.objects.filter(reverses=rel.journal_entry).count() == 1
    assert Refund.objects.filter(idempotency_key__startswith=f"dispute:{dispute.pk}:refund").exists()
    close_dispute(dispute)
    released(dcc, contract, 2)
    held_never_negative(contract)
    pay_out(dcc, contract)
    assert held_mod.balance(contract) == 0
    assert complete(dcc, time_machine, contract).status == "COMPLETED"


# --- P07 ------------------------------------------------------------------------------------------------------------


def test_p07_provider_failures_admin_confirms(dcc):
    reviewer = admin(["payouts"])
    contract = active_contract(dcc)
    fake_payments.fail_next("transfer_to_connected_account", times=1)
    fake_payments.fail_next("create_payout", times=2)
    released(dcc, contract, 1)
    rel = Release.objects.get(milestone=milestone(contract))
    payout = Payout.objects.get(release=rel)
    assert rel.status == "transferred" and payout.status == "failed"
    [request] = MoneyRetryRequest.objects.filter(contract_id=contract.pk)
    assert (request.kind, request.ref_id) == ("payout", payout.pk)
    run_sweeps(dcc)
    assert len(calls("create_payout")) == 2  # no third automatic attempt
    with dcc(execute=True):
        retries.confirm(request, actor=reviewer, reason=CONFIRM)
    drain(dcc)
    payout.refresh_from_db()
    assert payout.status == "sent" and len(calls("create_payout")) == 3
    transfers = calls("transfer_to_connected_account")
    assert len({c["kwargs"]["idempotency_key"] for c in transfers}) == 1
    assert account_balance(contract) == 5_000_000  # one net transfer and one fee move left the account


# --- P08 ------------------------------------------------------------------------------------------------------------


def test_p08_wording_and_privacy(dcc, json_logs, time_machine):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    pay_out(dcc, contract)
    account = PayoutAccount.objects.get(user=contract.founder)
    with dcc(execute=True):
        fake_payments.simulate_account_updated(
            account.provider_account_id, external_account_id="ba_9", bank_last4="4321"
        )
    drain(dcc)
    m = submitted(dcc, contract, 2)
    approve(dcc, m)
    for path in (f"contracts/{contract.pk}/milestones", f"contracts/{contract.pk}/statement", "payouts"):
        api(contract.investor).get(f"/api/v1/{path}")  # the wrapper checks each body
        api(contract.founder).get(f"/api/v1/{path}")
    api(contract.founder).get("/api/v1/payouts/account")

    schema = SchemaGenerator().get_schema(request=None, public=True)
    assert_no_forbidden_words(json.dumps(schema))
    for body, payload in Notification.objects.values_list("body", "payload"):
        assert_no_forbidden_words(f"{body} {payload}")
    for body, payload in notifications_for(contract.investor).values_list("body", "payload"):
        assert "4321" not in f"{body} {payload}" and "bank_last4" not in json.dumps(payload)

    people = [contract.investor, contract.founder]
    private = [v for u in people for v in (u.email, u.full_name) if v]
    mile = AuditLog.objects.filter(action__regex=r"^(milestone|milestones|release|payout|payout_account|contract)\.")
    texts = [json.dumps(d) for d in mile.values_list("data", flat=True)]
    texts += [json.dumps(p) for p in OutboxEvent.objects.values_list("payload", flat=True)]
    texts += [json.dumps(line) for line in json_logs]
    joined = "\n".join(texts).lower()
    for value in private:
        assert value.lower() not in joined, f"{value!r} leaked"
    # the digits on their own, not inside a timestamp, duration, uuid or task id
    assert not re.search(r"(?<![0-9a-f.:-])4321(?![0-9a-f:-])", joined), "bank digits leaked"
    for word in ("bank_last4", "routing_number", "account_number", "iban"):
        assert word not in joined, word
    assert_no_forbidden_words(joined)


# --- P09 ------------------------------------------------------------------------------------------------------------

MILE_OPERATIONS = {
    ("/api/v1/contracts/{contract_id}/milestones", "get"),
    ("/api/v1/milestones/{milestone_id}/submit", "post"),
    ("/api/v1/milestones/{milestone_id}/approve", "post"),
    ("/api/v1/milestones/{milestone_id}/reject", "post"),
    ("/api/v1/admin/milestones/escalated", "get"),
    ("/api/v1/admin/milestones/{milestone_id}/decision", "post"),
    ("/api/v1/payouts/onboarding", "post"),
    ("/api/v1/payouts/account", "get"),
    ("/api/v1/payouts", "get"),
    ("/api/v1/admin/payouts", "get"),
    ("/api/v1/contracts/{contract_id}/statement", "get"),
}


def test_p09_openapi_contract():
    schema = SchemaGenerator().get_schema(request=None, public=True)
    validate(schema)
    present = {(path, verb) for path, ops in schema["paths"].items() for verb in ops if verb in ("get", "post")}
    assert MILE_OPERATIONS <= present, MILE_OPERATIONS - present
    for path in (
        "/api/v1/milestones/{milestone_id}/submit",
        "/api/v1/milestones/{milestone_id}/approve",
        "/api/v1/milestones/{milestone_id}/reject",
        "/api/v1/payouts/onboarding",
        "/api/v1/admin/milestones/{milestone_id}/decision",
    ):
        params = schema["paths"][path]["post"].get("parameters", [])
        assert any(p["name"] == "Idempotency-Key" and p.get("required") for p in params), path
    for path in ("/api/v1/contracts/{contract_id}/milestones", "/api/v1/payouts", "/api/v1/admin/payouts"):
        ok = schema["paths"][path]["get"]["responses"]["200"]
        ref = ok["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        assert {"results", "next_cursor"} <= set(schema["components"]["schemas"][ref]["properties"]), path
    documented = json.dumps(schema["paths"]["/api/v1/milestones/{milestone_id}/approve"])
    for code in ("forbidden_role", "not_found", "milestone_escalated", "invalid_status_transition"):
        assert code in documented, code
    detail = json.dumps(schema["components"]["schemas"])
    assert "has_overdue_milestone" in detail and "payout_hold_until" in detail and "hold_until" in detail
