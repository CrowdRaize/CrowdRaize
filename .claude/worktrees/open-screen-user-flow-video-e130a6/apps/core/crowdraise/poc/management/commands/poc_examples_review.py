"""Review, promote, or demote PoC gold example specs (POC-F15)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from crowdraise.poc import checks, examples, templates
from crowdraise.poc import spec as poc_spec

EXAMPLES_DIR = Path(__file__).resolve().parents[2] / "examples"
INDEX_PATH = EXAMPLES_DIR / "index.json"


class Command(BaseCommand):
    help = (
        "Run checks 1–8 on all 25 PoC example specs, or promote/demote a single example in examples/index.json. "
        "Passing --clicked-through confirms a human opened the demo and clicked through every page."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--promote", type=str, default=None, help="Example id to promote from candidate to gold.")
        parser.add_argument("--demote", type=str, default=None, help="Example id to demote back to candidate.")
        parser.add_argument("--reviewer", type=str, default=None, help="Reviewer name (required with --promote).")
        parser.add_argument(
            "--clicked-through",
            action="store_true",
            default=False,
            help="Confirm you opened this demo in a browser and clicked through every page (required with --promote).",
        )

    def _evaluate_entry(self, entry: dict[str, Any]) -> tuple[int, int]:
        spec_path = EXAMPLES_DIR / str(entry["file"])
        spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
        schema_errs = poc_spec.validate_spec(spec_data)
        if schema_errs:
            return len(schema_errs), 0
        tmpl = templates.get(str(entry["template"]))
        report = checks.run(spec_data, template=tmpl, today=date(2026, 12, 9))
        hard = sum(len(c["findings"]) for c in report["checks"] if not c["passed"] and c["severity"] == "hard")
        soft = sum(len(c["findings"]) for c in report["checks"] if not c["passed"] and c["severity"] == "soft")
        return hard, soft

    def handle(self, *args: Any, **options: Any) -> None:
        templates.seed_templates()
        index_data = examples.load_index()
        entries: list[dict[str, Any]] = index_data

        promote_id: str | None = options.get("promote")
        demote_id: str | None = options.get("demote")

        if promote_id:
            if not options.get("clicked_through"):
                raise CommandError("Refusing to promote: pass --clicked-through after reviewing every page.")
            reviewer = (options.get("reviewer") or "").strip()
            if not reviewer:
                raise CommandError("Refusing to promote: --reviewer '<name>' is required.")
            target = next((e for e in entries if e.get("id") == promote_id), None)
            if target is None:
                raise CommandError(f"Unknown example id: {promote_id!r}")
            hard, soft = self._evaluate_entry(target)
            if hard > 0 or soft > 0:
                raise CommandError(f"Refusing to promote {promote_id!r}: {hard} hard and {soft} soft findings.")
            target["status"] = "gold"
            target["reviewed_by"] = reviewer
            target["reviewed_at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            INDEX_PATH.write_text(json.dumps(index_data, indent=2) + "\n", encoding="utf-8")
            self.stdout.write(f"Promoted {promote_id} to gold (reviewer={reviewer}).")
            return

        if demote_id:
            target = next((e for e in entries if e.get("id") == demote_id), None)
            if target is None:
                raise CommandError(f"Unknown example id: {demote_id!r}")
            target["status"] = "candidate"
            target["reviewed_by"] = None
            target["reviewed_at"] = None
            INDEX_PATH.write_text(json.dumps(index_data, indent=2) + "\n", encoding="utf-8")
            self.stdout.write(f"Demoted {demote_id} to candidate.")
            return

        # Default: review all 25 examples
        self.stdout.write(f"{'id':<36} {'template':<24} {'status':<10} {'hard':>4} {'soft':>4}")
        any_findings = False
        for entry in entries:
            hard, soft = self._evaluate_entry(entry)
            if hard > 0 or soft > 0:
                any_findings = True
            self.stdout.write(
                f"{entry['id']!s:<36} {entry['template']!s:<24} {entry.get('status')!s:<10} {hard:>4} {soft:>4}"
            )
        if any_findings:
            sys.exit(1)
