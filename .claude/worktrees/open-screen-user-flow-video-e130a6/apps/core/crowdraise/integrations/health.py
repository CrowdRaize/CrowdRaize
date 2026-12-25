"""The rule-based Jira health indicator (DASH-F05 rule 6). No model, no advice."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from crowdraise.integrations import constants as c

LEVELS = ("on_track", "at_risk", "off_track")
UNKNOWN_AFTER = timedelta(hours=24)


def _dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def indicator(metrics: dict[str, Any] | None, fetched_at: datetime | None, now: datetime) -> str:
    if not metrics or fetched_at is None or now - fetched_at > UNKNOWN_AFTER:
        return "unknown"
    completion = metrics.get("sprint_completion_pct")
    start, end = _dt(metrics.get("sprint_start")), _dt(metrics.get("sprint_end"))
    if completion is None or start is None or end is None or end <= start:
        return "unknown"
    ratio = Decimal((now - start).total_seconds()) / Decimal((end - start).total_seconds()) * 100
    elapsed = min(Decimal(100), max(Decimal(0), ratio))
    delta = Decimal(str(completion)) - elapsed
    level = 0 if delta >= -10 else 1 if delta >= -25 else 2
    velocity: Sequence[dict[str, Any]] = metrics.get("velocity") or []
    if len(velocity) >= 4:
        latest = Decimal(str(velocity[-1]["points"]))
        mean = sum((Decimal(str(v["points"])) for v in velocity[-4:-1]), Decimal(0)) / 3
        if mean > 0 and latest < mean * Decimal("0.70"):
            level = min(2, level + 1)
    return LEVELS[level]


def indicator_for_startups(startup_ids: Sequence[UUID]) -> dict[UUID, str]:
    """One query for the newest Jira snapshot of each startup, joined to its integration."""
    from django.utils import timezone

    from crowdraise.integrations.models import ProgressSnapshot

    now = timezone.now()
    rows = (
        ProgressSnapshot.objects.filter(startup_id__in=startup_ids, provider=c.JIRA)
        .select_related("integration")
        .order_by("startup_id", "-fetched_at")
        .distinct("startup_id")
    )
    out = {sid: "unknown" for sid in startup_ids}
    for row in rows:
        if row.integration.status != c.REVOKED:
            out[row.startup_id] = indicator(row.metrics, row.fetched_at, now)
    return out
