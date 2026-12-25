"""Recompute MatchScore rows without sending notifications."""

import time
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandParser

from crowdraise.matching import services


class Command(BaseCommand):
    help = "Recompute MatchScore rows for all or filtered active investors and scorable startups (no notifications)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--investor", type=UUID, default=None, help="Limit recompute to one investor UUID.")
        parser.add_argument("--startup", type=UUID, default=None, help="Limit recompute to one startup UUID.")

    def handle(self, *args: Any, **options: Any) -> None:
        t0 = time.monotonic()
        scored, investors, startups = services.rebuild_all(
            investor_id=options["investor"],
            startup_id=options["startup"],
        )
        elapsed = time.monotonic() - t0
        self.stdout.write(f"scored={scored} investors={investors} startups={startups} in {elapsed:.2f}s")
