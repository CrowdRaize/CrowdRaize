"""System check: stored platform settings that no longer pass today's validation (PLAT-F20)."""

from typing import Any

from django.core import checks
from django.db import DatabaseError

from crowdraise.platform.settings_registry import REGISTRY, InvalidValue


@checks.register("crowdraise", databases=["default"])
def stored_settings_are_valid(app_configs: Any, databases: Any = None, **kwargs: Any) -> list[checks.CheckMessage]:
    """Runs with `manage.py check --database default` (and `migrate`); skipped when the table does not exist yet."""
    if not databases or "default" not in databases:
        return []
    from crowdraise.platform.models import PlatformSetting

    try:
        rows = list(PlatformSetting.objects.all())
    except DatabaseError:
        return []
    messages: list[checks.CheckMessage] = []
    for row in rows:
        definition = REGISTRY.get(row.key)
        if definition is None:
            messages.append(checks.Warning(f"Stored setting {row.key!r} is not a known key.", id="crowdraise.W002"))
            continue
        try:
            definition.normalize(row.value)
        except InvalidValue as exc:
            messages.append(checks.Warning(f"Stored setting {row.key!r} fails validation: {exc}", id="crowdraise.W001"))
    return messages


@checks.register("crowdraise")
def ai_budget_configuration(app_configs: Any, **kwargs: Any) -> list[checks.CheckMessage]:
    """The AI price table and the task registry must load; an empty price table means spend is not metered."""
    from django.core.exceptions import ImproperlyConfigured

    from crowdraise.platform import ai_budget

    messages: list[checks.CheckMessage] = []
    try:
        if not ai_budget.price_table():
            messages.append(
                checks.Warning(
                    "AI_PRICE_TABLE is empty: AI calls are metered at 0 until prices are set.", id="crowdraise.W003"
                )
            )
    except ImproperlyConfigured as exc:
        messages.append(checks.Error(str(exc), id="crowdraise.E002"))
    try:
        ai_budget.task_info("")
    except ImproperlyConfigured as exc:
        messages.append(checks.Error(str(exc), id="crowdraise.E003"))
    return messages


@checks.register("crowdraise", databases=["default"])
def ai_budget_currency(app_configs: Any, databases: Any = None, **kwargs: Any) -> list[checks.CheckMessage]:
    """A stored `AI_MONTHLY_BUDGET` must be in the AI price currency (`check --database default`)."""
    if not databases or "default" not in databases:
        return []
    from crowdraise.platform import ai_budget
    from crowdraise.platform import settings as platform_settings

    try:
        budget = platform_settings.get(ai_budget.BUDGET_KEY)
    except DatabaseError:
        return []
    if budget is not None and budget["currency"] != ai_budget.price_currency():
        return [
            checks.Error(
                f"AI_MONTHLY_BUDGET is in {budget['currency']} but AI_PRICE_CURRENCY is {ai_budget.price_currency()}.",
                id="crowdraise.E001",
            )
        ]
    return []
