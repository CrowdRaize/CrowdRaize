"""Daily limits of the legal module. A day starts at midnight UTC."""

from datetime import UTC, datetime, time, timedelta

from django.utils import timezone

from crowdraise.platform.errors import DomainError


def day_start() -> datetime:
    return datetime.combine(timezone.now().astimezone(UTC).date(), time.min, UTC)


def require_below(count: int, limit: int, message: str) -> None:
    if count < limit:
        return
    reset = day_start() + timedelta(days=1)
    raise DomainError(
        "rate_limited",
        message,
        429,
        {
            "limit": limit,
            "reset_at": reset.isoformat().replace("+00:00", "Z"),
            "retry_after": max(1, int((reset - timezone.now()).total_seconds())),
        },
    )
