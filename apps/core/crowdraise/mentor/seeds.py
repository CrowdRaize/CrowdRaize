"""MENT-F01 seeder: the curated knowledge base. `manage.py seed` runs seeders in a transaction, so indexing is queued
and happens in the worker; `manage.py seed_kb` does the same work and waits for the result."""

from pathlib import Path

from django.conf import settings

from crowdraise.mentor import kb
from crowdraise.platform import seed


def seed_kb(ctx: seed.SeedContext) -> None:
    for result in kb.seed_directory(Path(settings.KB_SEED_DIR), wait=False):
        ctx.counted(result.outcome == "created")


seed.register("mentor.kb", seed_kb, profiles={"demo", "test"})
