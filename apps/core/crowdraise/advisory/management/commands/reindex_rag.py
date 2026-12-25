"""Rebuild the knowledge index (needed after the embedding provider or dimension changes: use --reset)."""

from typing import Any

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser

from crowdraise.advisory import events, rag
from crowdraise.startups import artifacts
from crowdraise.startups.models import ProjectContext, Startup


class Command(BaseCommand):
    help = "Queue indexing of every startup's context and latest ready documents."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--startup", help="only this startup id")
        parser.add_argument("--kb", action="store_true", help="also re-send the global knowledge base")
        parser.add_argument("--reset", action="store_true", help="drop the startup collections first")
        parser.add_argument("--dry-run", action="store_true", help="only print the counts")

    def handle(self, *args: Any, **options: Any) -> None:
        ids = ProjectContext.objects.values_list("startup_id", flat=True).distinct()
        if options["startup"]:
            try:
                ids = ids.filter(startup_id=options["startup"])
                if not ids.exists():
                    raise CommandError("That startup has no project context.")
            except ValidationError as exc:
                raise CommandError("--startup must be a startup id.") from exc
        startups = list(Startup.objects.filter(pk__in=ids))
        kb = rag.kb_sources() if options["kb"] else []
        queued = len(kb)
        for startup in startups:
            ready = [a for kind in artifacts.KIND_ORDER if (a := artifacts.latest_ready(startup.pk, kind)) is not None]
            queued += 1 + len(ready)
            if options["dry_run"]:
                continue
            if options["reset"]:
                rag.delete_startup(startup)
            events.index_context(str(startup.pk), force=True)
            for artifact in ready:
                events.index_artifact(artifact, force=True)
        if not options["dry_run"]:
            for source in kb:
                rag.index_source(**source, force=True)
        verb = "would queue" if options["dry_run"] else "queued"
        self.stdout.write(f"{verb} {queued} sources ({len(startups)} startups)")
