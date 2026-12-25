"""Backfill one owner StartupMember row for every existing Startup (POC-F03)."""

from __future__ import annotations

from typing import Any

from django.db import migrations


def backfill_owners(apps: Any, schema_editor: Any) -> None:
    Startup = apps.get_model("startups", "Startup")
    StartupMember = apps.get_model("poc", "StartupMember")
    for startup in Startup.objects.all().iterator():
        StartupMember.objects.get_or_create(
            startup_id=startup.pk,
            user_id=startup.owner_id,
            defaults={"role": "owner", "invited_by_id": None},
        )


def noop_reverse(apps: Any, schema_editor: Any) -> None:
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("poc", "0002_startupmember"),
        ("startups", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(backfill_owners, noop_reverse),
    ]
