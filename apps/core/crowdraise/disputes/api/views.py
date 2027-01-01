from typing import Any, cast
from uuid import UUID

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import serializers as s
from rest_framework.generics import ListAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.contracts import selectors
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.pagination import CursorPagination

from .. import permissions, services
from ..models import KINDS, OUTCOMES, SUBJECTS, Dispute


class WithdrawalInput(s.Serializer[Any]):
    reason = s.CharField(min_length=20, max_length=2000)
    evidence = s.ListField(child=s.UUIDField(), max_length=10, required=False)


class RaiseInput(WithdrawalInput):
    subject_type = s.ChoiceField(choices=SUBJECTS)
    subject_id = s.UUIDField()
    kind = s.ChoiceField(choices=KINDS, required=False)
    requested_outcome = s.ChoiceField(choices=OUTCOMES, required=False, allow_null=True)

    def validate_kind(self, value: str) -> str:
        if value == "cooling_off_cancellation":
            raise s.ValidationError("Use the withdraw endpoint.")
        return value


class ParticipantDispute(s.ModelSerializer[Dispute]):
    class Meta:
        model = Dispute
        fields = (
            "id",
            "subject_type",
            "subject_id",
            "contract_id",
            "kind",
            "status",
            "raised_by_id",
            "other_party_id",
            "requested_outcome",
            "reason",
            "evidence",
            "response",
            "response_evidence",
            "response_due_at",
            "decision_due_at",
            "frozen_amount_minor",
            "currency",
            "outcome",
            "outcome_amounts",
            "new_due_at",
            "resolution_reason",
            "resolved_at",
            "created_at",
        )


def error(status: int, *codes: str) -> OpenApiResponse:
    return OpenApiResponse(
        response=dict,
        description=", ".join(codes),
        examples=[
            OpenApiExample(
                code,
                value={
                    "error": {"code": code, "message": code.replace("_", " "), "details": {}, "request_id": "example"}
                },
                response_only=True,
                status_codes=[str(status)],
            )
            for code in codes
        ],
    )


responses = {
    201: ParticipantDispute,
    400: error(400, "validation_error", "idempotency_key_required"),
    403: error(403, "forbidden_role"),
    404: error(404, "not_found"),
    409: error(409, "illegal_transition", "dispute_already_open", "file_not_ready"),
    422: error(422, "dispute_window_closed", "subject_type_unavailable"),
}
reason = "Please review the agreed payment terms."


class Raise(APIView):
    @extend_schema(
        operation_id="disputes_raise",
        request=RaiseInput,
        responses=responses,
        examples=[
            OpenApiExample(
                "Contract dispute",
                value={
                    "subject_type": "contract",
                    "subject_id": "c0100000-0000-4000-8000-000000000001",
                    "reason": reason,
                },
                request_only=True,
            )
        ],
    )
    @idempotent()
    def post(self, request: Request) -> Response:
        user = cast(User, request.user)
        # Anybody can buy an agent, so anybody can dispute a purchase (MKT-A30); the subject checks who the buyer is.
        about_purchase = isinstance(request.data, dict) and request.data.get("subject_type") == "purchase"
        if user.role not in (Role.FOUNDER, Role.INVESTOR) and not about_purchase:
            raise DomainError("forbidden_role", "Only parties may raise disputes.", 403)
        body = RaiseInput(data=request.data)
        body.is_valid(raise_exception=True)
        d = services.raise_(raised_by=user, **body.validated_data)
        return Response(ParticipantDispute(d).data, status=201)


class Withdraw(APIView):
    @extend_schema(
        operation_id="contracts_withdraw",
        request=WithdrawalInput,
        responses=responses,
        examples=[OpenApiExample("Withdrawal", value={"reason": reason}, request_only=True)],
    )
    @idempotent()
    def post(self, request: Request, pk: UUID) -> Response:
        body = WithdrawalInput(data=request.data)
        body.is_valid(raise_exception=True)
        d = services.withdraw(pk, cast(User, request.user), **body.validated_data)
        return Response(ParticipantDispute(d).data, status=201)


class Detail(APIView):
    @extend_schema(operation_id="disputes_detail", responses={200: ParticipantDispute, 404: error(404, "not_found")})
    def get(self, request: Request, pk: UUID) -> Response:
        user = cast(User, request.user)
        rows = Dispute.objects.filter(pk=pk)
        if not selectors.admin_areas(user):
            rows = rows.filter(permissions.party(user))
        d = rows.first()
        if d is None:
            raise services.missing()
        return Response(ParticipantDispute(d).data)


class History(ListAPIView[Dispute]):
    serializer_class = ParticipantDispute
    pagination_class = CursorPagination

    @extend_schema(
        operation_id="contracts_disputes_list",
        responses={200: ParticipantDispute(many=True), 404: error(404, "not_found")},
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    def get_queryset(self) -> QuerySet[Dispute]:
        user = cast(User, self.request.user)
        contract = selectors.for_participant(user, self.kwargs["pk"])
        rows = Dispute.objects.filter(contract=contract)
        return rows if selectors.admin_areas(user) else rows.filter(permissions.party(user))
