"""Run the QA gate (PITCH-F13): `qa_run --mode offline|live [--stage name] [--only slug]`."""

import os
import sys
import uuid
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from crowdraise.startups import qa

PROVIDER_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
}


class Command(BaseCommand):
    help = "Run the QA gate over the regression startups."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--mode", choices=["offline", "live"], required=True)
        parser.add_argument("--stage")
        parser.add_argument("--only")

    def handle(self, *args: Any, **options: Any) -> None:
        mode = options["mode"]
        ctx: dict[str, Any] | None = None
        if mode == "live":
            provider = os.environ.get("AI_LLM_PROVIDER", "anthropic")
            key_name = PROVIDER_KEYS.get(provider)
            if key_name is None:
                raise CommandError(f"Unsupported AI_LLM_PROVIDER for live QA: {provider!r}.")
            if not os.environ.get(key_name, "").strip():
                self.stderr.write(f"qa_run --mode live needs {key_name}. No model call was made.")
                sys.exit(2)
            ctx = {"run_id": uuid.uuid4().hex[:12]}
        try:
            report = qa.run(mode, stage=options["stage"], only=options["only"], ctx=ctx)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        for s in report["startups"]:
            self.stdout.write(f"{'PASS' if s['passed'] else 'FAIL'}  {s['slug']:<10} weighted={s['weighted']}")
            for f in s["failures"]:
                self.stdout.write(f"      - {f}")
        calls = f"  model_calls={ctx.get('calls', 0)}" if ctx else ""
        self.stdout.write(
            f"run {report['run_id']} mode={mode} mean={report['mean_weighted']} baseline={report['baseline_mean']} "
            f"delta={report['delta']} gate_passed={report['gate_passed']}{calls}"
        )
        if not report["gate_passed"]:
            sys.exit(1)
