# mypy: ignore-errors
"""MILE-T51 … MILE-T55: the contract statement (F08)."""

from datetime import UTC, datetime, time, timedelta

import pytest
from django.db import connection

from crowdraise import ledger
from crowdraise.contracts.models import Contract
from crowdraise.funding.tests.support import terminate
from crowdraise.ledger.models import JournalEntry, LedgerAccount, Posting
from crowdraise.milestones import completion, statements
from crowdraise.milestones.models import Payout
from crowdraise.milestones.tests.support import (
    active_contract,
    admin,
    api,
    drain,
    make_contract,
    pay,
    phase,
    released,
    terms,
)
from crowdraise.payments.testing import fake_payments

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]


def _statement(user, contract, admin_user=False, query=""):
    response = api(user, admin=admin_user).get(f"/api/v1/contracts/{contract.pk}/statement{query}")
    assert response.status_code == 200, response.content
    return response.json()


def _raw_sum(contract, account_kind, entry_kind):
    """Σ postings on `account_kind` for entries of `entry_kind` (and its reversals) of the contract, in plain SQL."""
    sql = f"""
        SELECT COALESCE(SUM(p.amount_minor), 0)
        FROM {Posting._meta.db_table} p
        JOIN {JournalEntry._meta.db_table} e ON e.id = p.entry_id
        JOIN {LedgerAccount._meta.db_table} a ON a.id = p.account_id
        WHERE e.contract_id = %s AND a.kind = %s AND e.kind = %s
    """  # noqa: S608 - table names from model metadata; every value is a bound parameter
    with connection.cursor() as cursor:
        cursor.execute(sql, [contract.pk, account_kind, entry_kind])
        return int(cursor.fetchone()[0])


def _invariant(body):
    assert body["held_balance_minor"] == (
        body["funded_minor"] - body["released_gross_minor"] - body["refunded_minor"]
    ), body


def test_mile_t51_numbers_are_ledger_sums(dcc):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    with dcc(execute=True):
        fake_payments.simulate_payout_paid(Payout.objects.get().provider_ref)
    drain(dcc)
    body = _statement(contract.investor, contract)
    assert body["funded_minor"] == _raw_sum(contract, "held_payments", "payment_in") == 10_000_000
    assert body["released_gross_minor"] == -_raw_sum(contract, "held_payments", "release") == 5_000_000
    assert body["paid_out_minor"] == -_raw_sum(contract, "founder_payable", "payout") == 4_950_000
    assert body["fees"]["founder_minor"] == _raw_sum(contract, "platform_fees", "release") == 50_000
    assert body["held_balance_minor"] == ledger.balance(ledger.account("held_payments", ("contract", contract.pk)))
    assert body["refunded_minor"] == 0 and body["distributions_minor"] == 0 and body["final"] is False
    _invariant(body)


def test_mile_t52_ach_return_and_refund(dcc):
    returned = make_contract(dcc, terms())
    pay(dcc, returned)
    with dcc(execute=True):
        fake_payments.simulate_ach_return(phase(returned, 1).payment_request_ref, "R01")
    drain(dcc)
    body = _statement(returned.investor, returned)
    assert body["funded_minor"] == 0 and body["held_balance_minor"] == 0
    _invariant(body)

    refunded = active_contract(dcc)
    released(dcc, refunded, 1)
    terminate(dcc, refunded, admin(["contracts"]), refund="remaining")
    body = _statement(refunded.investor, refunded)
    assert body["funded_minor"] == 10_000_000
    assert body["refunded_minor"] == -_raw_sum(refunded, "held_payments", "refund") == 5_000_000
    assert body["held_balance_minor"] == 0
    _invariant(body)


def test_mile_t53_statement_access(dcc, stranger):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    investor = _statement(contract.investor, contract)
    assert investor["fees"]["investor_minor"] == 100_000
    founder = _statement(contract.founder, contract)
    assert founder["fees"]["investor_minor"] is None and founder["fees"]["investor_refunded_minor"] is None
    assert founder["fees"]["founder_minor"] == 50_000
    assert _statement(admin(["contracts"]), contract, admin_user=True)["funded_minor"] == 10_000_000
    denied = api(stranger).get(f"/api/v1/contracts/{contract.pk}/statement")
    assert (denied.status_code, denied.json()["error"]["code"]) == (404, "not_found")


def test_mile_t54_entries_pages_and_labels(dcc):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    released(dcc, contract, 2)
    seen, query = [], "?limit=2"
    while True:
        page = _statement(contract.investor, contract, query=query)["entries"]
        assert len(page["results"]) <= 2
        seen += page["results"]
        if not page["next_cursor"]:
            break
        query = f"?limit=2&cursor={page['next_cursor']}"
    assert len(seen) == statements.entries(contract).count() >= 3
    assert len({row["entry_id"] for row in seen}) == len(seen)
    allowed = set(statements.LABELS.values()) | {"Milestone 1 release", "Milestone 2 release"}
    assert {row["label"] for row in seen} <= allowed
    text = str(seen)
    assert "@" not in text
    for user in (contract.founder, contract.investor):
        assert user.email not in text and str(user.pk) not in text


def test_mile_t55_completed_statement_is_frozen(dcc, time_machine):
    contract = active_contract(dcc)
    released(dcc, contract, 1)
    released(dcc, contract, 2)
    contract.refresh_from_db()
    time_machine.move_to(datetime.combine(contract.term_end_date, time(12), tzinfo=UTC) + timedelta(days=1))
    with dcc(execute=True):
        assert completion.evaluate(contract.pk) == "completed"
    drain(dcc)
    before = _statement(contract.investor, contract)
    assert before["final"] is True and before["status"] == "COMPLETED"
    with dcc(execute=True):
        for payout in Payout.objects.filter(release__contract=contract):
            fake_payments.simulate_payout_paid(payout.provider_ref)
    drain(dcc)
    assert JournalEntry.objects.filter(contract_id=contract.pk, kind="payout").count() == 2
    after = _statement(contract.investor, contract)
    assert after["final"] is True and after["paid_out_minor"] == before["paid_out_minor"] == 0
    assert {k: after[k] for k in statements.TOTAL_FIELDS} == {k: before[k] for k in statements.TOTAL_FIELDS}
    assert Contract.objects.get(pk=contract.pk).status == "COMPLETED"
