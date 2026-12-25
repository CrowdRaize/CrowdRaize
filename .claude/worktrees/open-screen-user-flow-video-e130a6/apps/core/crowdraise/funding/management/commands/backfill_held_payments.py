"""`manage.py backfill_held_payments`: open missing held payments for funded-stage contracts (worker was down)."""

from typing import Any

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create missing held payments for contracts in AWAITING_FUNDING or later (idempotent)."

    def handle(self, *args: Any, **options: Any) -> None:
        from crowdraise.funding import services

        self.stdout.write(f"created={services.backfill()}")
