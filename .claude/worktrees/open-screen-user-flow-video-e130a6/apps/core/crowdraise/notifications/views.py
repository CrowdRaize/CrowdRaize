from typing import Any, cast

from django.db.models import QuerySet
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.generics import ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.notifications import serializers as s
from crowdraise.notifications.catalog import CATALOG, CHANNELS
from crowdraise.notifications.models import Notification, NotificationPreference
from crowdraise.platform import rt
from crowdraise.platform.errors import DomainError
from crowdraise.platform.pagination import CursorPagination


class GateExemptMixin:
    """Reachable by users who are not active yet (AUTH-F04 honours this attribute)."""

    gate_exempt = True


class NotificationListView(GateExemptMixin, ListAPIView[Notification]):
    serializer_class = s.NotificationSerializer
    pagination_class = CursorPagination

    def get_queryset(self) -> QuerySet[Notification]:
        queryset = Notification.objects.filter(user=cast("User", self.request.user))
        unread = self.request.query_params.get("unread")
        if unread == "true":
            queryset = queryset.filter(read_at__isnull=True)
        elif unread == "false":
            queryset = queryset.filter(read_at__isnull=False)
        elif unread is not None:
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {"unread": ["Must be true or false."]}}
            )
        return queryset

    @extend_schema(
        parameters=[OpenApiParameter("unread", bool, description="Only unread (true) or only read (false)")],
        operation_id="notifications_list",
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class UnreadCountView(GateExemptMixin, APIView):
    @extend_schema(responses=s.UnreadCountSerializer, operation_id="notifications_unread_count")
    def get(self, request: Request) -> Response:
        unread = Notification.objects.filter(user=cast("User", request.user), read_at__isnull=True)
        return Response({"count": unread.count()})


class MarkReadView(GateExemptMixin, APIView):
    @extend_schema(request=None, responses=s.NotificationSerializer, operation_id="notifications_read")
    def post(self, request: Request, notification_id: str) -> Response:
        notification = Notification.objects.filter(pk=notification_id, user=cast("User", request.user)).first()
        if notification is None:
            raise NotFound()
        if notification.read_at is None:
            notification.read_at = timezone.now()
            notification.save(update_fields=["read_at", "updated_at"])
            # Read-sync for other tabs and devices; published after commit, only when this call changed `read_at`.
            rt.publish(f"user:{notification.user_id}", "notification.read", {"id": str(notification.pk)})
        return Response(s.NotificationSerializer(notification).data)


class ReadAllView(GateExemptMixin, APIView):
    @extend_schema(request=None, responses=s.ReadAllSerializer, operation_id="notifications_read_all")
    def post(self, request: Request) -> Response:
        unread = Notification.objects.filter(user=cast("User", request.user), read_at__isnull=True)
        updated = unread.update(read_at=timezone.now())
        if updated:
            rt.publish(f"user:{request.user.pk}", "notification.read_all", {"updated": updated})
        return Response({"updated": updated})


def _preferences_body(user: User) -> dict[str, Any]:
    stored = {p.event_type: p for p in NotificationPreference.objects.filter(user=user)}
    items = []
    for event_type, spec in sorted(CATALOG.items()):
        row = stored.get(event_type)
        flags = {c: c in spec.channels and (spec.mandatory or row is None or bool(getattr(row, c))) for c in CHANNELS}
        items.append(
            {
                "event_type": event_type,
                "title": spec.title,
                "category": spec.category,
                "category_title": spec.category_title,
                "channels": [c for c in CHANNELS if c in spec.channels],
                "mandatory": spec.mandatory,
                **flags,
            }
        )
    return {"preferences": items}


class PreferencesView(GateExemptMixin, APIView):
    @extend_schema(responses=s.PreferencesResponseSerializer, operation_id="notifications_preferences_get")
    def get(self, request: Request) -> Response:
        return Response(_preferences_body(cast("User", request.user)))

    @extend_schema(
        request=s.PreferencesRequestSerializer,
        responses=s.PreferencesResponseSerializer,
        operation_id="notifications_preferences_put",
    )
    def put(self, request: Request) -> Response:
        data = s.PreferencesRequestSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        items = data.validated_data["preferences"]
        locked = sorted(
            {
                i["event_type"]
                for i in items
                if CATALOG[i["event_type"]].mandatory and not all(i[c] for c in CATALOG[i["event_type"]].channels)
            }
        )
        if locked:
            raise DomainError(
                "preference_locked", "Mandatory notifications cannot be turned off.", 400, {"event_types": locked}
            )
        user = cast("User", request.user)
        for item in items:
            if CATALOG[item["event_type"]].mandatory:
                continue  # nothing to store: mandatory events ignore preferences
            NotificationPreference.objects.update_or_create(
                user=user,
                event_type=item["event_type"],
                defaults={c: item[c] for c in CHANNELS},
            )
        return Response(_preferences_body(user))
