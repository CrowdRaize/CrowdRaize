from typing import Any

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Complete ACTIVE contracts whose milestones are all done and whose term ended (MILE-F07)."

    def handle(self, *args: Any, **options: Any) -> None:
        from crowdraise.milestones import completion

        counts = completion.evaluate_all()
        self.stdout.write(" ".join(f"{key}={value}" for key, value in sorted(counts.items())) or "candidates=0")
