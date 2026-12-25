from django.db import transaction
from django.urls import path
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise import events


class EmitView(APIView):
    permission_classes = (AllowAny,)

    def post(self, request: Request) -> Response:
        with transaction.atomic():
            event = events.emit("thing.happened", {"n": 1})
        return Response({"id": str(event.id)}, status=201)


urlpatterns = [path("api/v1/test/emit", EmitView.as_view())]
