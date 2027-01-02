"""`notify()` and the delivery machinery (PLAT-F16)."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.template.loader import render_to_string

from crowdraise import events
from crowdraise.accounts.models import User, UserStatus
from crowdraise.audit.pii import assert_no_pii
from crowdraise.notifications.catalog import CATALOG, EMAIL, IN_APP, PUSH, EventSpec
from crowdraise.notifications.links import to_app_link
from crowdraise.notifications.models import Notification, NotificationDelivery, NotificationPreference
from crowdraise.notifications.providers_push import UNREGISTERED
from crowdraise.platform import providers, rt
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

REQUESTED = "notification.requested"
MAX_BODY = 1000
MAX_DEDUPE_KEY = 150
MAX_ATTEMPTS = 3
RETRY_COUNTDOWNS = (60, 300)  # after attempt 1 and attempt 2; attempt 3 failing marks the delivery failed

PushTargets = Callable[[UUID], list[str]]
OnUnregistered = Callable[[list[str]], None]
_push_targets: list[tuple[PushTargets, OnUnregistered | None]] = []


def register_push_targets(fn: PushTargets, *, on_unregistered: OnUnregistered | None = None) -> None:
    """`fn` returns a user's device tokens; `on_unregistered` gets the ones that the provider says are dead."""
    _push_targets.append((fn, on_unregistered))


def clear_push_targets() -> None:
    _push_targets.clear()


class DeliveryRetry(Exception):  # noqa: N818 - control flow for the Celery task
    def __init__(self, countdown: int) -> None:
        super().__init__(countdown)
        self.countdown = countdown


def notify(
    user_id: UUID, event_type: str, *, body: str, payload: dict[str, Any] | None = None, path: str = "", dedupe_key: str
) -> None:
    """Tell a user about something. Must run inside a transaction; delivery happens after it commits."""
    if event_type not in CATALOG:
        raise ValueError(f"unknown notification type {event_type!r}")
    if not body or len(body) > MAX_BODY:
        raise ValueError(f"notification body must be 1 to {MAX_BODY} characters")
    if not dedupe_key or len(dedupe_key) > MAX_DEDUPE_KEY:
        raise ValueError(f"dedupe_key must be 1 to {MAX_DEDUPE_KEY} characters")
    if len(path) > 300:
        raise ValueError("path is longer than 300 characters")
    assert_no_pii(payload or {})
    events.emit(
        REQUESTED,
        {
            "user_id": str(user_id),
            "event_type": event_type,
            "body": body,
            "payload": payload or {},
            "path": path,
            "dedupe_key": dedupe_key,
        },
        dedupe_key=f"notif:{user_id}:{dedupe_key}",
    )


def effective_channels(user: User, event_type: str) -> frozenset[str]:
    """Catalogue channels ∩ preferences. Mandatory events ignore preferences; deactivated users get nothing."""
    spec = CATALOG[event_type]
    if user.status == UserStatus.DEACTIVATED:
        return frozenset()
    if spec.mandatory:
        return spec.channels
    if user.status == UserStatus.SUSPENDED:
        return frozenset()  # suspended users still get mandatory notifications only
    preference = NotificationPreference.objects.filter(user=user, event_type=event_type).first()
    if preference is None:
        return spec.channels
    return frozenset(c for c in spec.channels if getattr(preference, c))


def fan_out(data: dict[str, Any]) -> list[str]:
    """Create the in-app row and the delivery rows for one request. Returns the delivery ids to schedule."""
    user = User.objects.filter(pk=data["user_id"]).first()
    if user is None:
        return []
    event_type, key = data["event_type"], data["dedupe_key"]
    spec = CATALOG[event_type]
    channels = effective_channels(user, event_type)
    scheduled: list[str] = []
    if IN_APP in channels:
        _create_in_app(user, event_type, spec, data)
    for channel in (EMAIL, PUSH):
        if channel not in channels:
            continue
        delivery, created = NotificationDelivery.objects.get_or_create(
            user=user,
            channel=channel,
            dedupe_key=key,
            defaults={
                "type": event_type,
                "title": spec.title,
                "body": data["body"],
                "path": data["path"],
                "payload": data["payload"],
            },
        )
        if created:
            scheduled.append(str(delivery.pk))
    return scheduled


def _create_in_app(user: User, event_type: str, spec: EventSpec, data: dict[str, Any]) -> None:
    try:
        with transaction.atomic():
            notification = Notification.objects.create(
                user=user,
                type=event_type,
                title=spec.title,
                body=data["body"],
                payload=data["payload"],
                path=data["path"],
                dedupe_key=data["dedupe_key"],
            )
    except IntegrityError:
        return  # already created by an earlier run of this request
    rt.publish(
        f"user:{user.pk}",
        "notification.created",
        {
            "id": str(notification.pk),
            "type": notification.type,
            "payload": notification.payload,
            "title": notification.title,
            "body": notification.body,
            "path": notification.path,
            "created_at": notification.created_at.isoformat(),
        },
    )


def _email_context(delivery: NotificationDelivery) -> dict[str, Any]:
    base = str(settings.FRONTEND_BASE_URL).rstrip("/")
    return {
        "product_name": settings.PRODUCT_NAME,
        "title": delivery.title,
        "body": delivery.body,
        "link": f"{base}{delivery.path}" if delivery.path else "",
        "mandatory": CATALOG[delivery.type].mandatory,
    }


def render_email(delivery: NotificationDelivery) -> tuple[str, str]:
    context = _email_context(delivery)
    return (
        render_to_string("notifications/email.txt", context).strip(),
        render_to_string("notifications/email.html", context),
    )


def _push(delivery: NotificationDelivery) -> list[str]:
    """Send to the user's devices. Returns the ids of the messages that were accepted."""
    targets = [(fn(delivery.user_id), forget) for fn, forget in _push_targets]
    tokens = [token for group, _ in targets for token in group]
    if not tokens:
        return []
    data = {
        "path": delivery.path,
        "type": delivery.type,
        "link": to_app_link(delivery.path, delivery.type, delivery.payload),
    }
    # The app marks it as read when it is opened from the push. There is none when the user turned the list off.
    shown = Notification.objects.filter(user_id=delivery.user_id, dedupe_key=delivery.dedupe_key).first()
    if shown is not None:
        data["notification_id"] = str(shown.pk)
    results = providers.get("push").send(tokens, delivery.title, delivery.body, data)
    dead = {r.token for r in results if r.error == UNREGISTERED}
    for group, forget in targets:
        if forget and (gone := [token for token in group if token in dead]):
            forget(gone)
    return [r.message_id for r in results if r.message_id is not None]


def deliver(delivery_id: str, *, retries_so_far: int) -> None:
    """Send one delivery. Raises `DeliveryRetry` when it should be tried again later."""
    retry_in: int | None = None
    cause: Exception | None = None
    with transaction.atomic():
        delivery = (
            NotificationDelivery.objects.select_for_update()
            .select_related("user")
            .filter(pk=delivery_id, status=NotificationDelivery.Status.PENDING)
            .first()
        )
        if delivery is None:
            return  # never retried after sent / skipped / failed
        delivery.attempts += 1
        try:
            if delivery.channel == EMAIL:
                text, html = render_email(delivery)
                ref = providers.get("email").send(delivery.user.email, delivery.title, text, html)
            else:
                sent = _push(delivery)
                if not sent:
                    delivery.status = NotificationDelivery.Status.SKIPPED
                    delivery.save(update_fields=["status", "attempts", "updated_at"])
                    return
                ref = ",".join(sent)
        except (ProviderError, ProviderUnavailable) as exc:
            delivery.last_error = f"{type(exc).__name__}: {exc}"[:500]
            if retries_so_far < len(RETRY_COUNTDOWNS):
                delivery.save(update_fields=["attempts", "last_error", "updated_at"])
                retry_in, cause = RETRY_COUNTDOWNS[retries_so_far], exc
            else:
                delivery.status = NotificationDelivery.Status.FAILED
                delivery.save(update_fields=["status", "attempts", "last_error", "updated_at"])
                logger.error(
                    "notifications.delivery_failed",
                    delivery_id=str(delivery.pk),
                    channel=delivery.channel,
                    type=delivery.type,
                )
            if retry_in is None:
                return
        else:
            delivery.status, delivery.provider_ref, delivery.last_error = (
                NotificationDelivery.Status.SENT,
                ref[:255],
                "",
            )
            delivery.save(update_fields=["status", "provider_ref", "last_error", "attempts", "updated_at"])
            return
    raise DeliveryRetry(retry_in) from cause  # outside the transaction, so the attempt count is kept
