"""Delete expired idempotency records. PLAT-F07 schedules this daily through Celery beat."""

from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from crowdraise.platform.models import IdempotencyRecord


class Command(BaseCommand):
    help = "Delete idempotency records whose 24 h window has passed."

    def handle(self, *args: Any, **options: Any) -> None:
        deleted, _ = IdempotencyRecord.objects.filter(expires_at__lte=timezone.now()).delete()
        self.stdout.write(f"Deleted {deleted} expired idempotency record(s).")
