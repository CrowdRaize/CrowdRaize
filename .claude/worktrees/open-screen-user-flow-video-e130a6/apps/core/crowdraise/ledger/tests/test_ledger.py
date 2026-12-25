# mypy: ignore-errors
"""FUND-T01 … FUND-T09: the double-entry ledger (FUND-F01). docs/12-fund/tests/README.md §2."""

import threading
import uuid
from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, connections, transaction
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from crowdraise import ledger
from crowdraise.audit.models import AuditLog
from crowdraise.ledger.exceptions import LedgerCurrencyMismatch, LedgerImbalance
from crowdraise.ledger.models import JournalEntry, Posting
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db


def accounts(currency: str = "USD"):
    contract_id = uuid.uuid4()
    return (
        ledger.account("provider_clearing", ("platform", None), currency),
        ledger.account("held_payments", ("contract", contract_id), currency),
    )


def test_fund_t01_balanced_entry_moves_balances_and_is_audited():
    clearing, held = accounts()
    before = ledger.balance(clearing)
    entry = ledger.post("payment_in", ("funding_phase", uuid.uuid4()), [(clearing, -5_000), (held, 5_000)], "t01")
    assert ledger.balance(held) == 5_000
    assert ledger.balance(clearing) == before - 5_000
    assert ledger.balances([held, clearing])[held.pk] == 5_000
    audits = AuditLog.objects.filter(action="ledger.posted", target_id=str(entry.pk))
    assert audits.count() == 1


@pytest.mark.parametrize(
    ("lines", "error"),
    [
        ("unbalanced", LedgerImbalance),
        ("one_line", ValueError),
        ("zero", ValueError),
        ("float", TypeError),
        ("decimal", TypeError),
    ],
)
def test_fund_t02_invalid_lines_write_nothing(lines, error):
    clearing, held = accounts()
    cases = {
        "unbalanced": [(clearing, -100), (held, 99)],
        "one_line": [(held, 100)],
        "zero": [(clearing, 0), (held, 0)],
        "float": [(clearing, -1.5), (held, 1.5)],
        "decimal": [(clearing, Decimal("-1")), (held, Decimal("1"))],
    }
    entries, postings = JournalEntry.objects.count(), Posting.objects.count()
    with pytest.raises(error) as exc:
        ledger.post("adjustment", ("test", None), cases[lines], f"t02:{lines}")
    if isinstance(exc.value, DomainError):
        assert exc.value.code == "ledger_imbalance"
    assert (JournalEntry.objects.count(), Posting.objects.count()) == (entries, postings)


def test_fund_t03_mixed_currencies_are_refused():
    usd, _ = accounts("USD")
    _, eur = accounts("EUR")
    with pytest.raises(LedgerCurrencyMismatch) as exc:
        ledger.post("adjustment", ("test", None), [(usd, -100), (eur, 100)], "t03")
    assert exc.value.code == "ledger_currency_mismatch"
    assert not JournalEntry.objects.filter(idempotency_key="t03").exists()


def test_fund_t04_idempotency_key_replays_or_conflicts():
    clearing, held = accounts()
    first = ledger.post("adjustment", ("test", None), [(clearing, -100), (held, 100)], "t04")
    again = ledger.post("adjustment", ("test", None), [(clearing, -100), (held, 100)], "t04")
    assert again.pk == first.pk
    assert AuditLog.objects.filter(action="ledger.posted", target_id=str(first.pk)).count() == 1
    with pytest.raises(DomainError) as exc:
        ledger.post("adjustment", ("test", None), [(clearing, -200), (held, 200)], "t04")
    assert (exc.value.status, exc.value.code) == (409, "ledger_idempotency_conflict")
    assert ledger.balance(held) == 100


@pytest.mark.django_db(transaction=True)
def test_fund_t05_twenty_concurrent_posts_with_one_key_write_one_entry():
    clearing, held = accounts()
    barrier = threading.Barrier(20)
    ids, errors = [], []

    def worker():
        try:
            barrier.wait()
            entry = ledger.post("adjustment", ("test", None), [(clearing, -700), (held, 700)], "t05-concurrent")
            ids.append(entry.pk)
        except Exception as exc:  # noqa: BLE001 - collected and asserted below
            errors.append(exc)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(set(ids)) == 1
    assert JournalEntry.objects.filter(idempotency_key="t05-concurrent").count() == 1
    assert ledger.balance(held) == 700


def _refused(sql: str, params: list) -> None:
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, params)


def test_fund_t06_triggers_refuse_update_delete_and_unbalanced_insert():
    clearing, held = accounts()
    entry = ledger.post("adjustment", ("test", None), [(clearing, -100), (held, 100)], "t06")
    posting = entry.postings.first()
    _refused("UPDATE ledger_journalentry SET memo = 'x' WHERE id = %s", [entry.pk])
    _refused("DELETE FROM ledger_journalentry WHERE id = %s", [entry.pk])
    _refused("UPDATE ledger_posting SET amount_minor = 1 WHERE id = %s", [posting.pk])
    _refused("DELETE FROM ledger_posting WHERE id = %s", [posting.pk])
    _refused("UPDATE ledger_ledgeraccount SET currency = 'EUR' WHERE id = %s", [held.pk])
    # A direct insert that skips `ledger.post`: the deferred balance trigger refuses it at commit.
    with pytest.raises(DatabaseError), transaction.atomic():
        bad = JournalEntry.objects.create(kind="adjustment", ref_type="test", currency="USD", idempotency_key="t06b")
        Posting.objects.create(entry=bad, account=held, amount_minor=5, currency="USD")
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ledger_posting_balanced IMMEDIATE")
    assert not JournalEntry.objects.filter(idempotency_key="t06b").exists()
    assert ledger.balance(held) == 100


def test_fund_t07_reverse_once():
    clearing, held = accounts()
    entry = ledger.post("adjustment", ("test", None), [(clearing, -300), (held, 300)], "t07")
    reversal = ledger.reverse(entry, idempotency_key="t07:rev", reason="Posted by mistake")
    assert reversal.reverses_id == entry.pk and reversal.kind == "reversal"
    assert ledger.balance(held) == 0
    assert ledger.reverse(entry, idempotency_key="t07:rev", reason="Posted by mistake").pk == reversal.pk
    with pytest.raises(DomainError) as exc:
        ledger.reverse(entry, idempotency_key="t07:rev2", reason="Again")
    assert (exc.value.status, exc.value.code) == (409, "already_reversed")
    assert ledger.balance(held) == 0


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.lists(st.tuples(st.integers(0, 4), st.integers(1, 10**9)), min_size=1, max_size=5), max_size=8))
def test_fund_t08_random_entries_always_sum_to_zero(entries):
    pool = [ledger.account("investor_clearing", ("user", uuid.UUID(int=i + 1))) for i in range(5)]
    sink = ledger.account("provider_clearing", ("platform", None))
    expected = {a.pk: ledger.balance(a) for a in [*pool, sink]}
    for lines in entries:
        merged: dict = {}
        for index, amount in lines:
            merged[pool[index].pk] = merged.get(pool[index].pk, 0) + amount
        rows = [(next(a for a in pool if a.pk == pk), amount) for pk, amount in merged.items()]
        rows.append((sink, -sum(amount for _, amount in rows)))
        ledger.post("adjustment", ("test", None), rows, f"t08:{uuid.uuid4()}")
        for acct, amount in rows:
            expected[acct.pk] += amount
    total = sum(Posting.objects.values_list("amount_minor", flat=True))
    assert total == 0
    for acct in [*pool, sink]:
        assert ledger.balance(acct) == expected[acct.pk]
        assert ledger.balance(acct) == sum(acct.postings.values_list("amount_minor", flat=True))


def test_fund_t09_statement_lines_and_sum_postings():
    clearing, held = accounts()
    other = ledger.account("platform_fees", ("platform", None))
    contract_a, contract_b = uuid.uuid4(), uuid.uuid4()
    ledger.post("payment_in", ("t", None), [(clearing, -1_000), (held, 1_000)], "t09a", contract_id=contract_a)
    ledger.post("fee", ("t", None), [(clearing, -50), (held, 50)], "t09b", contract_id=contract_b)
    ledger.post("refund", ("t", None), [(held, -400), (other, 400)], "t09c", contract_id=contract_a)
    lines = ledger.statement_lines(held)
    assert [line.amount_minor for line in lines] == [1_000, 50, -400]
    assert [line.balance_after_minor for line in lines] == [1_000, 1_050, 650]
    assert ledger.sum_postings(held, contract_id=contract_a) == 600
    assert ledger.sum_postings(held, contract_id=contract_b) == 50
    assert ledger.sum_postings(held, kinds=["payment_in", "fee"]) == 1_050
    assert ledger.sum_postings(held, contract_id=contract_a, kinds=["refund"]) == -400
