"""PLAT-F19 tests: seed registry and command, createadmin."""

import io
import time
from collections.abc import Iterator
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from pytest_django import Settings as SettingsWrapper

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit.models import AuditLog
from crowdraise.platform import seed

pytestmark = pytest.mark.django_db

DEMO_USERS = {
    "founder1@demo.crowdraise.app": ("founder", "active", "Demo Founder One"),
    "founder2@demo.crowdraise.app": ("founder", "active", "Demo Founder Two"),
    "investor1@demo.crowdraise.app": ("investor", "active", "Demo Investor One"),
    "investor2@demo.crowdraise.app": ("investor", "active", "Demo Investor Two"),
    "engineer1@demo.crowdraise.app": ("engineer", "active", "Demo Engineer"),
    "pending@demo.crowdraise.app": ("investor", "pending_onboarding", "Demo Pending"),
}
LONG_PASSWORD = "a-long-password-1"  # 17 characters, test value


@pytest.fixture(autouse=True)
def _seed_environment(settings: SettingsWrapper) -> Iterator[None]:
    """Seeding allowed; the registry (with the built-in seeder) is restored after each test."""
    settings.ALLOW_SEED = True
    seed.discover()
    saved = seed.registered()
    saved_hooks = list(seed.admin_created_hooks)  # AUTH registers its profile hook at startup (AUTH-F10)
    yield
    seed.clear()
    seed._registry.update(saved)
    seed.admin_created_hooks[:] = saved_hooks


def run_seed(*args: str) -> str:
    out = io.StringIO()
    call_command("seed", *args, stdout=out)
    return out.getvalue()


def noop(ctx: seed.SeedContext) -> None:
    return None


def test_plat_f19_t01_seed_creates_users() -> None:
    output = run_seed("--profile", "test")
    assert "seeded platform.users (created 6, existing 0)" in output
    users = {
        u.email: (u.role, u.status, u.full_name) for u in User.objects.filter(email__endswith="@demo.crowdraise.app")
    }
    assert users == DEMO_USERS
    user = User.objects.get(email="founder1@demo.crowdraise.app")
    assert user.check_password(seed.TEST_PASSWORD) and user.email_verified_at is not None


def test_plat_f19_t02_idempotent() -> None:
    run_seed("--profile", "test")
    before = set(User.objects.values_list("pk", flat=True))
    assert "created 0, existing 6" in run_seed("--profile", "test")
    assert set(User.objects.values_list("pk", flat=True)) == before


def test_plat_f19_t03_dependency_order() -> None:
    seed.clear()
    seed.register("a", noop, depends=["b"])
    seed.register("b", noop)
    seed.register("c", noop)
    assert [s.name for s in seed.ordered()] == ["b", "c", "a"]  # ties by name, dependencies first


def test_plat_f19_t03b_dependent_seeder_runs_after_its_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    seed.clear()
    seed.register("platform.users", lambda ctx: calls.append("users"))
    seed.register("later", lambda ctx: calls.append("later"), depends=["platform.users"])
    monkeypatch.setattr(seed, "discover", lambda: None)
    run_seed("--profile", "test")
    assert calls == ["users", "later"]


def test_plat_f19_t04_cycle() -> None:
    seed.clear()
    seed.register("a", noop, depends=["b"])
    seed.register("b", noop, depends=["a"])
    with pytest.raises(CommandError, match="cycle.*a.*b"):
        seed.ordered()


def test_plat_f19_t05_unknown_dependency() -> None:
    seed.clear()
    seed.register("a", noop, depends=["z"])
    with pytest.raises(CommandError, match="unknown seeder 'z'"):
        seed.ordered()


def test_plat_f19_t06_only(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    seed.register("extra", lambda ctx: calls.append("extra"))
    output = run_seed("--profile", "test", "--only", "platform.users")
    assert "platform.users" in output and "extra" not in output and calls == []
    assert User.objects.filter(email__endswith="@demo.crowdraise.app").count() == 6
    with pytest.raises(CommandError, match="Unknown seeder"):
        run_seed("--profile", "test", "--only", "nope")


def test_plat_f19_profile_filter() -> None:
    seed.register("demo-only", lambda ctx: None, profiles={"demo"})
    assert "demo-only" not in run_seed("--profile", "test")
    with pytest.raises(ValueError, match="unknown seed profile"):
        seed.register("bad", noop, profiles={"prod"})


def test_plat_f19_t07_production_guard(settings: SettingsWrapper) -> None:
    settings.DEBUG = False
    settings.ALLOW_SEED = False
    with pytest.raises(CommandError, match="Seeding is disabled in this environment."):
        run_seed("--profile", "test")
    assert not User.objects.filter(email__endswith="@demo.crowdraise.app").exists()
    settings.DEBUG = True  # development
    run_seed("--profile", "test")
    assert User.objects.filter(email__endswith="@demo.crowdraise.app").count() == 6


def test_plat_f19_t08_demo_needs_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEED_PASSWORD", raising=False)
    with pytest.raises(CommandError, match="SEED_PASSWORD"):
        run_seed("--profile", "demo")
    assert not User.objects.filter(email__endswith="@demo.crowdraise.app").exists()  # rolled back
    monkeypatch.setenv("SEED_PASSWORD", LONG_PASSWORD)
    run_seed("--profile", "demo")
    assert User.objects.get(email="investor1@demo.crowdraise.app").check_password(LONG_PASSWORD)


def test_plat_f19_t13_deterministic_random() -> None:
    first, second = seed.SeedContext("test"), seed.SeedContext("test")
    assert [first.random.random() for _ in range(5)] == [second.random.random() for _ in range(5)]


def test_plat_f19_refs_are_shared_between_seeders(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []
    seed.register(
        "needs-users", lambda ctx: seen.append(ctx.ref("platform.users.founder1").email), depends=["platform.users"]
    )
    run_seed("--profile", "test")
    assert seen == ["founder1@demo.crowdraise.app"]
    with pytest.raises(CommandError, match="No seed reference"):
        seed.SeedContext("test").ref("missing")


def test_plat_f19_seeder_failure_rolls_back_only_itself() -> None:
    def broken(ctx: seed.SeedContext) -> None:
        ctx.get_or_create_user("x@demo.crowdraise.app", Role.FOUNDER)
        raise RuntimeError("boom")

    seed.register("zz-broken", broken, depends=["platform.users"])
    with pytest.raises(RuntimeError):
        run_seed("--profile", "test")
    assert User.objects.filter(email__endswith="@demo.crowdraise.app").count() == 6  # users kept, broken one gone


def test_plat_f19_speed() -> None:
    started = time.perf_counter()
    run_seed("--profile", "test")
    assert time.perf_counter() - started < 5


# --- createadmin -------------------------------------------------------------------------------------------------


def create_admin(monkeypatch: pytest.MonkeyPatch, password: str, *args: str) -> str:
    monkeypatch.setattr("sys.stdin", io.StringIO(password + "\n"))
    out = io.StringIO()
    call_command("createadmin", *args, "--password-stdin", stdout=out)
    return out.getvalue()


def test_plat_f19_t09_createadmin(monkeypatch: pytest.MonkeyPatch) -> None:
    create_admin(monkeypatch, "fourteen-chars", "--email", "Boss@Example.com", "--full-name", "Ada Admin")
    admin = User.objects.get(email="boss@example.com")
    assert (admin.role, admin.status, admin.is_staff) == (Role.ADMIN, UserStatus.ACTIVE, True)
    assert admin.email_verified_at is not None and admin.full_name == "Ada Admin"
    assert admin.check_password("fourteen-chars") and not admin.is_superuser
    entry = AuditLog.objects.get(action="admin.created")
    assert entry.data == {"user_id": str(admin.pk), "super": False, "via": "createadmin"}
    assert "example.com" not in str(entry.data)
    assert entry.target_id == str(admin.pk)


def test_plat_f19_t10_short_password(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(CommandError, match="at least 12"):
        create_admin(monkeypatch, "short-pw", "--email", "a@x.com")
    assert not User.objects.filter(email="a@x.com").exists() and not AuditLog.objects.exists()


def test_plat_f19_t11_duplicate_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    User.objects.create_user("a@x.com", role=Role.FOUNDER)
    with pytest.raises(CommandError, match="A user with this email already exists."):
        create_admin(monkeypatch, LONG_PASSWORD, "--email", "A@X.com")


def test_plat_f19_t12_super_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, bool]] = []
    seed.admin_created_hooks.append(lambda user, is_super: calls.append((user.email, is_super)))
    create_admin(monkeypatch, LONG_PASSWORD, "--email", "root@x.com", "--super")
    create_admin(monkeypatch, LONG_PASSWORD, "--email", "plain@x.com")
    assert calls == [("root@x.com", True), ("plain@x.com", False)]
    assert AuditLog.objects.filter(action="admin.created", data__super=True).count() == 1


def test_plat_f19_hook_failure_creates_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(user: User, is_super: bool) -> None:
        raise RuntimeError("hook")

    seed.admin_created_hooks.append(failing)
    with pytest.raises(RuntimeError):
        create_admin(monkeypatch, LONG_PASSWORD, "--email", "root@x.com")
    assert not User.objects.filter(email="root@x.com").exists()


def test_plat_f19_createadmin_prompts_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: Any = iter([LONG_PASSWORD, LONG_PASSWORD])
    monkeypatch.setattr("crowdraise.platform.management.commands.createadmin.getpass", lambda prompt: next(answers))
    call_command("createadmin", "--email", "p@x.com", stdout=io.StringIO())
    assert User.objects.get(email="p@x.com").check_password(LONG_PASSWORD)
    mismatch: Any = iter([LONG_PASSWORD, LONG_PASSWORD + "x"])
    monkeypatch.setattr("crowdraise.platform.management.commands.createadmin.getpass", lambda prompt: next(mismatch))
    with pytest.raises(CommandError, match="do not match"):
        call_command("createadmin", "--email", "q@x.com", stdout=io.StringIO())


def test_plat_f19_createadmin_allowed_in_production(settings: SettingsWrapper, monkeypatch: pytest.MonkeyPatch) -> None:
    settings.DEBUG = False
    settings.ALLOW_SEED = False
    create_admin(monkeypatch, LONG_PASSWORD, "--email", "prod@x.com")
    assert User.objects.filter(email="prod@x.com").exists()
