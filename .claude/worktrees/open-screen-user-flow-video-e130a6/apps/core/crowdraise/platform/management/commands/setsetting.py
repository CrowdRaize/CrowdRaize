"""Development helper: change one platform setting from the command line (PLAT-F20). The Super Admin API is ADMN-F02."""

import json
from typing import Any

import structlog
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from crowdraise.platform import settings as platform_settings
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)


class Command(BaseCommand):
    help = "Set a platform setting. Usage: setsetting KEY JSON_VALUE --reason TEXT"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("key")
        parser.add_argument(
            "value", help='JSON, for example true, 90, "1.50" or {"amount_minor": 50000, "currency": "USD"}'
        )
        parser.add_argument("--reason", required=True)
        parser.add_argument("--force-production", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            if not options["force_production"]:
                raise CommandError("setsetting is a development command; pass --force-production to use it here.")
            logger.warning("setsetting.production", key=options["key"])
        try:
            value = json.loads(options["value"])
        except json.JSONDecodeError as exc:
            raise CommandError(f"The value is not valid JSON: {exc}") from None
        try:
            platform_settings.set(options["key"], value, actor=None, reason=options["reason"])
        except KeyError as exc:
            raise CommandError(str(exc.args[0])) from None
        except DomainError as exc:
            raise CommandError(f"{exc.code}: {exc.message} {exc.details}") from None
        self.stdout.write(f"{options['key']} = {json.dumps(platform_settings.get(options['key']), default=str)}")
