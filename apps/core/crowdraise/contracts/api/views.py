from typing import Any, cast
from uuid import UUID

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.permissions import HasAdminPermission, IsActiveUser, RequiresMfa
from crowdraise.contracts import selectors, services, termination
from crowdraise.contracts.api import serializers as s
from crowdraise.contracts.models import Contract, ContractTransition
from crowdraise.deals.models import Deal
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.pagination import CursorPagination


def _examples(*codes: str) -> list[OpenApiExample]:
    return [OpenApiExample(code, value=s.ERROR_EXAMPLES[code], response_only=True) for code in codes]


class ContractListCreateView(ListAPIView[Contract]):
    serializer_class = s.ContractSummarySerializer
    pagination_class = CursorPagination

    def get_permissions(self) -> list[BasePermission]:
        if self.request.method == "POST":
            return [IsActiveUser(), HasAdminPermission("contracts")(), RequiresMfa()]
        return [IsActiveUser()]

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "user": self.request.user}

    def get_queryset(self) -> QuerySet[Contract]:
        query = s.ContractQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        return selectors.list_for_user(
            cast("User", self.request.user),
            statuses=query.parse_statuses(self.request.query_params),
            founder_id=data.get("founder_id"),
            investor_id=data.get("investor_id"),
        )

    @extend_schema(
        operation_id="contracts_list",
        parameters=[OpenApiParameter("status", str, description="Repeated or comma-separated contract states.")],
        responses=s.ContractSummarySerializer(many=True),
        examples=_examples("forbidden_role"),
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="contracts_create",
        request=s.ContractCreateSerializer,
        responses={201: s.ContractDetailSerializer},
        examples=_examples(
            "contract_exists", "deal_not_agreed", "summary_invalid", "unsupported_currency", "not_found"
        ),
    )
    @idempotent()
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        body = s.ContractCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        deal = Deal.objects.filter(pk=cast("UUID", body.validated_data["deal_id"])).first()
        if deal is None:
            raise DomainError("not_found", "Not found.", 404)
        user = cast("User", request.user)
        contract = services.create_from_deal(deal, actor=user, reason=body.validated_data["reason"])
        contract = selectors.for_participant(user, contract.pk)
        return Response(s.ContractDetailSerializer(contract, context={"user": user}).data, status=201)


class ContractDetailView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="contracts_detail",
        responses=s.ContractDetailSerializer,
        examples=_examples("not_found"),
    )
    def get(self, request: Request, contract_id: str) -> Response:
        user = cast("User", request.user)
        contract = selectors.for_participant(user, contract_id)
        return Response(s.ContractDetailSerializer(contract, context={"user": user}).data)


class ContractHistoryView(ListAPIView[ContractTransition]):
    serializer_class = s.ContractTransitionSerializer
    permission_classes = [IsActiveUser]

    class _Pagination(CursorPagination):
        ordering = ("status_version",)

    pagination_class = _Pagination

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "user": self.request.user}

    def get_queryset(self) -> QuerySet[ContractTransition]:
        contract = selectors.for_participant(cast("User", self.request.user), self.kwargs["contract_id"])
        return ContractTransition.objects.filter(contract=contract).order_by("status_version")

    @extend_schema(
        operation_id="contracts_history",
        responses=s.ContractTransitionSerializer(many=True),
        examples=_examples("not_found"),
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class TerminateView(APIView):
    @extend_schema(
        request=s.TerminationInput,
        responses={200: s.ContractDetailSerializer, 201: s.TerminationSerializer, 409: dict},
        examples=[
            OpenApiExample(code, value=s._error(code, message), response_only=True, status_codes=["409"])
            for code, message in {
                "termination_request_exists": "A request is pending.",
                "contract_on_hold": "This contract is on hold.",
                "illegal_transition": "Mutual termination requires an active contract.",
            }.items()
        ],
    )
    @idempotent()
    def post(self, request: Request, contract_id: UUID) -> Response:
        user = cast(User, request.user)
        body = s.TerminationInput(data=request.data)
        body.is_valid(raise_exception=True)
        reason = body.validated_data["reason"]
        if user.role == Role.ADMIN:
            HasAdminPermission("contracts")().has_permission(request, self)
            RequiresMfa().has_permission(request, self)
            contract = termination.terminate_by_admin(contract_id, admin=user, reason=reason)
            return Response(s.ContractDetailSerializer(contract, context={"user": user}).data)
        if user.role not in (Role.FOUNDER, Role.INVESTOR):
            raise DomainError("forbidden_role", "You cannot terminate this contract.", 403)
        row = termination.request_termination(contract_id, user=user, reason=reason)
        return Response(s.TerminationSerializer(row, context={"contract": row.contract}).data, status=201)


class AgreeTerminationView(APIView):
    @extend_schema(
        request=None,
        responses={200: s.ContractDetailSerializer, 409: dict},
        examples=[
            OpenApiExample(code, value=s._error(code, message), response_only=True, status_codes=["409"])
            for code, message in {
                "cannot_agree_own_request": "The other party must agree.",
                "termination_request_closed": "The request is closed.",
                "termination_request_expired": "The request expired.",
                "contract_on_hold": "This contract is on hold.",
                "illegal_transition": "Mutual termination requires an active contract.",
            }.items()
        ],
    )
    @idempotent()
    def post(self, request: Request, contract_id: UUID, request_id: UUID) -> Response:
        user = cast(User, request.user)
        contract = termination.agree_termination(contract_id, request_id, user=user)
        return Response(s.ContractDetailSerializer(contract, context={"user": user}).data)
