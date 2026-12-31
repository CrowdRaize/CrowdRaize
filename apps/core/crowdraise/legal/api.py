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
from crowdraise.contracts.models import Contract
from crowdraise.contracts.selectors import admin_areas, for_participant, party_of
from crowdraise.files import storage
from crowdraise.legal import briefing, drafts, records, review, signing
from crowdraise.legal.boldsign import InvalidSignature, parse_webhook
from crowdraise.legal.models import ContractVersion, DealRecord, ESignEnvelope
from crowdraise.legal.risk_api import (
    JobStartedSerializer,
    LabelsSerializer,
    RiskQuestionView,
    RiskView,
    errors,
)
from crowdraise.legal.template_api import (
    AdminTemplateApproveView,
    AdminTemplatesView,
    AdminTemplateVersionsView,
    AdminTemplateView,
    PublicTemplatesView,
)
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
    clauses = serializers.ListField(child=ClauseInput(), min_length=1, max_length=30)
    change_summary = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class DraftGenerateInput(serializers.Serializer[Any]):
    regenerate = serializers.BooleanField(required=False, default=False)


class DeadlineSerializer(serializers.Serializer[Any]):
    label = serializers.CharField()  # type: ignore[assignment]  # name fixed by the API
    date = serializers.CharField()


class BriefingSerializer(LabelsSerializer):
    contract_id = serializers.UUIDField()
    contract_version = serializers.IntegerField()
    party = serializers.CharField()
    protections = serializers.ListField(child=serializers.CharField())
    obligations = serializers.ListField(child=serializers.CharField())
    risks = serializers.ListField(child=serializers.CharField())
    deadlines = DeadlineSerializer(many=True)
    scenarios = serializers.ListField(child=serializers.DictField(child=serializers.CharField()))
    plain_text = serializers.CharField()
    reading_ease = serializers.FloatField()
    readability_ok = serializers.BooleanField()
    created_at = serializers.DateTimeField()


class RecordSignatureSerializer(serializers.Serializer[Any]):
    party = serializers.CharField()
    signed_at = serializers.CharField(allow_null=True)


class RecordSerializer(serializers.Serializer[Any]):
    id = serializers.UUIDField()
    contract_id = serializers.UUIDField()
    deal_id = serializers.UUIDField()
    summary_version = serializers.IntegerField()
    contract_version = serializers.IntegerField()
    contract_version_sha256 = serializers.CharField()
    summary_snapshot = serializers.DictField()
    template = serializers.DictField(allow_null=True)
    fees = serializers.DictField()
    signatures = RecordSignatureSerializer(many=True)
    signed_pdf_sha256 = serializers.CharField()
    envelope_id = serializers.CharField()
    created_at = serializers.DateTimeField()
    immutable = serializers.BooleanField()
    legal_disclaimer = serializers.BooleanField()
    disclaimer = serializers.CharField()


class SigningUrlInput(serializers.Serializer[Any]):
    return_url = serializers.CharField(max_length=2048)


def _user(request: Request) -> User:
    return cast("User", request.user)


def _draft(version: ContractVersion | None) -> dict[str, Any]:
    if version is None or version.superseded_at is not None:
        return {"status": "none"}
    return {"status": "ready", **drafts.version_shape(version)}


class PdfQuery(serializers.Serializer[Any]):
    version = serializers.IntegerField(min_value=1, required=False)
    signed = serializers.BooleanField(required=False, default=False)


def _readable(user: User, contract_id: UUID) -> Contract:
    """The contract for its parties and for admins with the `contracts` area. Everyone else gets 404."""
    contract = for_participant(user, contract_id)
    if party_of(user, contract) is None and "contracts" not in admin_areas(user):
        raise DomainError("not_found", "Not found.", 404)
    return contract


def _record(contract: Contract) -> DealRecord:
    record = DealRecord.objects.select_related("signed_pdf").filter(contract=contract).first()
    if record is None:
        raise DomainError("not_found", "This contract has no signed record yet.", 404)
    return record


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
        contract = _readable(user, contract_id)
        query = PdfQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        if query.validated_data["signed"]:
            record = _record(contract)
            url, expires = storage.presign_download(record.signed_pdf, user)
            return Response(
                {
                    "version": record.contract_version,
                    "url": url,
                    "expires_at": expires,
                    "sha256": record.signed_pdf_sha256,
                    "signed": True,
                }
            )
        number = query.validated_data.get("version")
        version = drafts.latest(contract)
        if number is not None:
            version = ContractVersion.objects.filter(contract=contract, number=number).first()
            if version is None:
                raise DomainError("not_found", "Not found.", 404)
        if version is None:
            raise DomainError("draft_not_ready", "There is no current draft PDF.", 404)
        url, expires = storage.presign_download(version.pdf_document, user)
        return Response(
            {
                "version": version.number,
                "url": url,
                "expires_at": expires,
                "pdf_sha256": version.pdf_sha256,
                "sha256": version.pdf_sha256,
            }
        )


class DraftReviewView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="legal_review_restart",
        summary="Start the AI review of the current draft again after it failed",
        request=None,
        responses={202: JobStartedSerializer, **errors("not_found", "not_draft", "already_reviewed")},
    )
    def post(self, request: Request, contract_id: UUID) -> Response:
        job = review.restart(_user(request), contract_id)
        return Response({"job_id": job.pk, "status": job.status}, status=202)


class BriefingView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="legal_briefing_get",
        summary="Your own private briefing on the contract",
        responses={200: BriefingSerializer, **errors("not_found")},
    )
    def get(self, request: Request, contract_id: UUID) -> Response:
        return Response(BriefingSerializer(briefing.get(_user(request), contract_id)).data)


class RecordView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="legal_record_get",
        summary="The permanent record of the signed deal",
        responses={200: RecordSerializer, **errors("not_found")},
    )
    def get(self, request: Request, contract_id: UUID) -> Response:
        return Response(RecordSerializer(records.shape(_record(_readable(_user(request), contract_id)))).data)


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
    path("contracts/<uuid:contract_id>/draft/review", DraftReviewView.as_view(), name="contract-draft-review"),
    path("contracts/<uuid:contract_id>/briefing", BriefingView.as_view(), name="contract-briefing"),
    path("contracts/<uuid:contract_id>/record", RecordView.as_view(), name="contract-record"),
    path("contract-templates", PublicTemplatesView.as_view(), name="contract-templates"),
    path("admin/contract-templates", AdminTemplatesView.as_view(), name="admin-contract-templates"),
    path("admin/contract-templates/<uuid:template_id>", AdminTemplateView.as_view(), name="admin-contract-template"),
    path(
        "admin/contract-templates/<uuid:template_id>/versions",
        AdminTemplateVersionsView.as_view(),
        name="admin-contract-template-versions",
    ),
    path(
        "admin/contract-templates/<uuid:template_id>/versions/<int:version>/approve",
        AdminTemplateApproveView.as_view(),
        name="admin-contract-template-approve-version",
    ),
    path("deals/<uuid:deal_id>/legal/risk", RiskView.as_view(), name="legal-risk"),
    path("deals/<uuid:deal_id>/legal/risk/questions", RiskQuestionView.as_view(), name="legal-risk-questions"),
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
