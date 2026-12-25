"""PLAT-F20 tests: platform settings registry, service, launch gate, config exposure, command and check."""

import io
import json
import threading
import time
from decimal import Decimal
from typing import Any

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client
from pytest_django import Settings as SettingsWrapper

from crowdraise.accounts.models import Role, User
from crowdraise.audit.models import AuditLog
from crowdraise.events import testing
from crowdraise.events.models import OutboxEvent
from crowdraise.platform import checks
from crowdraise.platform import settings as ps
from crowdraise.platform.errors import DomainError
from crowdraise.platform.models import PlatformSetting
from crowdraise.platform.settings_registry import REGISTRY

pytestmark = pytest.mark.django_db
REASON = "Pilot test of the switch"
DEFAULTS = {
    "HELD_PAYMENTS_ENABLED": False,
    "LEGAL_DRAFTING_MODE": "template_only",
    "CHARGING_ENABLED": False,
    "AI_MONTHLY_BUDGET": None,
    "UPGRADE_TIER_ENABLED": False,
    "platform_fee_investor_pct": Decimal("1.00"),
    "platform_fee_founder_pct": Decimal("1.00"),
    "kyc_confidence_threshold": Decimal("0.85"),
    "KYC_AI_ZERO_RETENTION_AGREEMENT": False,
    "KYC_IMAGE_RETENTION_DAYS_AFTER_CLOSURE": 90,
    "accreditation_valid_days": 90,
    "payout_change_hold_hours": 72,
    "dual_approval_amount_minor": {"USD": 100000},
    "dispute_window_days": 14,
    "dispute_response_days": 3,
    "dispute_decision_days": 7,
    "quality_thresholds": {"weighted": Decimal("3.5"), "min_dimension": Decimal("3"), "grounding": Decimal("4")},
    "stripe_approval_ref": "",
    "counsel_opinion_ref": "",
}


@pytest.fixture
def admin() -> User:
    return User.objects.create_user("root@example.com", role=Role.ADMIN)


def changed_entries() -> list[AuditLog]:
    return list(AuditLog.objects.filter(action="settings.changed").order_by("seq"))


def test_plat_f20_t01_defaults() -> None:
    assert set(DEFAULTS) == set(REGISTRY)
    for key, expected in DEFAULTS.items():
        value = ps.get(key)
        assert value == expected and type(value) is type(expected), key
    assert not PlatformSetting.objects.exists()  # defaults need no rows


def test_plat_f20_t02_set_and_get(admin: User) -> None:
    ps.set("CHARGING_ENABLED", True, actor=admin, reason=REASON)
    assert ps.get("CHARGING_ENABLED") is True
    [entry] = changed_entries()
    assert (entry.target_type, entry.target_id, entry.actor_id) == ("platform_setting", "CHARGING_ENABLED", admin.pk)
    assert entry.data == {"before": {"value": False}, "after": {"value": True}, "reason": REASON}
    testing.drain()
    event = OutboxEvent.objects.get(type="settings.changed")
    assert event.payload == {"key": "CHARGING_ENABLED", "before": False, "after": True, "actor_id": str(admin.pk)}
    row = PlatformSetting.objects.get(key="CHARGING_ENABLED")
    assert (row.updated_by_id, row.reason, row.value_type) == (admin.pk, REASON, "bool")


def test_plat_f20_t03_same_value_is_a_noop(admin: User) -> None:
    ps.set("CHARGING_ENABLED", False, actor=admin, reason=REASON)  # equals the default
    ps.set("dispute_window_days", 30, actor=admin, reason=REASON)
    ps.set("dispute_window_days", 30, actor=admin, reason=REASON)
    assert [e.target_id for e in changed_entries()] == ["dispute_window_days"]
    assert OutboxEvent.objects.filter(type="settings.changed").count() == 1


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("accreditation_valid_days", "x"),
        ("accreditation_valid_days", 0),
        ("accreditation_valid_days", 366),
        ("accreditation_valid_days", True),
        ("accreditation_valid_days", 90.5),
        ("CHARGING_ENABLED", "yes"),
        ("LEGAL_DRAFTING_MODE", "other"),
        ("platform_fee_investor_pct", "10.01"),
        ("platform_fee_investor_pct", "1.005"),
        ("platform_fee_investor_pct", 1.5),
        ("platform_fee_investor_pct", "abc"),
        ("kyc_confidence_threshold", "0.49"),
        ("payout_change_hold_hours", -1),
        ("dual_approval_amount_minor", {}),
        ("dual_approval_amount_minor", {"USD": -1}),
        ("dual_approval_amount_minor", {"ZZZ": 5}),
        ("quality_thresholds", {"weighted": "3.5"}),
        ("quality_thresholds", {"weighted": "6", "min_dimension": "3", "grounding": "4"}),
        ("stripe_approval_ref", "x" * 501),
        ("stripe_approval_ref", 5),
    ],
)
def test_plat_f20_t04_value_validation(admin: User, key: str, value: Any) -> None:
    with pytest.raises(DomainError) as exc:
        ps.set(key, value, actor=admin, reason=REASON)
    assert exc.value.code == "validation_error" and exc.value.status == 400
    assert "value" in exc.value.details["fields"]
    assert not changed_entries() and ps.get(key) == DEFAULTS[key]


@pytest.mark.parametrize("reason", ["short", "", "x" * 2001, "   padded   "])
def test_plat_f20_t05_reason_required(admin: User, reason: str) -> None:
    with pytest.raises(DomainError) as exc:
        ps.set("CHARGING_ENABLED", True, actor=admin, reason=reason)
    assert exc.value.code == "validation_error" and "reason" in exc.value.details["fields"]
    assert ps.get("CHARGING_ENABLED") is False


def test_plat_f20_t06_gate_blocks(admin: User) -> None:
    with pytest.raises(DomainError) as exc:
        ps.set("HELD_PAYMENTS_ENABLED", True, actor=admin, reason=REASON)
    assert (exc.value.code, exc.value.status) == ("launch_gate_not_met", 422)
    assert exc.value.details == {"missing": ["stripe_approval_ref", "counsel_opinion_ref"]}
    assert ps.get("HELD_PAYMENTS_ENABLED") is False and not changed_entries()


def test_plat_f20_t07_gate_partial(admin: User) -> None:
    ps.set("stripe_approval_ref", "Stripe email 2027-03-01 #4411", actor=admin, reason=REASON)
    with pytest.raises(DomainError) as exc:
        ps.set("HELD_PAYMENTS_ENABLED", True, actor=admin, reason=REASON)
    assert exc.value.code == "launch_gate_not_met" and exc.value.details["missing"] == ["counsel_opinion_ref"]
    assert ps.get("stripe_approval_ref") == "Stripe email 2027-03-01 #4411"  # the valid change before it stays


def test_plat_f20_t08_gate_passes_atomically(admin: User) -> None:
    ps.set_many(
        {
            "stripe_approval_ref": "Stripe email 2027-03-01 #4411",
            "counsel_opinion_ref": "Opinion letter 2027-03-05",
            "HELD_PAYMENTS_ENABLED": True,
        },
        actor=admin,
        reason="Pilot go-live after approvals",
    )
    assert ps.get("HELD_PAYMENTS_ENABLED") is True
    assert sorted(e.target_id for e in changed_entries()) == [
        "HELD_PAYMENTS_ENABLED",
        "counsel_opinion_ref",
        "stripe_approval_ref",
    ]
    assert ps.public()["HELD_PAYMENTS_ENABLED"] is True


def test_plat_f20_set_many_is_all_or_nothing(admin: User) -> None:
    with pytest.raises(DomainError):
        ps.set_many({"CHARGING_ENABLED": True, "dispute_window_days": 0}, actor=admin, reason=REASON)
    assert ps.get("CHARGING_ENABLED") is False and not changed_entries()
    with pytest.raises(DomainError):  # gate fails after the other key was staged
        ps.set_many({"CHARGING_ENABLED": True, "HELD_PAYMENTS_ENABLED": True}, actor=admin, reason=REASON)
    assert ps.get("CHARGING_ENABLED") is False and not changed_entries()


def test_plat_f20_t09_clearing_a_ref_while_held_is_on(admin: User) -> None:
    ps.set_many(
        {"stripe_approval_ref": "ref one", "counsel_opinion_ref": "ref two", "HELD_PAYMENTS_ENABLED": True},
        actor=admin,
        reason="Pilot go-live after approvals",
    )
    with pytest.raises(DomainError) as exc:
        ps.set("counsel_opinion_ref", "", actor=admin, reason=REASON)
    assert exc.value.code == "launch_gate_not_met" and exc.value.details["missing"] == ["counsel_opinion_ref"]
    assert ps.get("counsel_opinion_ref") == "ref two"
    ps.set_many({"HELD_PAYMENTS_ENABLED": False, "counsel_opinion_ref": ""}, actor=admin, reason=REASON)  # off first
    assert ps.get("counsel_opinion_ref") == "" and ps.get("HELD_PAYMENTS_ENABLED") is False


def test_plat_f20_t10_unknown_key(admin: User) -> None:
    with pytest.raises(KeyError):
        ps.get("nope")
    with pytest.raises(KeyError):
        ps.set("nope", 1, actor=admin, reason=REASON)


def test_plat_f20_t11_cache_invalidation(admin: User) -> None:
    assert ps.get("dispute_window_days") == 14
    assert cache.get("psetting:dispute_window_days") == {"v": 14}
    ps.set("dispute_window_days", 21, actor=admin, reason=REASON)
    assert ps.get("dispute_window_days") == 21
    PlatformSetting.objects.filter(key="dispute_window_days").update(value=30)  # behind the cache's back
    assert ps.get("dispute_window_days") == 21  # still cached, up to 60 s


def test_plat_f20_cached_reads_do_not_query(django_assert_num_queries: Any) -> None:
    ps.get("dispute_window_days")
    with django_assert_num_queries(0):
        for _ in range(50):
            assert ps.get("dispute_window_days") == 14


def test_plat_f20_cached_read_is_fast() -> None:
    ps.get("dispute_window_days")
    samples = []
    for _ in range(200):
        started = time.perf_counter()
        ps.get("dispute_window_days")
        samples.append(time.perf_counter() - started)
    samples.sort()
    assert samples[int(len(samples) * 0.95)] < 0.001  # p95 under 1 ms


@pytest.mark.django_db(transaction=True)
def test_plat_f20_t12_concurrent_writes(admin: User) -> None:
    errors: list[BaseException] = []

    def write(days: int) -> None:
        try:
            ps.set("dispute_window_days", days, actor=admin, reason=REASON)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=write, args=(days,)) for days in (20, 30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert ps.get("dispute_window_days") in (20, 30)
    assert len(changed_entries()) == 2
    assert {e.data["after"]["value"] for e in changed_entries()} == {20, 30}


def test_plat_f20_t13_public_config(client: Client, admin: User) -> None:
    ps.set_many(
        {"stripe_approval_ref": "secret ref", "AI_MONTHLY_BUDGET": {"amount_minor": 5, "currency": "USD"}},
        actor=admin,
        reason=REASON,
    )
    ps.set("platform_fee_founder_pct", "2.50", actor=admin, reason=REASON)
    features = client.get("/api/v1/config").json()["features"]
    assert features["platform_fee_founder_pct"] == "2.50" and features["platform_fee_investor_pct"] == "1.00"
    private = set(REGISTRY) - {k for k, d in REGISTRY.items() if d.public}
    assert private and not {k.lower() for k in private} & set(features)
    assert "secret ref" not in json.dumps(features)
    extras = {"ai_budget_level", "ai_paused_until", "social_providers"}  # computed, not stored (PLAT-DELTA-01)
    assert set(features) - extras == {k.lower() for k, d in REGISTRY.items() if d.public}


def test_plat_f20_t14_money_object(admin: User) -> None:
    ps.set("AI_MONTHLY_BUDGET", {"amount_minor": 50000, "currency": "usd"}, actor=admin, reason=REASON)
    assert ps.get("AI_MONTHLY_BUDGET") == {"amount_minor": 50000, "currency": "USD"}
    assert PlatformSetting.objects.get(key="AI_MONTHLY_BUDGET").value == {"amount_minor": 50000, "currency": "USD"}
    for bad in (
        {"amount_minor": 0, "currency": "USD"},
        {"amount_minor": 5, "currency": "XXX"},
        {"amount_minor": 5},
        "5",
    ):
        with pytest.raises(DomainError) as exc:
            ps.set("AI_MONTHLY_BUDGET", bad, actor=admin, reason=REASON)
        assert exc.value.code == "validation_error"
    ps.set("AI_MONTHLY_BUDGET", None, actor=admin, reason=REASON)  # unset again
    assert ps.get("AI_MONTHLY_BUDGET") is None
    assert [e.data["after"]["value"] for e in changed_entries()][-1] is None


def test_plat_f20_register_validator(admin: User) -> None:
    def small_only(value: Any) -> None:
        if value["amount_minor"] > 1000:
            raise DomainError("budget_too_large", "The budget is too large.", 400)

    ps.register_validator("AI_MONTHLY_BUDGET", small_only)
    with pytest.raises(DomainError) as exc:
        ps.set("AI_MONTHLY_BUDGET", {"amount_minor": 5000, "currency": "USD"}, actor=admin, reason=REASON)
    assert exc.value.code == "budget_too_large"
    ps.set("AI_MONTHLY_BUDGET", {"amount_minor": 500, "currency": "USD"}, actor=admin, reason=REASON)
    with pytest.raises(KeyError):
        ps.register_validator("nope", small_only)


def test_plat_f20_decimals_are_strings_in_storage(admin: User) -> None:
    ps.set("platform_fee_investor_pct", "2.5", actor=admin, reason=REASON)
    assert PlatformSetting.objects.get(key="platform_fee_investor_pct").value == "2.50"
    assert ps.get("platform_fee_investor_pct") == Decimal("2.50")
    ps.set(
        "quality_thresholds", {"weighted": 4, "min_dimension": "2.5", "grounding": "5.0"}, actor=admin, reason=REASON
    )
    assert ps.get("quality_thresholds") == {
        "weighted": Decimal("4"),
        "min_dimension": Decimal("2.5"),
        "grounding": Decimal("5.0"),
    }
    assert ps.get_many(["dispute_window_days", "CHARGING_ENABLED"]) == {
        "dispute_window_days": 14,
        "CHARGING_ENABLED": False,
    }


def test_plat_f20_t16_audit_has_no_pii(admin: User) -> None:
    ps.set("stripe_approval_ref", "Stripe letter 2027-03-01", actor=admin, reason=REASON)
    [entry] = changed_entries()
    assert set(entry.data) == {"before", "after", "reason"} and entry.actor_id == admin.pk
    assert "example.com" not in json.dumps(entry.data)
    with pytest.raises(DomainError) as exc:
        ps.set("stripe_approval_ref", "send to ceo@stripe.com", actor=admin, reason=REASON)
    assert "value" in exc.value.details["fields"]
    with pytest.raises(DomainError) as exc:
        ps.set("CHARGING_ENABLED", True, actor=admin, reason="Asked by ceo@example.com today")
    assert "reason" in exc.value.details["fields"]


def test_plat_f20_system_actor(admin: User) -> None:
    ps.set("CHARGING_ENABLED", True, actor=None, reason=REASON)
    [entry] = changed_entries()
    assert entry.actor_role == "system" and entry.actor_id is None


# --- setsetting command ------------------------------------------------------------------------------------------


def run_setsetting(*args: str) -> str:
    out = io.StringIO()
    call_command("setsetting", *args, stdout=out)
    return out.getvalue()


def test_plat_f20_t15_setsetting_guard(settings: SettingsWrapper) -> None:
    settings.DEBUG = False
    with pytest.raises(CommandError, match="--force-production"):
        run_setsetting("CHARGING_ENABLED", "true", "--reason", REASON)
    assert ps.get("CHARGING_ENABLED") is False
    assert "CHARGING_ENABLED = true" in run_setsetting(
        "CHARGING_ENABLED", "true", "--reason", REASON, "--force-production"
    )
    assert ps.get("CHARGING_ENABLED") is True


def test_plat_f20_setsetting_development(settings: SettingsWrapper) -> None:
    settings.DEBUG = True
    assert 'platform_fee_investor_pct = "2.50"' in run_setsetting(
        "platform_fee_investor_pct", '"2.5"', "--reason", REASON
    )
    assert changed_entries()[-1].actor_role == "system"
    with pytest.raises(CommandError, match="not valid JSON"):
        run_setsetting("CHARGING_ENABLED", "tru", "--reason", REASON)
    with pytest.raises(CommandError, match="unknown platform setting"):
        run_setsetting("nope", "1", "--reason", REASON)
    with pytest.raises(CommandError, match="validation_error"):
        run_setsetting("dispute_window_days", "0", "--reason", REASON)
    with pytest.raises(CommandError, match="launch_gate_not_met"):
        run_setsetting("HELD_PAYMENTS_ENABLED", "true", "--reason", REASON)


# --- startup check -----------------------------------------------------------------------------------------------


def test_plat_f20_check_warns_about_invalid_stored_values() -> None:
    assert checks.stored_settings_are_valid(None, databases=["default"]) == []
    PlatformSetting.objects.create(key="dispute_window_days", value=500, value_type="int")
    PlatformSetting.objects.create(key="old_key", value=1, value_type="int")
    PlatformSetting.objects.create(key="CHARGING_ENABLED", value=True, value_type="bool")
    messages = checks.stored_settings_are_valid(None, databases=["default"])
    assert sorted(str(m.id) for m in messages) == ["crowdraise.W001", "crowdraise.W002"]
    assert checks.stored_settings_are_valid(None, databases=None) == []  # no database access without the option
