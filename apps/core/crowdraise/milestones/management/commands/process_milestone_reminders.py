from datetime import datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone


class Command(BaseCommand):
    help = "Send milestone due reminders and overdue notices (MILE-F06)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--now", help="Run as if it were this ISO 8601 time, e.g. 2027-01-15T12:00Z.")

    def handle(self, *args: Any, **options: Any) -> None:
        from crowdraise.milestones import reminders

        now = None
        if options.get("now"):
            try:
                now = datetime.fromisoformat(options["now"].replace("Z", "+00:00"))
            except ValueError as exc:
                raise CommandError(f"--now is not an ISO 8601 time: {options['now']}") from exc
            if timezone.is_naive(now):
                now = timezone.make_aware(now, timezone.get_fixed_timezone(0))
        counts = reminders.process(now)
        self.stdout.write(" ".join(f"{key}={value}" for key, value in counts.items()))
