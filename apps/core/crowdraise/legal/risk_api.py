"""Endpoints of the private legal risk report and its questions (LEGAL-F01)."""

from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import IsActiveUser
from crowdraise.auth.serializers import error_example, error_response
from crowdraise.legal import constants as c
from crowdraise.legal import risk
from crowdraise.platform.throttling import AIUserThrottle, GlobalUserThrottle

_ID = "7b1c1a9e-0b7d-4f6e-9a51-3c2d8e7f1a20"
_AT = "2026-12-29T10:00:00Z"
ERRORS: dict[str, tuple[int, str, dict[str, Any]]] = {
    "validation_error": (400, "Invalid input.", {"fields": {"question": ["This field may not be blank."]}}),
    "not_found": (404, "Not found.", {}),
    "no_risk_report": (404, "You have not run a legal risk analysis for this deal yet.", {}),
    "not_draft": (409, "There is no draft to review.", {}),
    "already_reviewed": (409, "This version has already been reviewed.", {}),
    "deal_closed": (409, "This deal has ended.", {}),
    "rate_limited": (
        429,
        "You have asked today's maximum number of legal questions.",
        {"limit": c.QUESTIONS_PER_DAY, "reset_at": "2026-12-30T00:00:00Z", "retry_after": 50400},
    ),
    "ai_quota_exceeded": (429, "You have used today's AI allowance.", {}),
    "ai_invalid_output": (502, "The AI returned an invalid answer.", {}),
    "ai_unavailable": (503, "The AI assistant is temporarily unavailable. Please try again shortly.", {}),
    "ai_paused": (503, "AI features are paused.", {}),
}
_QA = {
    "id": _ID,
    "question": "What is a liquidation preference?",
    "answer": "It decides who is paid first if the company is sold.",
    "created_at": _AT,
}
_REPORT = {
    "id": _ID,
    "deal_id": _ID,
    "party": "investor",
    "source": "current_terms",
    "jurisdiction": "US-DE",
    "jurisdiction_label": "US federal + Delaware",
    "summary": "One term needs attention.",
    "risks": [
        {
            "id": _ID,
            "term_key": "liquidation_preference",
            "clause_ref": None,
            "severity": "high",
            "explanation": "This decides who is paid first if the company is sold.",
            "guidance": "Ask what you would receive if the company sold for less than it raised.",
        }
    ],
    "created_at": _AT,
    "ai_model": "claude-opus-5-6",
    "ai_prompt_version": "legal_risk@v1",
    **c.LABELS,
    "qa": [_QA],
}


def errors(*codes: str) -> dict[int, OpenApiResponse]:
    """One documented response per status, with an example for each code."""
    grouped: dict[int, list[OpenApiExample]] = {}
    for code in codes:
        status, message, details = ERRORS[code]
        grouped.setdefault(status, []).append(error_example(code, message, details, str(status)))
    return {status: error_response(str(rows[0].value["error"]["message"]), *rows) for status, rows in grouped.items()}


def _example(name: str, value: Any, status: int) -> OpenApiExample:
    return OpenApiExample(name, value=value, response_only=True, status_codes=[str(status)])


class QASerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    question = serializers.CharField()
    answer = serializers.CharField()
    created_at = serializers.DateTimeField()


class LabelsSerializer(serializers.Serializer[Any]):
    ai_generated = serializers.BooleanField()
    advisory_scope = serializers.CharField()
    legal_disclaimer = serializers.BooleanField()
    disclaimer = serializers.CharField()


class AnswerSerializer(QASerializer, LabelsSerializer):
    pass


class RiskSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    term_key = serializers.CharField(allow_null=True)
    clause_ref = serializers.CharField(allow_null=True)
    severity = serializers.ChoiceField(choices=["low", "medium", "high"])
    explanation = serializers.CharField()
    guidance = serializers.CharField()


class RiskReportSerializer(LabelsSerializer):
    id = serializers.UUIDField()
    deal_id = serializers.UUIDField()
    party = serializers.CharField()
    source = serializers.CharField()  # type: ignore[assignment]  # name fixed by the API
    jurisdiction = serializers.CharField()
    jurisdiction_label = serializers.CharField()
    summary = serializers.CharField()
    risks = RiskSerializer(many=True)
    created_at = serializers.DateTimeField()
    ai_model = serializers.CharField()
    ai_prompt_version = serializers.CharField()
    qa = QASerializer(many=True)


class JobStartedSerializer(serializers.Serializer[Any]):
    job_id = serializers.UUIDField()
    status = serializers.CharField()


class QuestionInput(serializers.Serializer[Any]):
    question = serializers.CharField(max_length=c.QUESTION_MAX_CHARS)


class RiskView(APIView):
    permission_classes = [IsActiveUser]

    def get_throttles(self) -> list[Any]:
        return [AIUserThrottle(), GlobalUserThrottle()] if self.request.method == "POST" else [GlobalUserThrottle()]

    @extend_schema(
        operation_id="legal_risk_get",
        summary="Your own latest legal risk report and questions",
        responses={200: RiskReportSerializer, **errors("not_found", "no_risk_report")},
        examples=[_example("risk_report", _REPORT, 200)],
    )
    def get(self, request: Request, deal_id: UUID) -> Response:
        report, qa = risk.get_report(cast("User", request.user), deal_id)
        return Response(RiskReportSerializer(risk.report_shape(report, qa)).data)

    @extend_schema(
        operation_id="legal_risk_start",
        summary="Start a private legal risk analysis",
        request=None,
        responses={202: JobStartedSerializer, **errors("not_found", "deal_closed")},
        examples=[_example("started", {"job_id": _ID, "status": "queued"}, 202)],
    )
    def post(self, request: Request, deal_id: UUID) -> Response:
        job = risk.start_analysis(cast("User", request.user), deal_id)
        return Response({"job_id": job.pk, "status": job.status}, status=202)


class RiskQuestionView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = [AIUserThrottle, GlobalUserThrottle]

    @extend_schema(
        operation_id="legal_risk_question",
        summary="Ask a private legal question about the deal",
        request=QuestionInput,
        responses={
            200: AnswerSerializer,
            **errors(
                "validation_error",
                "not_found",
                "deal_closed",
                "rate_limited",
                "ai_quota_exceeded",
                "ai_invalid_output",
                "ai_unavailable",
                "ai_paused",
            ),
        },
        examples=[_example("answer", {**_QA, **c.LABELS}, 200)],
    )
    def post(self, request: Request, deal_id: UUID) -> Response:
        body = QuestionInput(data=request.data)
        body.is_valid(raise_exception=True)
        row = risk.ask(cast("User", request.user), deal_id, body.validated_data["question"])
        return Response(AnswerSerializer({**risk.qa_shape(row), **c.LABELS}).data)
