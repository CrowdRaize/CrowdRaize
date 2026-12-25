"""Test-only views for the error-envelope tests. Mounted with @pytest.mark.urls; never part of the real URLconf."""

import time
from typing import Any

from django.http import HttpRequest, HttpResponse
from django.urls import URLPattern, URLResolver, path
from rest_framework import generics, serializers
from rest_framework.exceptions import NotAuthenticated, Throttled
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from config.urls import urlpatterns as real_urlpatterns
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.tests.testapp.models import Note, Widget
from crowdraise.platform.throttling import (
    AIUserThrottle,
    AuthIPThrottle,
    PaymentUserThrottle,
    RefreshIPThrottle,
    UploadUserThrottle,
)


class EmailSerializer(serializers.Serializer[Any]):
    email = serializers.EmailField()


class ValidateView(APIView):
    permission_classes = (AllowAny,)

    def post(self, request: Request) -> Response:
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(serializer.validated_data)


class DomainErrorView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        raise DomainError("thing_locked", "Locked.", 409, {"a": 1})


class BoomView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        raise RuntimeError("boom")


class ThrottledView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        raise Throttled(wait=7)


class NotAuthenticatedView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        raise NotAuthenticated()


class NoteSerializer(serializers.ModelSerializer[Note]):
    class Meta:
        model = Note
        fields = ("id", "text", "created_at")


class NoteListView(generics.ListAPIView[Note]):
    """Paginated list using the default CursorPagination (PLAT-F04)."""

    permission_classes = (AllowAny,)

    serializer_class = NoteSerializer
    queryset = Note.objects.all()


class WidgetUpdateSerializer(serializers.Serializer[Any]):
    name = serializers.CharField(max_length=100)
    version = serializers.IntegerField(min_value=1)


class WidgetUpdateView(APIView):
    """Versioned write: the client sends the version it read (PLAT-F04)."""

    permission_classes = (AllowAny,)

    def patch(self, request: Request, widget_id: str) -> Response:
        data = WidgetUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        widget = Widget.objects.get(pk=widget_id)
        widget.name = data.validated_data["name"]
        widget.save_with_version(data.validated_data["version"], update_fields=["name"])
        return Response({"id": str(widget.id), "name": widget.name, "version": widget.version})


class ChargeCounter:
    """Counts view executions so tests can prove the side effect happened exactly N times."""

    count = 0
    delay = 0.0
    mode = "ok"  # ok | domain_error | boom


class ChargeView(APIView):
    permission_classes = (AllowAny,)

    @idempotent()
    def post(self, request: Request) -> Response:
        ChargeCounter.count += 1
        if ChargeCounter.delay:
            time.sleep(ChargeCounter.delay)
        if ChargeCounter.mode == "domain_error":
            raise DomainError("charge_declined", "Declined.", 400)
        if ChargeCounter.mode == "boom":
            raise RuntimeError("charge exploded")
        return Response(
            {"id": f"c{ChargeCounter.count}", "amount_minor": dict(request.data).get("amount_minor")},
            status=201,
            headers={"Location": f"/api/v1/test/charges/c{ChargeCounter.count}"},
        )


class OptionalChargeView(APIView):
    permission_classes = (AllowAny,)
    parser_classes = (JSONParser, MultiPartParser)

    @idempotent(required=False)
    def post(self, request: Request) -> Response:
        ChargeCounter.count += 1
        return Response({"n": ChargeCounter.count}, status=201)


class ProviderEchoView(APIView):
    """Calls the demo `echo` provider; a failing or unconfigured provider becomes its 503 envelope."""

    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        from crowdraise.platform import providers

        return Response(providers.get("echo").echo(text="hi"))


def _throttled_view(*classes: type) -> type[APIView]:
    class ThrottleTestView(APIView):
        permission_classes = (AllowAny,)
        throttle_classes = classes

        def get(self, request: Request) -> Response:
            return Response({"ok": True})

    return ThrottleTestView


class ThrottleDefaultView(APIView):
    """No `throttle_classes`: gets the project default (`GlobalUserThrottle`)."""

    permission_classes = (AllowAny,)

    def get(self, request: Request) -> Response:
        return Response({"ok": True})


def plain_boom(request: HttpRequest) -> HttpResponse:
    raise RuntimeError("plain boom")


urlpatterns: list[URLPattern | URLResolver] = [
    path("api/v1/test/validate", ValidateView.as_view()),
    path("api/v1/test/domain-error", DomainErrorView.as_view()),
    path("api/v1/test/boom", BoomView.as_view()),
    path("api/v1/test/throttled", ThrottledView.as_view()),
    path("api/v1/test/unauthenticated", NotAuthenticatedView.as_view()),
    path("api/v1/test/plain-boom", plain_boom),
    path("api/v1/test/charge", ChargeView.as_view()),
    path("api/v1/test/charge-optional", OptionalChargeView.as_view()),
    path("api/v1/test/notes", NoteListView.as_view()),
    path("api/v1/test/widgets/<uuid:widget_id>", WidgetUpdateView.as_view()),
    path("api/v1/test/provider-echo", ProviderEchoView.as_view()),
    path("api/v1/test/throttle/auth", _throttled_view(AuthIPThrottle).as_view()),
    path("api/v1/test/throttle/refresh", _throttled_view(RefreshIPThrottle).as_view()),
    path("api/v1/test/throttle/ai", _throttled_view(AIUserThrottle).as_view()),
    path("api/v1/test/throttle/upload", _throttled_view(UploadUserThrottle).as_view()),
    path("api/v1/test/throttle/payment", _throttled_view(PaymentUserThrottle).as_view()),
    path("api/v1/test/throttle/default", ThrottleDefaultView.as_view()),
    *real_urlpatterns,
]

handler404 = "crowdraise.platform.views.handler404"
handler500 = "crowdraise.platform.views.handler500"
