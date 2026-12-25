from typing import Any

from django.core.management.base import BaseCommand

from crowdraise.onboarding import retention


class Command(BaseCommand):
    help = "Delete KYC images of closed accounts after the retention period (ONBD-F12)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--dry-run", action="store_true", help="Report what would be deleted; change nothing.")

    def handle(self, *args: Any, **options: Any) -> None:
        report = retention.purge_kyc_images(dry_run=options["dry_run"])
        prefix = "DRY RUN: " if options["dry_run"] else ""
        self.stdout.write(
            f"{prefix}users checked {report.users_checked}, purged {report.users_purged}, documents deleted "
            f"{report.documents_deleted}, not closed {report.skipped_not_closed}, errors {report.errors}"
        )
