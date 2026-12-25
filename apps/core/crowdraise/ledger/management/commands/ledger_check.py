"""`manage.py ledger_check`: per currency, entry and posting counts and Σ postings (must be 0); exit 1 if any
entry does not balance."""

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Check that every ledger entry balances."

    def handle(self, *args: Any, **options: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT e.currency, COUNT(DISTINCT e.id), COUNT(p.id), COALESCE(SUM(p.amount_minor), 0) "
                "FROM ledger_journalentry e LEFT JOIN ledger_posting p ON p.entry_id = e.id "
                "GROUP BY e.currency ORDER BY e.currency"
            )
            totals = cursor.fetchall()
            cursor.execute(
                "SELECT e.id FROM ledger_journalentry e LEFT JOIN ledger_posting p ON p.entry_id = e.id "
                "GROUP BY e.id HAVING COALESCE(SUM(p.amount_minor), 0) <> 0 OR COUNT(p.id) < 2"
            )
            bad = [str(row[0]) for row in cursor.fetchall()]
        if not totals:
            self.stdout.write("no ledger entries")
        for currency, entries, postings, total in totals:
            self.stdout.write(f"{currency}: entries={entries} postings={postings} sum_minor={total}")
        if bad:
            raise CommandError(f"{len(bad)} ledger entries do not balance: {', '.join(bad[:20])}")
        self.stdout.write("ok: every entry balances")
