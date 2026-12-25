"""PLAT-F21 tests: price table, metering, levels, policy, refusal and downgrade, status and configuration checks."""

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import time_machine
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import Client
from pytest_django import Settings as SettingsWrapper

from crowdraise.audit.models import AuditLog
from crowdraise.events import testing
from crowdraise.events.models import OutboxEvent
from crowdraise.platform import ai, ai_budget, checks, providers
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.ai_budget import AiPaused, BudgetPolicy
from crowdraise.platform.errors import DomainError
from crowdraise.platform.models import AiBudgetPeriod, AiCostEntry, PlatformSetting

pytestmark = pytest.mark.django_db
REASON = "Pilot budget for the test"
PRICES = {
    "m": {"input_per_mtok_minor": 300, "output_per_mtok_minor": 1500},
    "big": {"input_per_mtok_minor": 1000, "output_per_mtok_minor": 5000},
}
TASKS = {
    "essential_chat": {"tier": "chat", "budget_class": "essential"},
    "standard_chat": {"tier": "chat", "budget_class": "standard"},
    "standard_long": {"tier": "long", "budget_class": "standard"},
    "reducible_classify": {"tier": "classify", "budget_class": "reducible"},
}
LEVEL_AT = {"normal": 0, "alert": 7000, "degrade_1": 8500, "degrade_2": 9500, "essential_only": 10000}  # of 10,000


@pytest.fixture(autouse=True)
def _budget_environment(settings: SettingsWrapper, tmp_path: Path) -> Iterator[None]:
    (tmp_path / "ai").mkdir()
    (tmp_path / "ai" / "tasks.v1.json").write_text(json.dumps(TASKS))
    settings.SCHEMAS_DIR = str(tmp_path)
    settings.AI_PRICE_TABLE = PRICES
    settings.AI_PRICE_CURRENCY = "USD"
    ai.clear_hooks()
    ai_budget.register()
    yield
    ai.clear_hooks()


def set_budget(minor: int | None, currency: str = "USD") -> None:
    value = None if minor is None else {"amount_minor": minor, "currency": currency}
    platform_settings.set("AI_MONTHLY_BUDGET", value, actor=None, reason=REASON)


def level() -> str:
    return ai_budget.current_period().level


def script_answer(model: str = "m", usage: tuple[int, int] = (1000, 2000)) -> Any:
    llm = providers.get("llm")
    llm.script(
        "/v1/llm/complete",
        {
            "output": "ok",
            "model": model,
            "prompt_id": "p",
            "prompt_version": "v1",
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1]},
            "ai_generated": True,
            "advisory_scope": None,
        },
    )
    return llm


def call(task: str) -> ai.AIResult:
    return ai.complete(task, "p", "v1", user=None, input={})


def reach(spent: int) -> None:
    """Bring this month's spend to exactly `spent` (hosting costs, so no model call is needed)."""
    ai_budget.add_cost("hosting", spent - ai_budget.current_period().spent_minor, "USD", "test")


def test_budget_degradation_uses_configured_provider_model(settings: SettingsWrapper) -> None:
    settings.AI_MODEL_DEGRADED_CHAT = "openai/gpt-oss-20b"
    policy = BudgetPolicy("degrade_2", None)
    assert policy.model_override_for("standard_chat") == "openai/gpt-oss-20b"
    assert policy.model_override_for("essential_chat") is None
    assert policy.model_override_for("standard_long") is None


def test_plat_f21_t01_cost_calculation() -> None:
    assert ai_budget.cost_minor("m", 1000, 2000) == 4  # ceil((300,000 + 3,000,000) / 1e6)
    assert ai_budget.cost_minor("m", 0, 0) == 0
    assert ai_budget.cost_minor("m", 1, 0) == 1  # always rounds up
    assert ai_budget.cost_minor("m", 1_000_000, 1_000_000) == 1800


def test_plat_f21_t02_metering() -> None:
    set_budget(100_000)
    script_answer()
    call("standard_chat")
    [entry] = AiCostEntry.objects.all()
    assert (entry.kind, entry.task, entry.model, entry.amount_minor, entry.currency) == (
        "llm",
        "standard_chat",
        "m",
        4,
        "USD",
    )
    assert (entry.input_tokens, entry.output_tokens) == (1000, 2000)
    assert ai_budget.current_period().spent_minor == 4


@pytest.mark.parametrize(("name", "spent"), list(LEVEL_AT.items()))
def test_plat_f21_t03_levels(name: str, spent: int) -> None:
    set_budget(10_000)
    if spent:
        reach(spent - 1)
        assert level() != name  # one unit short of this level's threshold
        reach(spent)
    assert level() == name


def test_plat_f21_t03b_just_below_each_threshold() -> None:
    assert [ai_budget.level_for(s, 10_000) for s in (6999, 7000, 8499, 8500, 9499, 9500, 9999, 10_000, 50_000)] == [
        "normal",
        "alert",
        "alert",
        "degrade_1",
        "degrade_1",
        "degrade_2",
        "degrade_2",
        "essential_only",
        "essential_only",
    ]
    assert ai_budget.level_for(5, None) == "normal" and ai_budget.level_for(5, 0) == "normal"


def test_plat_f21_t04_level_change_side_effects() -> None:
    set_budget(10_000)
    testing.drain()
    reach(6999)
    reach(7100)  # crosses 70 % once; staying in alert changes nothing
    testing.drain()
    [entry] = AuditLog.objects.filter(action="ai_budget.level_changed")
    assert (
        entry.actor_id is None and entry.actor_role == "system" and entry.target_id == ai_budget.current_period().month
    )
    assert entry.data["from"] == "normal" and entry.data["to"] == "alert" and entry.data["pct"] == "71.00"
    [event] = OutboxEvent.objects.filter(type="ai_budget.level_changed")
    assert event.payload == {"month": entry.target_id, "from": "normal", "to": "alert", "pct": "71.00"}
    assert ai_budget.current_period().level_changed_at is not None


ALLOWED = {
    "normal": {"essential", "standard", "reducible"},
    "alert": {"essential", "standard", "reducible"},
    "degrade_1": {"essential", "standard"},
    "degrade_2": {"essential", "standard"},
    "essential_only": {"essential"},
}
CAPS = {"normal": None, "alert": None, "degrade_1": 10, "degrade_2": 10, "essential_only": 0}


@pytest.mark.parametrize("name", ai_budget.LEVELS)
def test_plat_f21_t05_policy_table(name: str) -> None:
    current = BudgetPolicy(name, None)
    for budget_class in ("essential", "standard", "reducible"):
        assert current.allows(budget_class) is (budget_class in ALLOWED[name]), (name, budget_class)
    assert current.allows("unknown") is False
    assert current.hosted_runs_daily_cap == CAPS[name]
    assert current.document_regeneration_paused is (name in ("degrade_2", "essential_only"))
    overrides = {t: current.model_override_for(t) for t in TASKS}
    expected = {"standard_chat": "claude-haiku-5-5"} if name == "degrade_2" else {}
    assert {t: m for t, m in overrides.items() if m} == expected
    assert current.model_override_for("not_in_registry") is None


def test_plat_f21_policy_reads_the_current_level() -> None:
    set_budget(10_000)
    current = ai_budget.policy()
    assert current.level == "normal" and current.paused_until is None
    reach(8500)
    degraded = ai_budget.policy()
    assert degraded.level == "degrade_1" and degraded.hosted_runs_daily_cap == 10
    assert degraded.paused_until is not None and (degraded.paused_until.day, degraded.paused_until.hour) == (1, 0)


@time_machine.travel(datetime(2027, 3, 15, 12, tzinfo=UTC), tick=False)
def test_plat_f21_t06_refusal() -> None:
    set_budget(10_000)
    reach(8500)
    llm = script_answer()
    with pytest.raises(AiPaused) as exc:
        call("reducible_classify")
    assert (exc.value.code, exc.value.status) == ("ai_paused", 503)
    assert exc.value.details == {"until": "2027-04-01T00:00:00Z", "level": "degrade_1"}
    assert "2027-04-01" in exc.value.message
    assert llm.calls == [] and not AiCostEntry.objects.filter(kind="llm").exists()
    assert call("standard_chat").output == "ok"  # standard still runs at degrade_1


@time_machine.travel(datetime(2026, 12, 20, tzinfo=UTC), tick=False)
def test_plat_f21_refusal_date_rolls_over_the_year() -> None:
    set_budget(10_000)
    reach(10_000)
    with pytest.raises(AiPaused) as exc:
        call("standard_chat")
    assert exc.value.details["until"] == "2027-01-01T00:00:00Z"


def test_plat_f21_t07_model_downgrade() -> None:
    set_budget(10_000)
    reach(9500)
    llm = script_answer()
    call("standard_chat")
    assert llm.calls[-1][1]["json"]["model_override"] == "claude-haiku-5-5"
    call("standard_long")
    assert "model_override" not in llm.calls[-1][1]["json"]
    call("essential_chat")
    assert "model_override" not in llm.calls[-1][1]["json"]


def test_plat_f21_downgrade_is_not_applied_below_degrade_2() -> None:
    set_budget(10_000)
    reach(8500)
    llm = script_answer()
    call("standard_chat")
    assert "model_override" not in llm.calls[-1][1]["json"]


def test_plat_f21_t08_essential_only() -> None:
    set_budget(10_000)
    reach(10_000)
    script_answer()
    assert call("essential_chat").output == "ok"
    for task in ("standard_chat", "standard_long", "reducible_classify"):
        with pytest.raises(AiPaused):
            call(task)


def test_plat_f21_t09_budget_unset() -> None:
    testing.drain()
    reach(5_000_000)
    assert level() == "normal"
    info = ai_budget.status()
    assert info["budget_unset"] is True and info["budget_minor"] is None and info["level"] == "normal"
    script_answer()
    assert call("reducible_classify").output == "ok"
    testing.drain()
    assert not OutboxEvent.objects.filter(type="ai_budget.level_changed").exists()
    assert not AuditLog.objects.filter(action="ai_budget.level_changed").exists()


def test_plat_f21_t10_budget_raised() -> None:
    set_budget(10_000)
    reach(9500)
    assert level() == "degrade_2"
    testing.drain()
    OutboxEvent.objects.all().delete()
    set_budget(13_000)  # 9500 / 13000 = 73.08 %
    testing.drain()  # the settings.changed handler updates the period
    period = AiBudgetPeriod.objects.get()
    assert (period.level, period.budget_minor) == ("alert", 13_000)
    [event] = OutboxEvent.objects.filter(type="ai_budget.level_changed")
    assert (event.payload["from"], event.payload["to"], event.payload["pct"]) == ("degrade_2", "alert", "73.08")


def test_plat_f21_budget_removed_returns_to_normal() -> None:
    set_budget(10_000)
    reach(9600)
    set_budget(None)
    assert level() == "normal" and ai_budget.status()["budget_unset"] is True


def test_plat_f21_t11_new_month() -> None:
    with time_machine.travel(datetime(2027, 1, 31, 23, 59, tzinfo=UTC), tick=False):
        set_budget(10_000)
        reach(10_000)
        assert (ai_budget.current_period().month, level()) == ("2027-01", "essential_only")
    with time_machine.travel(datetime(2027, 2, 1, 0, 1, tzinfo=UTC), tick=False):
        period = ai_budget.current_period()
        assert (period.month, period.level, period.spent_minor, period.budget_minor) == ("2027-02", "normal", 0, 10_000)
        script_answer()
        assert call("reducible_classify").output == "ok"
    assert AiBudgetPeriod.objects.count() == 2


def test_plat_f21_t12_hosting_cost() -> None:
    set_budget(10_000)
    ai_budget.add_cost("hosting", 5000, "USD", "inv-1")
    [entry] = AiCostEntry.objects.all()
    assert (entry.kind, entry.amount_minor, entry.ref, entry.task) == ("hosting", 5000, "inv-1", "")
    assert ai_budget.current_period().spent_minor == 5000
    ai_budget.add_cost("hosting", 2000, "USD", "inv-2")
    assert level() == "alert"  # 70 %


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("hosting", -1, "USD", "x"), "whole number"),
        (("hosting", 1.5, "USD", "x"), "whole number"),
        (("hosting", 5, "EUR", "x"), "USD"),
        (("llm", 5, "USD", "x"), "hosting"),
        (("hosting", 5, "USD", "x" * 201), "200"),
    ],
)
def test_plat_f21_add_cost_validation(args: tuple[Any, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        ai_budget.add_cost(*args)
    assert not AiCostEntry.objects.exists()


def test_plat_f21_t13_currency_mismatch() -> None:
    with pytest.raises(DomainError) as exc:
        set_budget(10_000, "EUR")
    assert exc.value.status == 400 and "value" in exc.value.details["fields"]
    assert platform_settings.get("AI_MONTHLY_BUDGET") is None
    PlatformSetting.objects.create(
        key="AI_MONTHLY_BUDGET", value={"amount_minor": 5, "currency": "EUR"}, value_type="money"
    )
    cache.delete("psetting:AI_MONTHLY_BUDGET")  # written behind the cache
    [error] = checks.ai_budget_currency(None, databases=["default"])
    assert error.id == "crowdraise.E001" and isinstance(error.level, int) and error.level >= 40
    assert checks.ai_budget_currency(None, databases=None) == []


def test_plat_f21_t14_missing_price(json_logs: list[dict[str, Any]]) -> None:
    assert ai_budget.cost_minor("unlisted-model", 1_000_000, 0) == 1000  # the most expensive entry ("big")
    [line] = [entry for entry in json_logs if entry["event"] == "ai_budget.price_missing"]
    assert line["level"] == "warning" and line["model"] == "unlisted-model"


def test_plat_f21_empty_price_table_costs_nothing_and_warns(
    settings: SettingsWrapper, json_logs: list[dict[str, Any]]
) -> None:
    settings.AI_PRICE_TABLE = {}
    assert ai_budget.cost_minor("m", 1000, 1000) == 0
    assert any(entry["event"] == "ai_budget.price_table_empty" for entry in json_logs)
    assert [m.id for m in checks.ai_budget_configuration(None)] == ["crowdraise.W003"]


@pytest.mark.django_db(transaction=True)
def test_plat_f21_t15_concurrent_metering() -> None:
    set_budget(10_000_000)
    ai_budget.current_period()
    result = ai.AIResult("x", "m", "p", "v1", {"input_tokens": 1_000_000, "output_tokens": 0})  # costs 300 each
    errors: list[BaseException] = []

    def meter() -> None:
        try:
            ai_budget._post_call("standard_chat", None, result)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=meter) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert AiCostEntry.objects.count() == 20
    assert (
        ai_budget.current_period().spent_minor
        == 20 * 300
        == sum(AiCostEntry.objects.values_list("amount_minor", flat=True))
    )
    assert AiBudgetPeriod.objects.count() == 1


def test_plat_f21_t16_non_ai_features_unaffected(client: Client) -> None:
    set_budget(10_000)
    reach(10_000)
    assert level() == "essential_only"
    assert client.get("/health/ready").status_code == 200
    assert client.get("/api/v1/config").status_code == 200
    assert client.get("/health/live").status_code == 200


def test_plat_f21_t17_status() -> None:
    set_budget(10_000)
    script_answer(usage=(1_000_000, 0))  # 300
    call("standard_chat")
    call("standard_chat")
    call("essential_chat")
    ai_budget.add_cost("hosting", 1000, "USD", "inv")
    info = ai_budget.status()
    assert info["by_task"] == [
        {"task": "standard_chat", "amount_minor": 600},
        {"task": "essential_chat", "amount_minor": 300},
    ]
    assert (info["spent_minor"], info["hosting_minor"], info["budget_minor"], info["currency"]) == (
        1900,
        1000,
        10_000,
        "USD",
    )
    assert (info["pct"], info["level"], info["budget_unset"]) == ("19.00", "normal", False)
    assert set(info) >= {"month", "budget_minor", "currency", "spent_minor", "pct", "level", "budget_unset", "by_task"}


def test_plat_f21_unknown_task_is_standard() -> None:
    assert ai_budget.task_info("nobody") == ("standard", None)
    set_budget(10_000)
    reach(10_000)
    with pytest.raises(AiPaused):
        call("nobody")


def test_plat_f21_metering_failure_does_not_fail_the_call(
    monkeypatch: pytest.MonkeyPatch, json_logs: list[dict[str, Any]]
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(ai_budget, "_record", broken)
    script_answer()
    assert call("standard_chat").output == "ok"
    assert any(entry["event"] == "ai_budget.metering_failed" and entry["level"] == "error" for entry in json_logs)


def test_plat_f21_stream_is_metered() -> None:
    set_budget(10_000)
    llm = providers.get("llm")
    llm.script(
        "/v1/llm/stream",
        [
            {"event": "token", "text": "a"},
            {
                "event": "done",
                "output": "a",
                "model": "m",
                "prompt_id": "p",
                "prompt_version": "v1",
                "usage": {"input_tokens": 1000, "output_tokens": 2000},
            },
        ],
    )
    events = list(ai.stream("standard_chat", "p", "v1", user=None, input={}))
    assert events[-1].event == "done"
    assert ai_budget.current_period().spent_minor == 4


def test_plat_f21_price_table_validation(settings: SettingsWrapper) -> None:
    settings.AI_PRICE_TABLE = {"m": {"input_per_mtok_minor": 1}}
    with pytest.raises(ImproperlyConfigured, match="needs input_per_mtok_minor"):
        ai_budget.price_table()
    settings.AI_PRICE_TABLE = {"m": {"input_per_mtok_minor": -1, "output_per_mtok_minor": 1}}
    with pytest.raises(ImproperlyConfigured, match="0 or more"):
        ai_budget.price_table()
    assert [m.id for m in checks.ai_budget_configuration(None)] == ["crowdraise.E002"]
    del settings.AI_PRICE_TABLE
    settings.AI_PRICE_TABLE_JSON = "{not json"
    with pytest.raises(ImproperlyConfigured, match="not valid JSON"):
        ai_budget.price_table()
    settings.AI_PRICE_TABLE_JSON = json.dumps(PRICES)
    assert ai_budget.price_table()["m"] == (300, 1500)


def test_plat_f21_missing_task_registry_is_a_configuration_error(settings: SettingsWrapper, tmp_path: Path) -> None:
    settings.SCHEMAS_DIR = str(tmp_path / "nowhere")
    with pytest.raises(ImproperlyConfigured, match="task registry"):
        ai_budget.task_info("standard_chat")
    assert [m.id for m in checks.ai_budget_configuration(None)] == ["crowdraise.E003"]


def test_plat_f21_the_real_task_registry_loads(settings: SettingsWrapper) -> None:
    from django.conf import settings as django_settings

    settings.SCHEMAS_DIR = str(Path(django_settings.BASE_DIR).parent.parent / "packages" / "schemas")
    assert ai_budget.task_info("platform_echo") == ("standard", "chat")
