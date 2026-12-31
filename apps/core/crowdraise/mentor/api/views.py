"""Mentor endpoints for founders and the knowledge-base endpoints for admins (MENT-F01 to F04)."""

from collections.abc import Iterator
from typing import Any, cast
from uuid import UUID

from django.db.models import QuerySet
from django.http import HttpResponseBase, StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import Role, User
from crowdraise.advisory.views import EventStreamRenderer
from crowdraise.auth.permissions import ADMIN_BASE_PERMISSIONS, HasAdminPermission, HasRole, IsActiveUser
from crowdraise.auth.serializers import error_example, error_response
from crowdraise.mentor import items, kb, services
from crowdraise.mentor.api import serializers as s
from crowdraise.mentor.models import KnowledgeDoc, MentorActionItem, MentorMessage
from crowdraise.platform.pagination import CursorPagination
from crowdraise.platform.throttling import AIUserThrottle, GlobalUserThrottle
from crowdraise.startups import services as startups

ADMIN = (*ADMIN_BASE_PERMISSIONS, HasAdminPermission("monitoring"))
FOUNDER = (IsActiveUser, HasRole(Role.FOUNDER))

ERRORS: dict[str, tuple[int, str, dict[str, Any]]] = {
    "validation_error": (400, "Invalid input.", {"fields": {"content": ["Must be 1 to 2000 characters."]}}),
    "forbidden_role": (403, "Your account type can't do this.", {}),
    "not_found": (404, "Not found.", {}),
    "file_not_ready": (409, "The file is not ready yet.", {"scan_status": "pending"}),
    "kb_document_exists": (409, "This document is already in the knowledge base.", {}),
    "kb_duplicate_content": (
        409,
        "A document with the same content is already in the knowledge base.",
        {"existing_id": "3f2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20"},
    ),
    "provider_unavailable": (503, "The knowledge store is temporarily unavailable. Try again shortly.", {}),
    "rate_limited": (429, "Too many requests.", {"retry_after": 7}),
    "turn_in_progress": (409, "Another message is still being answered.", {}),
    "illegal_transition": (
        409,
        "An item that is done must be reopened first.",
        {"from": "done", "to": "dismissed", "allowed": ["open"]},
    ),
    "ai_quota_exceeded": (429, "You have used today's AI allowance.", {}),
    "ai_invalid_output": (502, "The AI returned an invalid answer.", {}),
    "ai_unavailable": (503, "The AI assistant is temporarily unavailable. Please try again shortly.", {}),
    "ai_paused": (503, "AI features are paused.", {"until": "2027-01-01T00:00:00Z", "level": "essential_only"}),
}


def _errors(*codes: str, fields: dict[str, list[str]] | None = None) -> dict[int, OpenApiResponse]:
    """One documented response per status; a status shared by several codes has one example for each."""
    grouped: dict[int, list[OpenApiExample]] = {}
    for code in codes:
        status, message, details = ERRORS[code]
        if code == "validation_error" and fields:
            details = {"fields": fields}
        grouped.setdefault(status, []).append(error_example(code, message, details, str(status)))
    return {
        status: error_response(str(examples[0].value["error"]["message"]), *examples)
        for status, examples in grouped.items()
    }


def _ok(name: str, value: Any, status: int = 200) -> OpenApiExample:
    return OpenApiExample(name, value=value, response_only=True, status_codes=[str(status)])


KB_DOC = {
    "id": "7b1c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
    "title": "Reg D basics",
    "source": "CrowdRaise curated summary",
    "topic": "legal_us",
    "status": "pending",
    "failure_code": None,
    "chunk_count": 0,
    "curated": False,
    "created_by": {"id": "1a2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20", "full_name": "Ada Admin"},
    "created_at": "2026-12-03T10:00:00Z",
    "indexed_at": None,
}
USER_MESSAGE: dict[str, Any] = {
    "id": "0c2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
    "role": "user",
    "content": "How do I run customer discovery interviews?",
    "steps": [],
    "route": None,
    "confidence": None,
    "citations": [],
    "ai_generated": False,
    "ai_model": "",
    "ai_prompt_version": "",
    "advisory_scope": None,
    "created_at": "2026-12-03T10:00:03Z",
}
MESSAGE = {
    "id": "5d2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
    "role": "assistant",
    "content": 'How is "Interview 10 customers" going?\n\nAsk about what people did, not what they think.',
    "steps": [
        {
            "text": "Interview 10 customers",
            "measurable_outcome": "10 interviews logged by Friday",
            "item_id": "9e2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
            "linked_existing": True,
        }
    ],
    "route": "kb",
    "confidence": 0.812,
    "citations": [
        {
            "type": "chunk",
            "ref": "kb_doc:3f2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20#2",
            "title": "Customer discovery interviews",
            "snippet": "Ask about past behaviour.",
        }
    ],
    "ai_generated": True,
    "ai_model": "claude-sonnet-5-5",
    "ai_prompt_version": "mentor_answer@v3",
    "advisory_scope": "information_only",
    "created_at": "2026-12-03T10:00:03Z",
}
ITEM = {
    "id": "9e2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
    "text": "Interview 10 customers",
    "measurable_outcome": "10 interviews logged by Friday",
    "status": "open",
    "source_message": "5d2c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20",
    "completed_at": None,
    "created_at": "2026-12-03T10:00:03Z",
    "status_changed_at": None,
    "age_days": 2,
}


class KnowledgeDocListView(ListAPIView[KnowledgeDoc]):
    serializer_class = s.KnowledgeDocSerializer
    permission_classes = ADMIN
    pagination_class = CursorPagination
    throttle_classes = (GlobalUserThrottle,)

    def get_queryset(self) -> QuerySet[KnowledgeDoc]:
        params = self.request.query_params
        return kb.list_documents(params.get("status"), params.get("topic"))

    @extend_schema(
        operation_id="admin_kb_documents_list",
        parameters=[
            OpenApiParameter("status", str, enum=KnowledgeDoc.Status.values),
            OpenApiParameter("topic", str, enum=KnowledgeDoc.Topic.values),
        ],
        responses={
            200: s.KnowledgeDocSerializer(many=True),
            **_errors("validation_error", "forbidden_role", fields={"topic": ["Must be one of: fundraising, pmf."]}),
        },
        examples=[_ok("Document", KB_DOC)],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="admin_kb_documents_create",
        request=s.KnowledgeDocCreateSerializer,
        responses={
            201: s.KnowledgeDocSerializer,
            **_errors(
                "validation_error",
                "forbidden_role",
                "not_found",
                "file_not_ready",
                "kb_document_exists",
                "kb_duplicate_content",
                fields={"document_id": ["Document must be uploaded as a knowledge-base source."]},
            ),
        },
        examples=[_ok("Added", KB_DOC, 201)],
    )
    def post(self, request: Request) -> Response:
        body = s.KnowledgeDocCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        row = kb.add_document(cast("User", request.user), **body.validated_data)
        return Response(s.KnowledgeDocSerializer(row).data, status=201)


class KnowledgeDocDetailView(APIView):
    permission_classes = ADMIN
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="admin_kb_documents_destroy",
        request=s.ReasonSerializer,
        responses={
            204: None,
            **_errors(
                "validation_error",
                "forbidden_role",
                "not_found",
                "provider_unavailable",
                fields={"reason": ["This field is required."]},
            ),
        },
        description='Needs a JSON body `{"reason": "..."}` (5-500 characters). Removes the document from the knowledge '
        "base and deletes its file.",
    )
    def delete(self, request: Request, kb_document_id: UUID) -> Response:
        body = s.ReasonSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        kb.remove_document(cast("User", request.user), kb_document_id, body.validated_data["reason"])
        return Response(status=204)


class MessageView(APIView):
    permission_classes = FOUNDER
    throttle_classes = (AIUserThrottle, GlobalUserThrottle)
    renderer_classes = (JSONRenderer, EventStreamRenderer)

    @extend_schema(
        operation_id="mentor_messages_create",
        request=s.QuestionSerializer,
        responses={
            201: s.ExchangeSerializer,
            (200, "text/event-stream"): OpenApiResponse(OpenApiTypes.STR),
            **_errors(
                "validation_error",
                "forbidden_role",
                "not_found",
                "turn_in_progress",
                "rate_limited",
                "ai_quota_exceeded",
                "ai_invalid_output",
                "ai_unavailable",
                "ai_paused",
            ),
        },
        description="With `Accept: text/event-stream` the answer comes as server-sent events: `token` (`{text}`, one "
        "or more; joined they are `message.content`), `meta` (`{route, confidence, citations, advisory_scope, "
        "ai_generated}`), `done` (`{user_message, message}`, the same objects as the JSON `201`). Every error happens "
        "before the first event and is an ordinary JSON error. When an open item is older than seven days, `content` "
        "starts with a question about it.",
        examples=[_ok("Answer", {"user_message": USER_MESSAGE, "message": MESSAGE}, 201)],
    )
    def post(self, request: Request, startup_id: str) -> HttpResponseBase:
        raw = request.data.get("content") if isinstance(request.data, dict) else None
        exchange = services.ask(cast("User", request.user), startup_id, raw)
        data = s.ExchangeSerializer(exchange).data
        if getattr(request.accepted_renderer, "format", "") != EventStreamRenderer.format:
            return Response(data, status=201)
        response = StreamingHttpResponse(_frames(data), content_type="text/event-stream; charset=utf-8")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


def _frames(data: Any) -> Iterator[str]:
    message = data["message"]
    for text in services.token_chunks(message["content"]):
        yield _frame("token", {"text": text})
    meta = ("route", "confidence", "citations", "advisory_scope", "ai_generated")
    yield _frame("meta", {key: message[key] for key in meta})
    yield _frame("done", data)


def _frame(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {JSONRenderer().render(data).decode()}\n\n"


class HistoryView(ListAPIView[MentorMessage]):
    serializer_class = s.MessageSerializer
    permission_classes = FOUNDER
    pagination_class = CursorPagination
    throttle_classes = (GlobalUserThrottle,)

    def get_queryset(self) -> QuerySet[MentorMessage]:
        return services.history(cast("User", self.request.user), self.kwargs["startup_id"])

    @extend_schema(
        operation_id="mentor_history_list",
        description="Newest first. A startup without a conversation yet has an empty page.",
        responses={200: s.MessageSerializer(many=True), **_errors("forbidden_role", "not_found")},
        examples=[_ok("Message", MESSAGE)],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ActionItemListView(ListAPIView[MentorActionItem]):
    serializer_class = s.ActionItemSerializer
    permission_classes = FOUNDER
    pagination_class = CursorPagination
    throttle_classes = (GlobalUserThrottle,)

    def get_queryset(self) -> QuerySet[MentorActionItem]:
        user = cast("User", self.request.user)
        startup = startups.get_owned(user, self.kwargs["startup_id"])
        return items.list_items(user, startup, self.request.query_params.get("status"))

    @extend_schema(
        operation_id="mentor_action_items_list",
        parameters=[
            OpenApiParameter("status", str, enum=[*MentorActionItem.Status.values, "all"], default="open"),
        ],
        responses={
            200: s.ActionItemSerializer(many=True),
            **_errors(
                "validation_error",
                "forbidden_role",
                "not_found",
                fields={"status": ["Must be one of: open, done, dismissed, all."]},
            ),
        },
        examples=[_ok("Item", ITEM)],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)


class ActionItemView(APIView):
    permission_classes = FOUNDER
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="mentor_action_items_partial_update",
        request=s.ItemStatusSerializer,
        responses={
            200: s.ActionItemSerializer,
            **_errors(
                "validation_error",
                "forbidden_role",
                "not_found",
                "illegal_transition",
                fields={"text": ["Unknown field."]},
            ),
        },
        examples=[_ok("Item", ITEM)],
    )
    def patch(self, request: Request, startup_id: str, item_id: UUID) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        body = s.ItemStatusSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        item = items.change_status(user, startup, item_id, body.validated_data["status"])
        return Response(s.ActionItemSerializer(item).data)
