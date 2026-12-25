"""Rebuild StartupSearchDoc rows for all published visible startups."""

import time
from typing import Any

from django.core.management.base import BaseCommand

from crowdraise.matching import search_docs


class Command(BaseCommand):
    help = "Rebuild StartupSearchDoc full-text search documents for published startups."

    def handle(self, *args: Any, **options: Any) -> None:
        t0 = time.monotonic()
        synced, total = search_docs.rebuild_all()
        elapsed = time.monotonic() - t0
        self.stdout.write(f"synced={synced} total={total} in {elapsed:.2f}s")
