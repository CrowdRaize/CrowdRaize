"""Accept a live QA run as the new baseline (PITCH-F13). Only a person may run this."""

import json
import sys
from datetime import UTC, datetime
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from crowdraise.audit import services as audit
from crowdraise.startups import qa
from crowdraise.startups.models import QaRun


class Command(BaseCommand):
    help = "Copy a passed live run's scores into each fixture's baseline/scores.json. Never call this from automation."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("run_id")
        parser.add_argument("--accepted-by", required=True)
        parser.add_argument("--i-am-a-person", action="store_true")

    def handle(self, *args: Any, **options: Any) -> None:
        if not sys.stdin.isatty() and not options["i_am_a_person"]:
            raise CommandError("Baseline acceptance needs a person at a terminal (or --i-am-a-person).")
        row = QaRun.objects.filter(run_id=options["run_id"]).first()
        if row is None:
            raise CommandError("Unknown run id.")
        if row.mode != "live":
            raise CommandError("Only a live run can become a baseline.")
        if not row.passed:
            raise CommandError("That run failed the gate.")
        if sys.stdin.isatty() and input(f"Accept run {row.run_id} as the new baseline? Type yes: ").strip() != "yes":
            raise CommandError("Not accepted.")
        stamp = datetime.now(UTC).isoformat()
        for s in row.report["startups"]:
            if s["weighted"] is None:
                continue
            for path in qa.fixture_dirs(s["slug"]):
                target = path / "baseline"
                target.mkdir(exist_ok=True)
                (target / "scores.json").write_text(
                    json.dumps(
                        {
                            "weighted": s["weighted"],
                            "accepted_by": options["accepted_by"],
                            "accepted_at": stamp,
                            "run_id": row.run_id,
                            "meta": {"fictional": True},
                        },
                        indent=1,
                    )
                )
        audit.record(
            actor=None, action="qa.baseline_accepted", target_type="qa_run", target_id=row.pk,
            data={"run_id": row.run_id, "mean_weighted": str(row.mean_weighted)},
        )  # fmt: skip
        self.stdout.write(f"Baseline updated from run {row.run_id}.")
