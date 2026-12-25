"""AI interview endpoints (ONBD-F03)."""

import json
from collections.abc import Iterator
from typing import Any, cast

from django.http import StreamingHttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from crowdraise.accounts.models import User
from crowdraise.onboarding import interview
from crowdraise.onboarding.api.profile import OnboardingView
from crowdraise.platform.throttling import AIUserThrottle, GlobalUserThrottle


class TurnSerializer(serializers.Serializer[Any]):
    interview_id = serializers.UUIDField(required=False)
    message = serializers.CharField(trim_whitespace=True, allow_blank=True)


class TurnResponseSerializer(serializers.Serializer[Any]):
    interview_id = serializers.UUIDField()
    reply = serializers.CharField()
    suggested_fields = serializers.DictField()
    done = serializers.BooleanField()
    turn = serializers.IntegerField()
    max_turns = serializers.IntegerField()
    ai_generated = serializers.BooleanField()
    ai_model = serializers.CharField()
    ai_prompt_version = serializers.CharField()
    extraction_error = serializers.CharField(allow_null=True)


class InterviewSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    status = serializers.CharField()
    turns = serializers.ListField(child=serializers.DictField())
    extracted_fields = serializers.DictField()
    user_turns = serializers.IntegerField()
    max_turns = serializers.IntegerField()
    ai_generated = serializers.BooleanField()
    ai_model = serializers.CharField()
    ai_prompt_version = serializers.CharField()
    created_at = serializers.DateTimeField()


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


class InterviewView(OnboardingView):
    def get_throttles(self) -> list[Any]:
        return [AIUserThrottle(), GlobalUserThrottle()]

    @extend_schema(
        request=TurnSerializer,
        responses=TurnResponseSerializer,
        operation_id="onboarding_interview_turn",
        description="One interview message. With `?stream=1` the response is `text/event-stream`: `token` events "
        "(`{text}`) as the reply is written, then one `done` event with the same JSON as the normal response, or one "
        "`error` event (`{code, message}`) after which the stream ends. Two AI calls per turn: reply and extraction.",
    )
    def post(self, request: Request) -> Response | StreamingHttpResponse:
        user = cast("User", request.user)
        body = TurnSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        prep = interview.prepare(user, body.validated_data["message"], body.validated_data.get("interview_id"))
        if request.query_params.get("stream") != "1":
            return Response(interview.take_turn(user, prep))

        def events() -> Iterator[str]:
            for name, data in interview.stream_turn(user, prep):
                yield _sse(name, data)

        response = StreamingHttpResponse(events(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


class CurrentInterviewView(OnboardingView):
    @extend_schema(responses=InterviewSerializer, operation_id="onboarding_interview_current")
    def get(self, request: Request) -> Response:
        return Response(InterviewSerializer(interview.view(interview.current(cast("User", request.user)))).data)


class InterviewDetailView(OnboardingView):
    @extend_schema(responses=InterviewSerializer, operation_id="onboarding_interview_get")
    def get(self, request: Request, interview_id: str) -> Response:
        row = interview.get_owned(cast("User", request.user), interview_id)
        return Response(InterviewSerializer(interview.view(row)).data)


class FinishInterviewView(OnboardingView):
    @extend_schema(request=None, responses=InterviewSerializer, operation_id="onboarding_interview_finish")
    def post(self, request: Request, interview_id: str) -> Response:
        return Response(
            InterviewSerializer(interview.view(interview.finish(cast("User", request.user), interview_id))).data
        )
