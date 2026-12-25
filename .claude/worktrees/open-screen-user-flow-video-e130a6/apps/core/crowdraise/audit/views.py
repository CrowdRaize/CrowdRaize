"""Admin audit endpoints (the `audit` admin permission; the admin UI is ADMN-F15 / ADMN-F19)."""

import json
from collections.abc import Iterator
from typing import Any

from django.db.models import QuerySet
from django.http import StreamingHttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import generics, serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.audit import services
from crowdraise.audit.models import AuditLog
from crowdraise.auth.permissions import ADMIN_BASE_PERMISSIONS, HasAdminPermission
from crowdraise.platform.errors import DomainError
from crowdraise.platform.pagination import CursorPagination

MAX_EXPORT_ROWS = 100_000


class SeqRangeSerializer(serializers.Serializer[Any]):
    from_seq = serializers.IntegerField(min_value=1, required=False, default=1)
    to_seq = serializers.IntegerField(min_value=1, required=False, default=None, allow_null=True)


class VerifyResultSerializer(serializers.Serializer[Any]):
    valid = serializers.BooleanField()
    checked = serializers.IntegerField()
    first_invalid_seq = serializers.IntegerField(allow_null=True)


class AuditLogSerializer(serializers.ModelSerializer[AuditLog]):
    ts = serializers.SerializerMethodField()

    class Meta:
        model = AuditLog
        fields = (
            "seq",
            "ts",
            "actor_id",
            "actor_role",
            "action",
            "target_type",
            "target_id",
            "data",
            "prev_hash",
            "hash",
        )
        read_only_fields = fields

    def get_ts(self, obj: AuditLog) -> str:
        return services.format_ts(obj.ts)


class AuditPagination(CursorPagination):
    ordering = ("-seq",)


class AuditFilterSerializer(serializers.Serializer[Any]):
    action = serializers.CharField(required=False)
    target_type = serializers.CharField(required=False)
    target_id = serializers.CharField(required=False)
    actor_id = serializers.UUIDField(required=False)
    from_ = serializers.DateTimeField(required=False)
    to = serializers.DateTimeField(required=False)


class AuditListView(generics.ListAPIView[AuditLog]):
    permission_classes = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("audit"))
    serializer_class = AuditLogSerializer
    pagination_class = AuditPagination
    queryset = AuditLog.objects.all()

    def get_queryset(self) -> QuerySet[AuditLog]:
        params = self.request.query_params
        filters = AuditFilterSerializer(
            data={("from_" if k == "from" else k): v for k, v in params.items() if k != "cursor"}
        )
        filters.is_valid(raise_exception=True)
        valid = filters.validated_data
        qs = AuditLog.objects.all()
        for field in ("action", "target_type", "target_id", "actor_id"):
            if field in valid:
                qs = qs.filter(**{field: valid[field]})
        if "from_" in valid:
            qs = qs.filter(ts__gte=valid["from_"])
        if "to" in valid:
            qs = qs.filter(ts__lte=valid["to"])
        return qs


class AuditVerifyView(APIView):
    permission_classes = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("audit"))

    @extend_schema(parameters=[SeqRangeSerializer], responses=VerifyResultSerializer)
    def get(self, request: Request) -> Response:
        query = SeqRangeSerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        result = services.verify(query.validated_data["from_seq"], query.validated_data["to_seq"])
        return Response(
            {"valid": result.valid, "checked": result.checked, "first_invalid_seq": result.first_invalid_seq}
        )


def _export_lines(from_seq: int, to_seq: int) -> Iterator[str]:
    rows = AuditLog.objects.filter(seq__gte=from_seq, seq__lte=to_seq).order_by("seq")
    for row in rows.iterator(chunk_size=services.VERIFY_CHUNK):
        yield (
            json.dumps(
                services.export_dict(row),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        )


class AuditExportView(APIView):
    permission_classes = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("audit"))

    @extend_schema(parameters=[SeqRangeSerializer], responses={(200, "application/x-ndjson"): serializers.CharField()})
    def get(self, request: Request) -> StreamingHttpResponse:
        query = SeqRangeSerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        from_seq: int = query.validated_data["from_seq"]
        to_seq: int | None = query.validated_data["to_seq"]
        if to_seq is None:
            last = AuditLog.objects.order_by("-seq").values_list("seq", flat=True).first()
            to_seq = last or 0
        if to_seq - from_seq >= MAX_EXPORT_ROWS:
            raise DomainError(
                "range_too_large",
                f"At most {MAX_EXPORT_ROWS:,} entries can be exported per request.",
                400,
                {"max_rows": MAX_EXPORT_ROWS},
            )
        services.record(
            actor=request.user,
            action="audit.exported",
            target_type="audit",
            target_id=f"{from_seq}-{to_seq}",
            data={"from_seq": from_seq, "to_seq": to_seq},
        )
        response = StreamingHttpResponse(_export_lines(from_seq, to_seq), content_type="application/x-ndjson")
        response["Content-Disposition"] = f'attachment; filename="audit-{from_seq}-{to_seq}.ndjson"'
        return response
