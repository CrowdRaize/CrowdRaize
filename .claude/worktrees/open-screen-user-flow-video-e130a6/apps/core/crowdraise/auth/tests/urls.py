"""URLconf for the access tests: the real routes plus a few probe views with the default and explicit permissions."""

from django.urls import URLPattern, URLResolver, path
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from config.urls import urlpatterns as real_urlpatterns
from crowdraise.auth.models import PERMISSION_AREAS
from crowdraise.auth.permissions import HasAdminPermission, HasRole, IsActiveUser, IsAdmin, IsSuperAdmin


class Probe(APIView):
    """Default permissions (`IsActiveUser`): gated."""

    def get(self, request: Request) -> Response:
        return Response({"ok": True})


class ExemptProbe(Probe):
    gate_exempt = True


class FounderProbe(Probe):
    permission_classes = (IsActiveUser, HasRole("founder", "investor"))


class AdminProbe(Probe):
    permission_classes = (IsActiveUser, IsAdmin)


class SuperProbe(Probe):
    permission_classes = (IsActiveUser, IsSuperAdmin)


def area_probe(area: str) -> type[Probe]:
    return type(f"AreaProbe_{area}", (Probe,), {"permission_classes": (IsActiveUser, HasAdminPermission(area))})


urlpatterns: list[URLPattern | URLResolver] = [
    *(path(f"api/v1/_area/{area}", area_probe(area).as_view()) for area in PERMISSION_AREAS),
    path("api/v1/_super-only", SuperProbe.as_view()),
    path("api/v1/_gate-check", Probe.as_view()),
    path("api/v1/_gate-exempt", ExemptProbe.as_view()),
    path("api/v1/auth/_prefix-check", Probe.as_view()),
    path("api/v1/_founder-only", FounderProbe.as_view()),
    path("api/v1/_admin-only", AdminProbe.as_view()),
    *real_urlpatterns,
]
