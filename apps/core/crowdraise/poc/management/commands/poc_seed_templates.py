"""Seed PoC product-type templates from crowdraise/poc/templates/*.json (POC-F02)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from crowdraise.poc import templates


class Command(BaseCommand):
    help = "Validate and idempotently seed PoC product-type templates."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--dir",
            type=str,
            default=None,
            help="Optional directory of template JSON files (defaults to crowdraise/poc/templates).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        directory = Path(options["dir"]) if options.get("dir") else None
        try:
            created, changed = templates.seed_templates(directory)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Seeded PoC templates: {created} created, {changed} changed.")
