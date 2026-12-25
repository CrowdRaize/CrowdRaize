"""Seed-data registry (PLAT-F19). Apps register seeders in their own `seeds.py`; `manage.py seed` runs them in order.

    from crowdraise.platform import seed

    def seed_things(ctx: seed.SeedContext) -> None:
        user = ctx.ref("platform.users.founder1")
        ...

    seed.register("things.demo", seed_things, depends=["platform.users"])

Seeders must be idempotent: use get-or-create on natural keys (the context helpers do) and report through `ctx`.
"""

import os
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from django.core.management.base import CommandError
from django.utils import timezone
from django.utils.module_loading import autodiscover_modules

from crowdraise.accounts.models import Role, User, UserStatus

RANDOM_SEED = 20261202
TEST_PASSWORD = "Test-Password-123!"  # noqa: S105 - fixed, publicly documented value for the test profile only
PROFILES = ("demo", "test")
DEFAULT_PROFILES = frozenset(PROFILES)

# Called as `fn(user, super)` after `createadmin` creates an admin. AUTH-F10 registers the hook that sets the flag.
admin_created_hooks: list[Callable[[User, bool], None]] = []


class SeedContext:
    """What a seeder receives: the profile, deterministic randomness, user helper and shared references."""

    def __init__(self, profile: str, refs: dict[str, Any] | None = None) -> None:
        self.profile = profile
        self.random = random.Random(RANDOM_SEED)  # noqa: S311 - demo data, not security
        self.created = 0
        self.existing = 0
        self._refs: dict[str, Any] = refs if refs is not None else {}

    @property
    def password(self) -> str:
        if self.profile == "test":
            return TEST_PASSWORD
        value = os.environ.get("SEED_PASSWORD", "")
        if not value:
            raise CommandError("SEED_PASSWORD must be set to seed the demo profile.")
        return value

    def counted(self, created: bool) -> None:
        if created:
            self.created += 1
        else:
            self.existing += 1

    def get_or_create_user(self, email: str, role: str, status: str = UserStatus.ACTIVE, full_name: str = "") -> User:
        """The user with this email, created with the profile password when absent (existing users are not changed)."""
        existing = User.objects.filter(email=email.strip().lower()).first()
        if existing is not None:
            self.counted(False)
            return existing
        verified = None if status == UserStatus.PENDING_EMAIL else timezone.now()
        user = User.objects.create_user(
            email, self.password, role=role, status=status, full_name=full_name, email_verified_at=verified
        )
        self.counted(True)
        return user

    def set_ref(self, name: str, obj: Any) -> None:
        self._refs[name] = obj

    def ref(self, name: str) -> Any:
        try:
            return self._refs[name]
        except KeyError:
            raise CommandError(
                f"No seed reference named {name!r}; does the seeder depend on the one that sets it?"
            ) from None


@dataclass(frozen=True)
class Seeder:
    name: str
    fn: Callable[[SeedContext], None]
    depends: tuple[str, ...] = ()
    profiles: frozenset[str] = field(default_factory=lambda: DEFAULT_PROFILES)


_registry: dict[str, Seeder] = {}


def register(
    name: str,
    fn: Callable[[SeedContext], None],
    depends: list[str] | None = None,
    profiles: set[str] | None = None,
) -> None:
    chosen = frozenset(profiles) if profiles is not None else DEFAULT_PROFILES
    unknown = chosen - set(PROFILES)
    if unknown:
        raise ValueError(f"unknown seed profile(s): {', '.join(sorted(unknown))}")
    _registry[name] = Seeder(name, fn, tuple(depends or ()), chosen)


def registered() -> dict[str, Seeder]:
    return dict(_registry)


def clear() -> None:
    _registry.clear()


def discover() -> None:
    """Import every installed app's `seeds` module so it can register its seeders."""
    autodiscover_modules("seeds")


def ordered(seeders: dict[str, Seeder] | None = None) -> list[Seeder]:
    """All seeders, dependencies first, ties by name. Raises `CommandError` for an unknown dependency or a cycle."""
    items = _registry if seeders is None else seeders
    problems = [
        f"{s.name} depends on unknown seeder {d!r}" for s in items.values() for d in s.depends if d not in items
    ]
    if problems:
        raise CommandError("; ".join(sorted(problems)))
    remaining = {name: set(s.depends) for name, s in items.items()}
    result: list[Seeder] = []
    while remaining:
        ready = sorted(name for name, deps in remaining.items() if not deps)
        if not ready:
            raise CommandError(f"Seeders depend on each other in a cycle: {', '.join(sorted(remaining))}")
        for name in ready:
            result.append(items[name])
            del remaining[name]
        for deps in remaining.values():
            deps.difference_update(ready)
    return result


def seed_platform_users(ctx: SeedContext) -> None:
    people = [
        ("founder1", Role.FOUNDER, UserStatus.ACTIVE, "Demo Founder One"),
        ("founder2", Role.FOUNDER, UserStatus.ACTIVE, "Demo Founder Two"),
        ("investor1", Role.INVESTOR, UserStatus.ACTIVE, "Demo Investor One"),
        ("investor2", Role.INVESTOR, UserStatus.ACTIVE, "Demo Investor Two"),
        ("engineer1", Role.ENGINEER, UserStatus.ACTIVE, "Demo Engineer"),
        ("pending", Role.INVESTOR, UserStatus.PENDING_ONBOARDING, "Demo Pending"),
    ]
    for handle, role, status, full_name in people:
        user = ctx.get_or_create_user(f"{handle}@demo.crowdraise.app", role, status, full_name)
        ctx.set_ref(f"platform.users.{handle}", user)
