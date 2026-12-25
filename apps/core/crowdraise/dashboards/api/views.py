from typing import cast

from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.dashboards import cache, services
from crowdraise.dashboards.api import serializers as s
from crowdraise.platform.throttling import GlobalUserThrottle


class FounderDashboardView(APIView):
    permission_classes = [IsActiveUser, HasRole("founder")]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(operation_id="dashboards_founder", responses=s.FounderDashboardSerializer)
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        return Response(cache.get_or_build("founder", user.pk, lambda: services.build_founder_dashboard(user)))


class InvestorDashboardView(APIView):
    permission_classes = [IsActiveUser, HasRole("investor")]
    throttle_classes = [GlobalUserThrottle]

    @extend_schema(operation_id="dashboards_investor", responses=s.InvestorDashboardSerializer)
    def get(self, request: Request) -> Response:
        user = cast("User", request.user)
        return Response(cache.get_or_build("investor", user.pk, lambda: services.build_investor_dashboard(user)))
