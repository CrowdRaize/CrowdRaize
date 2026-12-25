"""Human-only command to accept a new PoC QA fit-score baseline (refuses in CI, POC-F15)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from crowdraise.startups import qa as startups_qa


class Command(BaseCommand):
    help = "Accept a new PoC QA baseline in apps/ai/evals/baseline/poc_spec.json (refuses when CI is set)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--reviewer", type=str, required=True, help="Reviewer name accepting the baseline.")

    def handle(self, *args: Any, **options: Any) -> None:
        if os.environ.get("CI"):
            raise CommandError("Refusing to accept QA baseline when CI environment variable is set.")
        reviewer = (options.get("reviewer") or "").strip()
        if not reviewer:
            raise CommandError("--reviewer '<name>' is required.")

        result = startups_qa.run("live", stage="poc_spec")
        if not result.get("passed"):
            raise CommandError("Refusing to accept baseline: live poc_spec QA run did not pass.")

        per_fixture: dict[str, float] = {}
        for row in result.get("startups") or []:
            slug = str(row.get("slug") or "")
            if not slug:
                continue
            # Extract fit score from notes like "fit=4"
            score_val: float | None = None
            for note in row.get("notes") or []:
                if isinstance(note, str) and note.startswith("fit="):
                    try:
                        score_val = float(note.split("=", 1)[1])
                    except ValueError:
                        pass
            if score_val is not None:
                per_fixture[slug] = score_val

        if not per_fixture:
            raise CommandError("No fit scores were recorded in the live QA run (fit check may have been skipped).")

        mean_fit = round(sum(per_fixture.values()) / len(per_fixture), 2)
        baseline_path = Path(startups_qa.evals_dir()) / "baseline" / "poc_spec.json"
        baseline_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mean_fit": mean_fit,
            "per_fixture": per_fixture,
            "reviewed_by": reviewer,
            "reviewed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        baseline_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        self.stdout.write(
            f"Accepted poc_spec QA baseline (mean_fit={mean_fit}, reviewer={reviewer}) -> {baseline_path}"
        )
