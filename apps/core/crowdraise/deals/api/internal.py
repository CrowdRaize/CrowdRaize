"""Internal endpoints the real-time gateway calls for the deal room (service JWT, issuer `realtime`)."""

from typing import Any, cast
from uuid import UUID

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.deals import messages, room
from crowdraise.deals import serializers as s
from crowdraise.platform.errors import DomainError
from crowdraise.platform.service_auth import IsService, ServiceJWTAuthentication
from crowdraise.platform.service_jwt import Claims


class _RealtimeOnly(APIView):
    authentication_classes = (ServiceJWTAuthentication,)
    permission_classes = (IsService,)

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        if cast("Claims", request.auth).iss != "realtime":
            raise DomainError("forbidden", "Only the real-time gateway may call this endpoint.", 403)


class WsEventSerializer(serializers.Serializer[Any]):
    user_id = serializers.UUIDField()
    type = serializers.ChoiceField(choices=["message.send", "typing", "read"])
    data = serializers.DictField(required=False, default=dict)  # type: ignore[assignment]


class ReadSerializer(serializers.Serializer[Any]):
    seq = serializers.IntegerField(min_value=0)


class WsEventView(_RealtimeOnly):
    @extend_schema(request=WsEventSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request: Request, deal_id: str) -> Response:
        body = WsEventSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        user, deal, party = room.participant(body.validated_data["user_id"], deal_id)
        kind, data = body.validated_data["type"], body.validated_data["data"]
        if kind == "message.send":
            payload = s.SendMessageSerializer(data=data)
            payload.is_valid(raise_exception=True)
            message, _ = messages.send(user, deal, payload.validated_data["body"], payload.validated_data["client_id"])
            return Response(
                {"ok": True, "ack": {"client_id": str(message.client_id), "id": str(message.pk), "seq": message.seq}}
            )
        if kind == "typing":
            room.typing(user, deal, party)
            return Response({"ok": True})
        read = ReadSerializer(data=data)
        read.is_valid(raise_exception=True)
        return Response({"ok": True, "last_read_seq": room.mark_read(deal, party, read.validated_data["seq"])})


class SyncView(_RealtimeOnly):
    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request: Request, deal_id: str) -> Response:
        try:
            user_id = UUID(request.query_params.get("user_id", ""))
        except ValueError:
            raise DomainError("not_found", "Not found.", 404) from None
        _, deal, party = room.participant(user_id, deal_id)
        return Response(room.sync_state(deal, party))
