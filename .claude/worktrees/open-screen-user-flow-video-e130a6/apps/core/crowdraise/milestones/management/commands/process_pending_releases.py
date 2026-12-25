from typing import Any

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Post waiting milestone releases, run posted ones and send waiting payouts (MILE-F05)."

    def handle(self, *args: Any, **options: Any) -> None:
        from crowdraise.milestones import releases

        counts = releases.process_pending()
        self.stdout.write(f"posted={counts['posted']} executed={counts['executed']} sent={counts['sent']}")
