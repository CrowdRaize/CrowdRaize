"""Run the registered seeders in dependency order (PLAT-F19)."""

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction

from crowdraise.platform import seed


class Command(BaseCommand):
    help = "Create demo or test data. Idempotent: running it twice creates nothing new."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--profile", choices=seed.PROFILES, required=True)
        parser.add_argument("--only", default="", help="Comma-separated seeder names; only these run.")

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG and not settings.ALLOW_SEED:
            raise CommandError("Seeding is disabled in this environment.")
        profile: str = options["profile"]
        seed.discover()
        plan = seed.ordered()
        only = [name.strip() for name in options["only"].split(",") if name.strip()]
        unknown = [name for name in only if name not in seed.registered()]
        if unknown:
            raise CommandError(f"Unknown seeder(s): {', '.join(unknown)}")
        refs: dict[str, Any] = {}
        for seeder in plan:
            if profile not in seeder.profiles or (only and seeder.name not in only):
                continue
            ctx = seed.SeedContext(profile, refs)
            with transaction.atomic():
                seeder.fn(ctx)
            self.stdout.write(f"seeded {seeder.name} (created {ctx.created}, existing {ctx.existing})")
