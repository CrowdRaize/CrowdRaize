"""Load the curated knowledge base (MENT-F01). Needs the AI service and a Celery worker."""

from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from crowdraise.mentor import kb


class Command(BaseCommand):
    help = "Create or refresh the curated knowledge documents. Idempotent."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--dir", default="", help="folder with the *.md files (default: KB_SEED_DIR)")
        parser.add_argument("--force", action="store_true", help="index every document again")
        parser.add_argument("--restore", action="store_true", help="bring back documents an admin removed")

    def handle(self, *args: Any, **options: Any) -> None:
        directory = Path(options["dir"] or settings.KB_SEED_DIR)
        counts: dict[str, int] = {}
        for result in kb.seed_directory(directory, force=options["force"], restore=options["restore"]):
            self.stdout.write(f"{result.key}: {result.outcome}")
            label = "failed" if result.failed else result.outcome
            counts[label] = counts.get(label, 0) + 1
        self.stdout.write(", ".join(f"{count} {label}" for label, count in counts.items()))
        if counts.get("failed"):
            raise CommandError(f"{counts['failed']} documents could not be indexed.")
