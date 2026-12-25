import json
from typing import Any, cast

from django.db.models import QuerySet
from django.http import StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.files import services as files_services
from crowdraise.platform.errors import DomainError
from crowdraise.platform.pagination import CursorPagination
from crowdraise.platform.throttling import GlobalUserThrottle
from crowdraise.startups import issuer, pitch, public
from crowdraise.startups import serializers as s
from crowdraise.startups import services as startups
from crowdraise.startups.artifacts import service as artifact_service
from crowdraise.startups.models import ProjectContext, Startup
from crowdraise.startups.throttles import EinViewThrottle, PitchTurnThrottle, RecheckThrottle

FOUNDER = HasRole("founder")


class StartupListCreateView(ListAPIView[Startup]):
    serializer_class = s.StartupSerializer
    pagination_class = CursorPagination

    def get_permissions(self) -> list[BasePermission]:
        return [IsActiveUser(), FOUNDER()]

    def get_queryset(self) -> QuerySet[Startup]:
        return Startup.objects.filter(owner=cast("User", self.request.user)).select_related("pitch_session")

    @extend_schema(operation_id="startups_list")
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        request=s.StartupCreateSerializer, responses={201: s.StartupSerializer}, operation_id="startups_create"
    )
    def post(self, request: Request) -> Response:
        body = s.StartupCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        startup = startups.create_startup(cast("User", request.user), dict(body.validated_data))
        return Response(s.StartupSerializer(startup, context={"request": request}).data, status=201)


class StartupDetailView(APIView):
    @extend_schema(responses=s.StartupSerializer, operation_id="startups_retrieve")
    def get(self, request: Request, startup_id: str) -> Response:
        startup = startups.get_for_viewer(cast("User", request.user), startup_id)
        return Response(s.StartupSerializer(startup, context={"request": request}).data)

    @extend_schema(request=s.StartupPatchSerializer, responses=s.StartupSerializer, operation_id="startups_update")
    def patch(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        body = s.StartupPatchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = dict(body.validated_data)
        version = data.pop("version")
        startup = startups.update_startup(startup, data, version=version, actor=user)
        return Response(s.StartupSerializer(startup, context={"request": request}).data)

    @extend_schema(responses={204: None}, operation_id="startups_delete")
    def delete(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        startups.delete_startup(startups.get_owned(user, startup_id), actor=user)
        return Response(status=204)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


class PitchView(APIView):
    def get_throttles(self) -> list[Any]:
        if self.request.method == "POST":
            return [GlobalUserThrottle(), PitchTurnThrottle()]
        return super().get_throttles()

    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="pitch_retrieve")
    def get(self, request: Request, startup_id: str) -> Response:
        startup = startups.get_owned(cast("User", request.user), startup_id)
        return Response(pitch.session_view(startup))

    @extend_schema(
        responses=OpenApiTypes.OBJECT,
        request=s.PitchTurnSerializer,
        operation_id="pitch_turn",
        description="One pitch message. With `?stream=1` the response is `text/event-stream`: `token` events "
        "(`{text}`) then one `done` event holding the same JSON as the normal response.",
    )
    def post(self, request: Request, startup_id: str) -> Response | StreamingHttpResponse:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        body = s.PitchTurnSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        with pitch.turn_lock(startup):
            result = pitch.take_turn(startup, user, body.validated_data["message"], body.validated_data.get("step"))
        if request.query_params.get("stream") != "1":
            return Response(result)

        def events() -> Any:
            for chunk in pitch.sse_chunks(result["reply"]):
                yield _sse("token", {"text": chunk})
            yield _sse("done", result)

        response = StreamingHttpResponse(events(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


class PitchStepView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, request=s.PitchEditSerializer, operation_id="pitch_step_edit")
    def patch(self, request: Request, startup_id: str, key: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        body = s.PitchEditSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(pitch.edit_step(startup, user, key, dict(body.validated_data)))


class PitchForceCompleteView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, request=None, operation_id="pitch_step_force_complete")
    def post(self, request: Request, startup_id: str, key: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        return Response(pitch.force_complete(startup, user, key))


def _context_json(row: Any) -> dict[str, Any]:
    return {
        "version": row.version,
        "content": row.content,
        "markdown": row.markdown,
        "source_hash": row.source_hash,
        "ai_generated": row.ai_generated,
        "ai_model": row.ai_model,
        "ai_prompt_version": row.ai_prompt_version,
        "created_at": row.created_at.isoformat().replace("+00:00", "Z"),
    }


class ContextView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="context_latest")
    def get(self, request: Request, startup_id: str) -> Response:
        startup = startups.get_for_viewer(cast("User", request.user), startup_id)
        row = startups.get_context(startup.pk)
        if row is None:
            raise DomainError("not_found", "Not found.", 404)
        return Response(_context_json(row))


class ContextVersionView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="context_version")
    def get(self, request: Request, startup_id: str, version: str) -> Response:
        startup = startups.get_for_viewer(cast("User", request.user), startup_id)
        row = startups.get_context(startup.pk, int(version)) if version.isdigit() else None
        if row is None:
            raise DomainError("not_found", "Not found.", 404)
        return Response(_context_json(row))


class ContextVersionsView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="context_versions")
    def get(self, request: Request, startup_id: str) -> Response:
        startup = startups.get_owned(cast("User", request.user), startup_id)
        rows = ProjectContext.objects.filter(startup=startup).order_by("-version")
        return Response(
            {
                "results": [
                    {
                        "version": r.version,
                        "source_hash": r.source_hash,
                        "created_at": r.created_at.isoformat().replace("+00:00", "Z"),
                    }
                    for r in rows
                ]
            }
        )


class GenerateView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, request=None, operation_id="startups_generate")
    def post(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        return Response({"jobs": artifact_service.generate_all(startup, user)}, status=202)


class ArtifactKindView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, request=None, operation_id="artifacts_request")
    def post(self, request: Request, startup_id: str, kind: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        row = artifact_service.request_artifact(startup, kind, user)
        return Response({"job_id": str(row.job_id), "artifact_id": str(row.pk)}, status=202)


class ArtifactListView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="artifacts_list")
    def get(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_for_viewer(user, startup_id)
        return Response(artifact_service.list_view(startup, user))


class ArtifactDetailView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="artifacts_retrieve")
    def get(self, request: Request, artifact_id: str) -> Response:
        user = cast("User", request.user)
        return Response(artifact_service.detail(artifact_service.get_artifact(artifact_id, user), user))


class StartupIssuerView(APIView):
    @extend_schema(
        request=s.IssuerPatchSerializer, responses=s.StartupSerializer, operation_id="startups_issuer_update"
    )
    def patch(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        body = s.IssuerPatchSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        startup = issuer.update_issuer(startups.get_owned(user, startup_id), body.validated_data, actor=user)
        return Response(s.StartupSerializer(startup, context={"request": request}).data)


class StartupEinView(APIView):
    throttle_classes = [EinViewThrottle]

    @extend_schema(operation_id="startups_issuer_ein", responses={200: dict})
    def get(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        return Response({"ein": issuer.reveal_ein(startups.get_owned(user, startup_id), actor=user)})


class StartupFormDView(APIView):
    @extend_schema(request=s.FormDSerializer, responses=s.StartupSerializer, operation_id="startups_form_d_record")
    def post(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        body = s.FormDSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        startup = issuer.record_form_d(
            startups.get_owned(user, startup_id), reference=body.validated_data["reference"],
            filed_on=body.validated_data["filed_at"], actor=user,
        )  # fmt: skip
        return Response(s.StartupSerializer(startup, context={"request": request}).data)


class ArtifactRecheckView(APIView):
    throttle_classes = [RecheckThrottle]

    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="artifacts_recheck", request=None)
    def post(self, request: Request, artifact_id: str) -> Response:
        return Response(artifact_service.recheck(artifact_id, cast("User", request.user)))


class ArtifactDownloadView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="artifacts_download")
    def get(self, request: Request, artifact_id: str) -> Response:
        user = cast("User", request.user)
        row = artifact_service.get_artifact(artifact_id, user)
        if row.status != "ready" or row.file is None:
            raise DomainError("file_not_ready", "The file is not ready yet.", 409)
        url, expires = files_services.presign_download(row.file, user)
        return Response({"url": url, "expires_at": expires.isoformat().replace("+00:00", "Z")})


class PublishView(APIView):
    @extend_schema(request=s.PublishSerializer, responses=s.StartupSerializer, operation_id="startups_publish")
    def post(self, request: Request, startup_id: str) -> Response:
        user = cast("User", request.user)
        startup = startups.get_owned(user, startup_id)
        body = s.PublishSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        published = public.publish(startup, user, reviewed_flagged=body.validated_data["reviewed_flagged"])
        return Response(s.StartupSerializer(published, context={"request": request}).data)


class PublicPitchView(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, operation_id="startups_public")
    def get(self, request: Request, startup_id: str) -> Response:
        return Response(startups.get_public_view(cast("User", request.user), startup_id))
