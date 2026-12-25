"""PoC AI quotas, usage meter, and prepaid credit spender slot (POC-F11)."""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import redis
import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Sum
from django.utils import timezone

from crowdraise.accounts.models import User
from crowdraise.events import services as events
from crowdraise.notifications import services as notifications
from crowdraise.platform import settings as platform_settings
from crowdraise.platform.errors import DomainError
from crowdraise.poc.models import PocSite, PocUsage

logger = structlog.get_logger(__name__)

KIND_SPEC_GENERATION = "spec_generation"
KIND_AI_EDIT = "ai_edit"
VALID_KINDS = frozenset({KIND_SPEC_GENERATION, KIND_AI_EDIT})

CreditSpenderFn = Callable[..., Any]
CreditRefundFn = Callable[..., Any]

_credit_spender: CreditSpenderFn | None = None
_credit_refund: CreditRefundFn | None = None


def generations_per_day_limit() -> int:
    raw = os.environ.get("POC_GENERATIONS_PER_DAY", "5")
    try:
        return max(0, int(raw))
    except ValueError:
        return 5


def ai_edits_per_month_limit() -> int:
    raw = os.environ.get("POC_AI_EDITS_PER_MONTH", "20")
    try:
        return max(0, int(raw))
    except ValueError:
        return 20


def register_credit_spender(fn: CreditSpenderFn, refund: CreditRefundFn | None = None) -> None:
    """Register the marketplace prepaid credit spender (MKT-F06 slot)."""
    global _credit_spender, _credit_refund  # noqa: PLW0603
    if _credit_spender is not None:
        logger.warning("poc.credit_spender_replaced")
    _credit_spender = fn
    _credit_refund = refund


def clear_credit_spender() -> None:
    """Clear the registered credit spender (used by tests)."""
    global _credit_spender, _credit_refund  # noqa: PLW0603
    _credit_spender = None
    _credit_refund = None


def _charging_enabled() -> bool:
    return bool(platform_settings.get("CHARGING_ENABLED"))


def _day_period(now: datetime) -> tuple[str, datetime]:
    utc_now = now.astimezone(UTC)
    period = utc_now.strftime("%Y-%m-%d")
    next_midnight = datetime(utc_now.year, utc_now.month, utc_now.day, tzinfo=UTC) + timedelta(days=1)
    return period, next_midnight


def _month_period(now: datetime) -> tuple[str, datetime]:
    utc_now = now.astimezone(UTC)
    period = utc_now.strftime("%Y-%m")
    if utc_now.month == 12:
        next_month = datetime(utc_now.year + 1, 1, 1, tzinfo=UTC)
    else:
        next_month = datetime(utc_now.year, utc_now.month + 1, 1, tzinfo=UTC)
    return period, next_month


def _get_or_create_locked_usage(user_id: UUID, poc_id: UUID | None, period: str) -> PocUsage:
    """Fetch or create the `(user, poc, period)` row with `select_for_update`."""
    row = PocUsage.objects.select_for_update().filter(user_id=user_id, poc_id=poc_id, period=period).first()
    if row is not None:
        return row
    try:
        with transaction.atomic():
            PocUsage.objects.create(user_id=user_id, poc_id=poc_id, period=period)
    except IntegrityError:
        pass
    return PocUsage.objects.select_for_update().get(user_id=user_id, poc_id=poc_id, period=period)


def _record_quota_exceeded_once(
    user: User,
    poc: PocSite,
    kind: str,
    period: str,
    resets_at: datetime,
) -> None:
    """Emit `poc.quota_exceeded` and notify at most once per (user, kind, period) in a committed tx."""
    dedupe_key = f"poc-quota:{user.id}:{kind}:{period}"
    should_emit = True
    try:
        rclient = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
        ttl = max(60, int((resets_at - timezone.now()).total_seconds()) + 60)
        should_emit = bool(rclient.set(f"poc:qnotified:{dedupe_key}", "1", nx=True, ex=ttl))
    except Exception:
        should_emit = True

    if not should_emit:
        return

    with transaction.atomic():
        events.emit(
            "poc.quota_exceeded",
            {"user_id": str(user.id), "poc_id": poc.poc_id, "kind": kind},
        )
        notifications.notify(
            user.id,
            "poc.quota_exceeded",
            body=f"You have reached your PoC allowance. It resets on {resets_at.strftime('%Y-%m-%d')}.",
            path=f"/startups/{poc.startup_id}/poc",
            dedupe_key=dedupe_key,
        )


@dataclass
class Reservation:
    """Quota reservation returned by `check_and_consume`; supports idempotent `refund()`."""

    kind: str
    usage_row_id: UUID | None = None
    charged_credit: bool = False
    actor: User | None = None
    poc_id: UUID | None = None
    _refunded: bool = False

    def refund(self) -> None:
        """Undo the counter increment (or credit spend) once, when no real AI call occurred."""
        if self._refunded or self.usage_row_id is None:
            return
        self._refunded = True
        with transaction.atomic():
            if self.charged_credit:
                PocUsage.objects.filter(pk=self.usage_row_id, credits_spent__gt=0).update(
                    credits_spent=F("credits_spent") - 1
                )
            elif self.kind == KIND_SPEC_GENERATION:
                PocUsage.objects.filter(pk=self.usage_row_id, spec_generations__gt=0).update(
                    spec_generations=F("spec_generations") - 1
                )
            elif self.kind == KIND_AI_EDIT:
                PocUsage.objects.filter(pk=self.usage_row_id, ai_edits__gt=0).update(ai_edits=F("ai_edits") - 1)
        if self.charged_credit and _credit_refund is not None and self.actor is not None:
            spender_kind = "poc_spec_generation" if self.kind == KIND_SPEC_GENERATION else "poc_ai_edit"
            _credit_refund(self.actor, kind=spender_kind, ref=self.poc_id)


def check_and_consume(user: User, poc: PocSite, kind: str) -> Reservation:
    """Atomically check and consume one unit of PoC AI quota (or spend 1 credit when enabled)."""
    if kind not in VALID_KINDS:
        raise ValueError(f"Unknown PoC quota kind: {kind!r}")

    now = timezone.now()
    if kind == KIND_SPEC_GENERATION:
        period, resets_at = _day_period(now)
        limit = generations_per_day_limit()
        row_user_id = user.id
        row_poc_id: UUID | None = None
        counter_field = "spec_generations"
        spender_kind = "poc_spec_generation"
        window_label = "daily"
        action_label = "spec generations"
    else:
        period, resets_at = _month_period(now)
        limit = ai_edits_per_month_limit()
        row_user_id = poc.startup.owner_id
        row_poc_id = poc.id
        counter_field = "ai_edits"
        spender_kind = "poc_ai_edit"
        window_label = "monthly"
        action_label = "AI edits"

    exceeded_used: int | None = None
    with transaction.atomic():
        row = _get_or_create_locked_usage(row_user_id, row_poc_id, period)
        used = int(getattr(row, counter_field))
        if used < limit:
            PocUsage.objects.filter(pk=row.pk).update(**{counter_field: F(counter_field) + 1})
            return Reservation(
                kind=kind,
                usage_row_id=row.pk,
                charged_credit=False,
                actor=user,
                poc_id=poc.id,
            )

        if _charging_enabled() and _credit_spender is not None:
            _credit_spender(user, kind=spender_kind, ref=poc.id)
            PocUsage.objects.filter(pk=row.pk).update(credits_spent=F("credits_spent") + 1)
            return Reservation(
                kind=kind,
                usage_row_id=row.pk,
                charged_credit=True,
                actor=user,
                poc_id=poc.id,
            )

        exceeded_used = used

    # Outside the rolled-back / exited lock transaction, record the notification once and raise 429.
    _record_quota_exceeded_once(user, poc, kind, period, resets_at)
    retry_after = max(1, math.ceil((resets_at - timezone.now()).total_seconds()))
    raise DomainError(
        "poc_quota_exceeded",
        f"You have used your free {window_label} allowance for {action_label}.",
        429,
        {
            "kind": kind,
            "limit": limit,
            "used": exceeded_used,
            "resets_at": resets_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "retry_after": retry_after,
        },
    )


def usage(user: User, poc: PocSite) -> dict[str, Any]:
    """Return current usage meter for `GET /api/v1/startups/{id}/poc`."""
    now = timezone.now()
    day_period, day_resets = _day_period(now)
    month_period, month_resets = _month_period(now)

    gen_row = PocUsage.objects.filter(user_id=user.id, poc__isnull=True, period=day_period).first()
    edit_row = PocUsage.objects.filter(user_id=poc.startup.owner_id, poc_id=poc.id, period=month_period).first()

    credits_poc = (
        PocUsage.objects.filter(poc_id=poc.id, period=month_period).aggregate(total=Sum("credits_spent"))["total"] or 0
    )
    credits_user_gen = (
        PocUsage.objects.filter(user_id=user.id, poc__isnull=True, period__startswith=month_period).aggregate(
            total=Sum("credits_spent")
        )["total"]
        or 0
    )

    charging = _charging_enabled()
    return {
        "spec_generations": {
            "used": int(gen_row.spec_generations) if gen_row else 0,
            "limit": generations_per_day_limit(),
            "resets_at": day_resets.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "ai_edits": {
            "used": int(edit_row.ai_edits) if edit_row else 0,
            "limit": ai_edits_per_month_limit(),
            "resets_at": month_resets.strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "credits_spent_this_month": int(credits_poc) + int(credits_user_gen),
        "charging_enabled": charging,
        "credits_available": charging and (_credit_spender is not None),
    }
