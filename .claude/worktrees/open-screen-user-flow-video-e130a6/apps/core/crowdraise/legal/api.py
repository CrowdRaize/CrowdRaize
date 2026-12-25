from typing import Any, cast
from uuid import UUID

from django.conf import settings
from django.urls import path
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import IsActiveUser, IsSuperAdmin, RequiresMfa
from crowdraise.contracts.constants import INSTRUMENT_LABELS
from crowdraise.contracts.selectors import admin_areas, for_participant, party_of
from crowdraise.files import storage
from crowdraise.legal import drafts, signing
from crowdraise.legal.boldsign import InvalidSignature, parse_webhook
from crowdraise.legal.models import ContractVersion, ESignEnvelope
from crowdraise.onboarding.eligibility import require_financial_eligibility
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.throttling import WebhookIPThrottle


class TemplateInput(serializers.Serializer[Any]):
    key = serializers.RegexField(r"^[a-z][a-z0-9_]{2,59}$")
    title = serializers.CharField(max_length=120)
    instrument = serializers.ChoiceField(choices=list(INSTRUMENT_LABELS))
    body = serializers.CharField(max_length=60000)
    counsel_name = serializers.CharField(max_length=120)
    counsel_firm = serializers.CharField(max_length=120)
    approved_at = serializers.DateField()
    approval_document_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=10, max_length=500)


class ReasonInput(serializers.Serializer[Any]):
    reason = serializers.CharField(min_length=10, max_length=500)


class DraftDecisionInput(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1)
    pdf_sha256 = serializers.RegexField(r"^[a-f0-9]{64}$")


class RequestChangesInput(DraftDecisionInput):
    reason = serializers.CharField(min_length=10, max_length=2000)


class ClauseInput(serializers.Serializer[Any]):
    id = serializers.CharField(max_length=64, required=False, allow_blank=True)
    title = serializers.CharField(min_length=2, max_length=160)
    category = serializers.CharField(max_length=32, required=False, default="custom")
    body = serializers.CharField(min_length=5, max_length=5000)


class DraftClausesInput(serializers.Serializer[Any]):
    # DRF forwards length constraints to ListSerializer when many=True.
    clauses = ClauseInput(many=True, min_length=1, max_length=30)  # type: ignore[call-arg]
    change_summary = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class DraftGenerateInput(serializers.Serializer[Any]):
    regenerate = serializers.BooleanField(required=False, default=False)


class SigningUrlInput(serializers.Serializer[Any]):
    return_url = serializers.CharField(max_length=2048)


def _user(request: Request) -> User:
    return cast("User", request.user)


def _draft(version: ContractVersion | None) -> dict[str, Any]:
    if version is None or version.superseded_at is not None:
        return {"status": "none"}
    return {"status": "ready", **drafts.version_shape(version)}


class TemplateView(APIView):
    permission_classes = [IsActiveUser, IsSuperAdmin, RequiresMfa]

    @extend_schema(request=TemplateInput, responses={201: dict})
    @idempotent()
    def post(self, request: Request) -> Response:
        body = TemplateInput(data=request.data)
        body.is_valid(raise_exception=True)
        row = drafts.approve_template(_user(request), **body.validated_data)
        return Response({"id": row.pk, "key": row.key, "version": row.version}, status=201)


class RetireTemplateView(APIView):
    permission_classes = [IsActiveUser, IsSuperAdmin, RequiresMfa]

    @extend_schema(request=ReasonInput, responses={204: None})
    @idempotent()
    def post(self, request: Request, template_id: UUID) -> Response:
        body = ReasonInput(data=request.data)
        body.is_valid(raise_exception=True)
        drafts.retire_template(_user(request), template_id, body.validated_data["reason"])
        return Response(status=204)


class DraftView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request: Request, contract_id: UUID) -> Response:
        user = _user(request)
        contract = for_participant(user, contract_id)
        return Response(_draft(drafts.latest(contract)))

    @extend_schema(request=DraftGenerateInput, responses={201: dict})
    @idempotent()
    def post(self, request: Request, contract_id: UUID) -> Response:
        body = DraftGenerateInput(data=request.data or {})
        body.is_valid(raise_exception=True)
        return Response(
            _draft(drafts.create_draft(_user(request), contract_id, regenerate=body.validated_data["regenerate"])),
            status=201,
        )


class DraftClausesView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(request=DraftClausesInput, responses={200: dict})
    def put(self, request: Request, contract_id: UUID) -> Response:
        body = DraftClausesInput(data=request.data)
        body.is_valid(raise_exception=True)
        row = drafts.update_clauses(
            _user(request),
            contract_id,
            clauses=body.validated_data["clauses"],
            change_summary=body.validated_data.get("change_summary", ""),
        )
        return Response(_draft(row))


class DraftVersionsView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request: Request, contract_id: UUID) -> Response:
        return Response({"results": drafts.list_versions(_user(request), contract_id)})


class DraftPdfView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request: Request, contract_id: UUID) -> Response:
        user = _user(request)
        version = drafts.latest(drafts.participant(user, contract_id))
        if version is None:
            raise DomainError("draft_not_ready", "There is no current draft PDF.", 404)
        url, expires = storage.presign_download(version.pdf_document, user)
        return Response({"url": url, "expires_at": expires, "pdf_sha256": version.pdf_sha256})


class DraftDecisionView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(request=DraftDecisionInput, responses={200: dict})
    @idempotent()
    def post(self, request: Request, contract_id: UUID) -> Response:
        body = DraftDecisionInput(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        return Response(_draft(drafts.decide(_user(request), contract_id, data["version"], data["pdf_sha256"])))


class RequestChangesView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(request=RequestChangesInput, responses={200: dict})
    @idempotent()
    def post(self, request: Request, contract_id: UUID) -> Response:
        body = RequestChangesInput(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        version = drafts.decide(
            _user(request),
            contract_id,
            data["version"],
            data["pdf_sha256"],
            reason=data["reason"],
        )
        return Response({"contract_id": contract_id, "deal_id": version.contract.deal_id, "deal_status": "open"})


class SendView(APIView):
    permission_classes = [IsActiveUser, require_financial_eligibility]

    @extend_schema(request=None, responses={200: dict})
    @idempotent()
    def post(self, request: Request, contract_id: UUID) -> Response:
        contract, envelope = signing.send(_user(request), contract_id)
        return Response(
            {
                "contract_id": contract.pk,
                "status": contract.status,
                "status_version": contract.status_version,
                "envelope_id": envelope.document_id,
                "expires_at": envelope.expires_at,
                "fees": contract.terms_snapshot.get("fees"),
                "signatures": signing.signature_summary(envelope),
            }
        )


class SigningLinkThrottle(UserRateThrottle):
    scope = "esign_signing_link"
    rate = "10/min"


class SigningUrlView(APIView):
    permission_classes = [IsActiveUser, require_financial_eligibility]
    throttle_classes = [SigningLinkThrottle]

    @extend_schema(request=SigningUrlInput, responses={200: dict})
    def post(self, request: Request, contract_id: UUID) -> Response:
        body = SigningUrlInput(data=request.data)
        body.is_valid(raise_exception=True)
        return Response(
            {
                "url": signing.signing_link(_user(request), contract_id, body.validated_data["return_url"]),
                "expires_in_seconds": 300,
            },
            headers={"Cache-Control": "no-store"},
        )


class SignaturesView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request: Request, contract_id: UUID) -> Response:
        user = _user(request)
        contract = for_participant(user, contract_id)
        if party_of(user, contract) is None and "contracts" not in admin_areas(user):
            raise DomainError("not_found", "Not found.", 404)
        envelope = ESignEnvelope.objects.filter(contract=contract).order_by("-created_at").first()
        return Response({"results": signing.signature_summary(envelope)})


class SignedPdfView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(responses={200: dict})
    def get(self, request: Request, contract_id: UUID) -> Response:
        user = _user(request)
        contract = for_participant(user, contract_id)
        if party_of(user, contract) is None and "contracts" not in admin_areas(user):
            raise DomainError("not_found", "Not found.", 404)
        row = ESignEnvelope.objects.filter(contract=contract, status=ESignEnvelope.Status.COMPLETED).first()
        if row is None or row.signed_document is None:
            raise DomainError("not_found", "There is no signed contract PDF.", 404)
        url, expires = storage.presign_download(row.signed_document, user)
        return Response({"url": url, "expires_at": expires}, headers={"Cache-Control": "no-store"})


class WebhookView(APIView):
    authentication_classes: list[Any] = []
    permission_classes = [AllowAny]
    throttle_classes = [WebhookIPThrottle]
    gate_exempt = True

    @extend_schema(request=None, responses={200: dict}, operation_id="webhooks_esign")
    def post(self, request: Request) -> Response:
        body = request.stream.read(256 * 1024 + 1) if request.stream else b""
        if len(body) > 256 * 1024:
            raise DomainError("payload_too_large", "The webhook exceeds the permitted size.", 413)
        if request.headers.get("X-BoldSign-Event") == "Verification":
            return Response({"status": "verified"})
        try:
            event = parse_webhook(
                request.headers.get("X-BoldSign-Signature", ""),
                body,
                (settings.BOLDSIGN_WEBHOOK_SECRET, settings.BOLDSIGN_WEBHOOK_SECRET_2),
                timezone.now(),
            )
        except InvalidSignature:
            raise DomainError("invalid_signature", "The signature is not valid.", 401) from None
        except ValueError as error:
            if str(error) == "stale":
                raise DomainError(
                    "stale_webhook", "The signature timestamp is outside its permitted window.", 400
                ) from None
            raise DomainError("validation_error", "The webhook is invalid.", 400) from None
        return Response({"status": signing.apply_event(event)})


urlpatterns = [
    path("admin/contract-templates/approve", TemplateView.as_view(), name="legal-template-approve"),
    path(
        "admin/contract-templates/<uuid:template_id>/retire", RetireTemplateView.as_view(), name="legal-template-retire"
    ),
    path("contracts/<uuid:contract_id>/draft", DraftView.as_view(), name="legal-draft"),
    path("contracts/<uuid:contract_id>/draft/clauses", DraftClausesView.as_view(), name="legal-draft-clauses"),
    path("contracts/<uuid:contract_id>/versions", DraftVersionsView.as_view(), name="legal-draft-versions"),
    path("contracts/<uuid:contract_id>/pdf", DraftPdfView.as_view(), name="legal-pdf"),
    path("contracts/<uuid:contract_id>/draft/approve", DraftDecisionView.as_view(), name="legal-draft-approve"),
    path(
        "contracts/<uuid:contract_id>/draft/request-changes",
        RequestChangesView.as_view(),
        name="legal-draft-changes",
    ),
    path("contracts/<uuid:contract_id>/send", SendView.as_view(), name="legal-send"),
    path("contracts/<uuid:contract_id>/signing-url", SigningUrlView.as_view(), name="legal-signing-url"),
    path("contracts/<uuid:contract_id>/signatures", SignaturesView.as_view(), name="legal-signatures"),
    path("contracts/<uuid:contract_id>/signed-pdf", SignedPdfView.as_view(), name="legal-signed-pdf"),
    path("webhooks/esign", WebhookView.as_view(), name="legal-esign-webhook"),
]
