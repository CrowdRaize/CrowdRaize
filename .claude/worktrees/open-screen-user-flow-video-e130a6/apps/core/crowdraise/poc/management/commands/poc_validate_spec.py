"""Validate a PoC spec JSON file and print any errors."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from crowdraise.poc.spec import validate


class Command(BaseCommand):
    help = "Validate a poc_spec.v1 JSON file and print any schema, structural, or safety errors."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("file", type=str, help="Path to a PoC spec JSON file.")

    def handle(self, *args: Any, **options: Any) -> None:
        file_path = Path(options["file"])
        if not file_path.exists():
            self.stderr.write(f"File not found: {file_path}")
            sys.exit(1)

        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            self.stdout.write(f"schema\t\tInvalid JSON: {exc}")
            sys.exit(1)

        errors = validate(data)
        if errors:
            for err in errors:
                self.stdout.write(f"{err.code}\t{err.path}\t{err.message}")
            sys.exit(1)

        self.stdout.write("OK")
