"""Seeder registration for crowdraise.poc (POC-F02)."""

from __future__ import annotations

from crowdraise.platform import seed
from crowdraise.poc import members, templates
from crowdraise.poc.models import StartupMember
from crowdraise.startups.models import Startup


def seed_poc_templates(ctx: seed.SeedContext) -> None:
    created, _ = templates.seed_templates()
    for _ in range(created):
        ctx.counted(True)
    for _ in range(max(0, 10 - created)):
        ctx.counted(False)


def seed_poc_startup_owners(ctx: seed.SeedContext) -> None:
    for startup in Startup.objects.all():
        existed = StartupMember.objects.filter(startup=startup, user_id=startup.owner_id).exists()
        members.ensure_owner(startup)
        ctx.counted(not existed)


seed.register("poc_templates", seed_poc_templates, profiles={"demo", "test"})
seed.register("poc_startup_owners", seed_poc_startup_owners, depends=["startups"], profiles={"demo"})
