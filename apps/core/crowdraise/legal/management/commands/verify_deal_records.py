"""Check that every signed PDF still matches its deal record: `manage.py verify_deal_records [--contract <uuid>]`."""

from argparse import ArgumentParser
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from crowdraise.legal import records
from crowdraise.legal.models import DealRecord


class Command(BaseCommand):
    help = "Compare the stored signed PDFs with the hashes in their deal records."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--contract", type=UUID)

    def handle(self, *args: Any, **options: Any) -> None:
        rows = DealRecord.objects.select_related("signed_pdf")
        if options["contract"]:
            rows = rows.filter(contract_id=options["contract"])
        ok = 0
        wrong = []
        for record in rows.iterator():
            if records.verify(record):
                ok += 1
            else:
                wrong.append(str(record.contract_id))
        self.stdout.write(f"ok: {ok}")
        for contract_id in wrong:
            self.stdout.write(f"MISMATCH: {contract_id}")
        if wrong:
            raise CommandError(f"{len(wrong)} signed contract(s) do not match their record.")
