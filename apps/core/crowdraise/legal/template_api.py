"""Endpoints of the contract template library (LEGAL-F02)."""

from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.auth.permissions import HasRole, IsActiveUser, IsSuperAdmin, RequiresMfa
from crowdraise.contracts.constants import INSTRUMENT_LABELS
from crowdraise.legal import templates
from crowdraise.legal.models import ContractTemplate
from crowdraise.legal.template_spec import CLAUSE_KINDS
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.pagination import CursorPagination

ADMIN = [IsActiveUser, IsSuperAdmin, RequiresMfa]


class TemplateClauseInput(serializers.Serializer[Any]):
    number = serializers.CharField(max_length=4)
    heading = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=list(CLAUSE_KINDS))
    body = serializers.CharField(max_length=8000)
    free_text_keys = serializers.ListField(child=serializers.CharField(max_length=45), required=False, max_length=10)
    free_text_hints = serializers.DictField(child=serializers.CharField(max_length=200), required=False)


class TemplateChangesInput(serializers.Serializer[Any]):
    title = serializers.CharField(max_length=120, required=False)
    clauses = serializers.ListField(child=TemplateClauseInput(), min_length=1, max_length=60, required=False)
    required_terms = serializers.ListField(child=serializers.CharField(max_length=40), max_length=40, required=False)
    governing_law = serializers.CharField(max_length=60, required=False)


class TemplateCreateInput(TemplateChangesInput):
    key = serializers.RegexField(r"^[a-z][a-z0-9_]{2,59}$")
    title = serializers.CharField(max_length=120)
    instrument = serializers.ChoiceField(choices=list(INSTRUMENT_LABELS))
    clauses = serializers.ListField(child=TemplateClauseInput(), min_length=1, max_length=60)
    required_terms = serializers.ListField(child=serializers.CharField(max_length=40), max_length=40)


class NewVersionInput(serializers.Serializer[Any]):
    changes = TemplateChangesInput(required=False)


class TemplateApproveInput(serializers.Serializer[Any]):
    counsel_name = serializers.CharField(max_length=120)
    counsel_firm = serializers.CharField(max_length=120)
    approved_at = serializers.DateField()
    approval_document_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=10, max_length=500)


class TemplateRowSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    key = serializers.CharField()
    version = serializers.IntegerField()
    title = serializers.CharField()
    instrument = serializers.CharField()
    status = serializers.CharField()
    counsel_name = serializers.CharField()
    counsel_firm = serializers.CharField()
    approved_at = serializers.DateField(allow_null=True)
    problems_count = serializers.SerializerMethodField()

    def get_problems_count(self, row: ContractTemplate) -> int:
        return len(templates.problems(row))


class TemplateDetailSerializer(TemplateRowSerializer):
    clauses = serializers.JSONField()
    body = serializers.CharField()
    required_terms = serializers.JSONField()
    governing_law = serializers.CharField()
    text_hash = serializers.CharField()
    problems = serializers.SerializerMethodField()

    def get_problems(self, row: ContractTemplate) -> list[dict[str, Any]]:
        return templates.problems(row)


class PublicTemplateSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    key = serializers.CharField()
    title = serializers.CharField()
    instrument = serializers.CharField()
    version = serializers.IntegerField()
    counsel_firm = serializers.CharField()
    approved_at = serializers.DateField()


def _valid(serializer: serializers.Serializer[Any]) -> dict[str, Any]:
    serializer.is_valid(raise_exception=True)
    return cast("dict[str, Any]", serializer.validated_data)


def _user(request: Request) -> User:
    return cast("User", request.user)


class AdminTemplatesView(APIView):
    permission_classes = ADMIN

    @extend_schema(
        operation_id="admin_contract_templates_list",
        parameters=[
            OpenApiParameter("status", enum=ContractTemplate.Status.values),
            OpenApiParameter("instrument", enum=list(INSTRUMENT_LABELS)),
        ],
        responses={200: TemplateRowSerializer(many=True)},
    )
    def get(self, request: Request) -> Response:
        rows = ContractTemplate.objects.all()
        for name in ("status", "instrument"):
            if request.query_params.get(name):
                rows = rows.filter(**{name: request.query_params[name]})
        paginator = CursorPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(TemplateRowSerializer(page, many=True).data)

    @extend_schema(
        operation_id="admin_contract_templates_create",
        request=TemplateCreateInput,
        responses={201: TemplateDetailSerializer},
    )
    @idempotent(required=False)
    def post(self, request: Request) -> Response:
        row = templates.create(_user(request), **_valid(TemplateCreateInput(data=request.data)))
        return Response(TemplateDetailSerializer(row).data, status=201)


class AdminTemplateView(APIView):
    permission_classes = ADMIN

    @extend_schema(operation_id="admin_contract_templates_get", responses={200: TemplateDetailSerializer})
    def get(self, request: Request, template_id: UUID) -> Response:
        return Response(TemplateDetailSerializer(templates.get(template_id)).data)

    @extend_schema(
        operation_id="admin_contract_templates_update",
        request=TemplateChangesInput,
        responses={200: TemplateDetailSerializer},
    )
    def patch(self, request: Request, template_id: UUID) -> Response:
        row = templates.update_draft(_user(request), template_id, _valid(TemplateChangesInput(data=request.data)))
        return Response(TemplateDetailSerializer(row).data)


class AdminTemplateVersionsView(APIView):
    permission_classes = ADMIN

    @extend_schema(
        operation_id="admin_contract_templates_new_version",
        request=NewVersionInput,
        responses={201: TemplateDetailSerializer},
    )
    @idempotent(required=False)
    def post(self, request: Request, template_id: UUID) -> Response:
        changes = _valid(NewVersionInput(data=request.data)).get("changes")
        row = templates.new_version(_user(request), templates.get(template_id), changes)
        return Response(TemplateDetailSerializer(row).data, status=201)


class AdminTemplateApproveView(APIView):
    permission_classes = ADMIN

    @extend_schema(
        operation_id="admin_contract_templates_approve_version",
        request=TemplateApproveInput,
        responses={200: TemplateDetailSerializer},
    )
    @idempotent(required=False)
    def post(self, request: Request, template_id: UUID, version: int) -> Response:
        body = _valid(TemplateApproveInput(data=request.data))
        row = templates.get_pinned(templates.get(template_id).key, version)
        if row is None:
            raise DomainError("not_found", "Not found.", 404)
        return Response(TemplateDetailSerializer(templates.approve(_user(request), row, **body)).data)


class PublicTemplatesView(APIView):
    permission_classes = [IsActiveUser, HasRole(Role.FOUNDER, Role.INVESTOR)]

    @extend_schema(operation_id="contract_templates_list", responses={200: PublicTemplateSerializer(many=True)})
    def get(self, request: Request) -> Response:
        return Response({"results": PublicTemplateSerializer(templates.approved_versions(), many=True).data})
