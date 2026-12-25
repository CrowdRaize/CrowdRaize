from typing import Any

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Re-enqueue treasury moves stuck pending, or failed without an Admin retry request (FUND-F07)."

    def handle(self, *args: Any, **options: Any) -> None:
        from crowdraise.funding import treasury

        self.stdout.write(f"enqueued={treasury.retry_stuck()}")
