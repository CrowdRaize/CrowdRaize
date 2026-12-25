from datetime import datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone


class Command(BaseCommand):
    help = "Send phase reminders, mark overdue phases and default unfunded contracts (FUND-F08)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--now", help="Run as if it were this ISO 8601 time (checks only), e.g. 2027-01-15T12:00Z.")

    def handle(self, *args: Any, **options: Any) -> None:
        from crowdraise.funding import deadlines

        now = None
        if options.get("now"):
            try:
                now = datetime.fromisoformat(options["now"].replace("Z", "+00:00"))
            except ValueError as exc:
                raise CommandError(f"--now is not an ISO 8601 time: {options['now']}") from exc
            if timezone.is_naive(now):
                now = timezone.make_aware(now, timezone.get_fixed_timezone(0))
        stats = deadlines.process(now)
        self.stdout.write(" ".join(f"{k}={v}" for k, v in stats.as_log().items()))
