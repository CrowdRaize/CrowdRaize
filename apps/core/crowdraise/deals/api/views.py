from typing import Any, cast

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import HasRole, IsActiveUser
from crowdraise.deals import agent, messages, positions, room, services, summary, term_service, terms, termsheet
from crowdraise.deals import serializers as s
from crowdraise.deals.api import internal
from crowdraise.deals.models import Deal
from crowdraise.platform.errors import DomainError
from crowdraise.platform.pagination import CursorPagination
from crowdraise.platform.throttling import AIUserThrottle, GlobalUserThrottle

PARTICIPANT_ROLES = HasRole("founder", "investor")
INVESTOR = HasRole("investor")


def _error(code: str, message: str) -> OpenApiExample:
    return OpenApiExample(code, value={"error": {"code": code, "message": message, "details": {}}}, response_only=True)


class DealListCreateView(ListAPIView[Deal]):
    serializer_class = s.DealSerializer

    def get_permissions(self) -> list[BasePermission]:
        role = INVESTOR if self.request.method == "POST" else PARTICIPANT_ROLES
        return [IsActiveUser(), role()]

    def get_serializer_context(self) -> dict[str, Any]:
        return {**super().get_serializer_context(), "user": self.request.user}

    def get_queryset(self) -> QuerySet[Deal]:
        query = s.DealListQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        return services.list_for_user(
            cast("User", self.request.user), role=data.get("role"), statuses=data.get("status")
        )

    @extend_schema(
        operation_id="deals_list",
        parameters=[
            OpenApiParameter("role", str, description="founder | investor: filter by the caller's side."),
            OpenApiParameter("status", str, description="Comma-separated deal statuses."),
        ],
        responses=s.DealSerializer(many=True),
        examples=[s.DEAL_EXAMPLE, _error("validation_error", "Unknown status: nope.")],
    )
    def get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return super().get(request, *args, **kwargs)

    @extend_schema(
        operation_id="deals_create",
        request=s.DealCreateSerializer,
        responses={200: s.DealDetailSerializer, 201: s.DealDetailSerializer},
        examples=[
            s.DEAL_DETAIL_EXAMPLE,
            _error("not_found", "Not found."),
            _error("startup_not_open", "This startup is not open for new deals."),
            _error("forbidden_role", "You do not have the role required for this action."),
        ],
    )
    def post(self, request: Request) -> Response:
        body = s.DealCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        deal, created = services.create_or_get(cast("User", request.user), body.validated_data["startup_id"])
        deal = services.annotated(cast("User", request.user), deal.pk)
        data = s.DealDetailSerializer(deal, context={"user": request.user}).data
        return Response(data, status=201 if created else 200)


class DealDetailView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deals_retrieve",
        responses=s.DealDetailSerializer,
        examples=[s.DEAL_DETAIL_EXAMPLE, _error("not_found", "Not found.")],
    )
    def get(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.annotated(user, services.for_participant(user, deal_id).pk)
        return Response(s.DealDetailSerializer(deal, context={"user": request.user}).data)


class DealAbandonView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deals_abandon",
        request=s.AbandonSerializer,
        responses=s.DealDetailSerializer,
        examples=[
            s.DEAL_DETAIL_EXAMPLE,
            _error("illegal_transition", "A deal cannot move from abandoned to abandoned."),
            _error("deal_has_active_contract", "This deal cannot be abandoned."),
            _error("not_found", "Not found."),
        ],
    )
    def post(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.AbandonSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        deal = services.abandon(user, deal, body.validated_data["reason"])
        return Response(s.DealDetailSerializer(deal, context={"user": user}).data)


_MESSAGE_EXAMPLE = OpenApiExample(
    "Message",
    value={
        "id": "9c1f0e0e-7a5e-4f43-9d52-1b1c0a1f8e22",
        "deal_id": "3f0c1f0e-7a5e-4f43-9d52-1b1c0a1f8e11",
        "seq": 1,
        "sender_kind": "investor",
        "sender_id": "5a1d2c34-0000-4000-8000-000000000003",
        "body": "Hi, I like the pitch. Can we talk about the valuation?",
        "client_id": "0b6c8a52-1111-4222-8333-444455556666",
        "meta": {},
        "hidden": False,
        "created_at": "2026-12-07T10:00:00Z",
    },
    response_only=True,
)


class DealMessagesView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_messages_list",
        parameters=[
            OpenApiParameter("after_seq", int, description="Messages with seq greater than this."),
            OpenApiParameter("before_seq", int, description="Messages with seq lower than this."),
            OpenApiParameter("limit", int, description="1 to 200, default 200."),
        ],
        responses=s.HistorySerializer,
        examples=[
            _error("validation_error", "Use either after_seq or before_seq, not both."),
            _error("not_found", "Not found."),
        ],
    )
    def get(self, request: Request, deal_id: str) -> Response:
        deal = services.for_participant(cast("User", request.user), deal_id)
        query = s.HistoryQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        return Response(
            messages.history(
                deal, after_seq=data.get("after_seq"), before_seq=data.get("before_seq"), limit=data["limit"]
            )
        )

    @extend_schema(
        operation_id="deal_messages_send",
        request=s.SendMessageSerializer,
        responses={200: s.MessageSerializer, 201: s.MessageSerializer},
        examples=[
            _MESSAGE_EXAMPLE,
            _error("deal_read_only", "This deal was abandoned and is read-only."),
            _error("rate_limited", "Too many requests."),
            _error("validation_error", "Invalid request."),
        ],
    )
    def post(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.SendMessageSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        message, created = messages.send(user, deal, body.validated_data["body"], body.validated_data["client_id"])
        return Response(messages.render(message), status=201 if created else 200)


class DealReadView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_read",
        request=internal.ReadSerializer,
        responses={204: None},
        examples=[_error("validation_error", "Must be between 0 and 3."), _error("not_found", "Not found.")],
    )
    def post(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = internal.ReadSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        room.mark_read(deal, str(services.party_of(user, deal)), body.validated_data["seq"])
        return Response(status=204)


_TERM_EXAMPLE = OpenApiExample(
    "Term",
    value={
        "key": "equity_pct",
        "label": "Equity offered",
        "value": "12.50",
        "state": "pending",
        "version": 1,
        "proposed_by": "investor",
        "founder_agreed": False,
        "investor_agreed": False,
        "discussion_count": 0,
        "updated_at": "2026-12-07T10:00:00Z",
    },
    response_only=True,
)


class DealTermsView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_terms_list", responses=s.TermListSerializer, examples=[_error("not_found", "Not found.")]
    )
    def get(self, request: Request, deal_id: str) -> Response:
        deal = services.for_participant(cast("User", request.user), deal_id)
        return Response(term_service.list_terms(deal))

    @extend_schema(
        operation_id="deal_terms_propose",
        request=s.TermWriteSerializer,
        responses={200: s.TermSerializer, 201: s.TermSerializer},
        examples=[
            _TERM_EXAMPLE,
            _error("term_invalid", "The term value is not valid."),
            _error("term_not_in_template", "This term is not part of the contract template."),
            _error("version_conflict", "This record was changed by someone else. Reload and try again."),
            _error("deal_locked", "Terms can no longer be changed on this deal."),
        ],
    )
    def post(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.TermWriteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        term, created = term_service.propose_or_change(
            deal,
            key=body.validated_data["key"],
            value=body.validated_data["value"],
            base_version=body.validated_data.get("base_version"),
            proposed_by=str(services.party_of(user, deal)),
            actor=user,
        )
        return Response(term_service.shape(term), status=201 if created else 200)


class DealTermView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_terms_remove",
        parameters=[OpenApiParameter("base_version", int, required=True)],
        responses={204: None},
        examples=[
            _error("version_conflict", "This record was changed by someone else. Reload and try again."),
            _error("deal_locked", "Terms can no longer be changed on this deal."),
            _error("not_found", "Not found."),
        ],
    )
    def delete(self, request: Request, deal_id: str, key: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        raw = request.query_params.get("base_version")
        if raw is not None and not raw.isdigit():
            raise ValidationError({"base_version": ["Must be a whole number."]})
        term_service.remove(deal, key=key, base_version=int(raw) if raw else None, actor=user)
        return Response(status=204)


class DealAllowedTermsView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_terms_allowed",
        parameters=[OpenApiParameter("instrument", str, description="Defaults to the deal's instrument term.")],
        responses=s.AllowedTermsSerializer,
        examples=[
            OpenApiExample(
                "Allowed",
                value={
                    "mode": "template_only",
                    "instrument": "safe",
                    "allowed_term_keys": ["instrument", "investment_amount", "valuation_cap", "discount_pct"],
                    "source": "default",
                },
                response_only=True,
            )
        ],
    )
    def get(self, request: Request, deal_id: str) -> Response:
        deal = services.for_participant(cast("User", request.user), deal_id)
        instrument = request.query_params.get("instrument") or None
        if instrument is not None and instrument not in terms.INSTRUMENTS:
            raise ValidationError({"instrument": ["Unknown instrument."]})
        return Response(term_service.allowed_keys(deal, instrument))


class DealTermAgreeView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_terms_agree",
        request=s.AgreeSerializer,
        responses=s.TermSerializer,
        examples=[
            _TERM_EXAMPLE,
            _error("version_conflict", "This record was changed by someone else. Reload and try again."),
            _error("deal_locked", "Terms can no longer be changed on this deal."),
            _error("not_found", "Not found."),
        ],
    )
    def post(self, request: Request, deal_id: str, key: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.AgreeSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        term = term_service.agree(
            deal,
            party=str(services.party_of(user, deal)),
            actor=user,
            key=key,
            version=body.validated_data["version"],
        )
        return Response(term_service.shape(term))


_POSITIONS_EXAMPLE = OpenApiExample(
    "Own positions",
    value={
        "positions": [
            {"term_key": "equity_pct", "limit_value": "15", "direction": "max", "updated_at": "2026-12-07T10:00:00Z"}
        ],
        "numeric_term_keys": ["investment_amount", "pre_money_valuation", "equity_pct"],
    },
    response_only=True,
)


class DealPositionsView(APIView):
    """The caller's own private positions. Nothing here ever returns the other party's rows (SEC-3)."""

    permission_classes = [IsActiveUser]

    def _respond(self, deal: Any, party: str) -> Response:
        return Response(positions.own_view(deal, party), headers={"Cache-Control": "private, no-store"})

    @extend_schema(
        operation_id="deal_positions_get",
        responses=s.PositionsSerializer,
        examples=[_POSITIONS_EXAMPLE, _error("not_found", "Not found.")],
    )
    def get(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        return self._respond(deal, str(services.party_of(user, deal)))

    @extend_schema(
        operation_id="deal_positions_put",
        request=s.PositionsWriteSerializer,
        responses=s.PositionsSerializer,
        examples=[
            _POSITIONS_EXAMPLE,
            _error("deal_locked", "Positions can no longer be changed on this deal."),
            _error("validation_error", "Invalid request."),
        ],
    )
    def put(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.PositionsWriteSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        party = str(services.party_of(user, deal))
        positions.replace_for_party(deal, party, user, [dict(i) for i in body.validated_data["positions"]])
        return self._respond(deal, party)


_OUTPUT_EXAMPLE = OpenApiExample(
    "Agent output",
    value={
        "id": "7d1f0e0e-7a5e-4f43-9d52-1b1c0a1f8e33",
        "run_id": "2b6c8a52-1111-4222-8333-444455556666",
        "kind": "suggestion",
        "content": {"text": "Could we talk through the milestone dates?", "rationale": "Milestones are still open."},
        "status": "shown",
        "ai_generated": True,
        "ai_model": "claude-sonnet-5-5",
        "ai_prompt_version": "deal_agent@v1",
        "advisory_scope": "information_only",
        "created_at": "2026-12-07T10:00:00Z",
        "used_at": None,
    },
    response_only=True,
)


class DealAgentView(APIView):
    """Ask the caller's private agent. The answer arrives on the party channel and in `agent/outputs`."""

    permission_classes = [IsActiveUser]
    throttle_classes = [GlobalUserThrottle, AIUserThrottle]

    @extend_schema(
        operation_id="deal_agent_run",
        request=s.AgentRunSerializer,
        responses={202: None},
        examples=[
            OpenApiExample(
                "Queued",
                value={"run_id": "2b6c8a52-1111-4222-8333-444455556666", "status": "queued"},
                response_only=True,
            ),
            _error("agent_busy", "The agent is already working on this deal."),
            _error("agent_daily_limit", "The daily limit of agent runs is reached."),
            _error("deal_locked", "The agent cannot run on this deal now."),
        ],
    )
    def post(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.AgentRunSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        run = agent.request_run(
            user,
            deal,
            str(services.party_of(user, deal)),
            focus=agent.validate_focus(body.validated_data.get("focus")),
            trigger="on_demand",
        )
        assert run is not None  # noqa: S101 - on-demand requests raise instead of skipping
        return Response({"run_id": str(run.pk), "status": "queued"}, status=202)


class DealAgentOutputsView(ListAPIView[Any]):
    """The caller's own agent outputs, newest first. Never the other party's."""

    permission_classes = [IsActiveUser]
    pagination_class = CursorPagination

    @extend_schema(
        operation_id="deal_agent_outputs",
        parameters=[
            OpenApiParameter("run_id", str),
            OpenApiParameter("kind", str),
            OpenApiParameter("status", str),
        ],
        responses=s.AgentOutputSerializer(many=True),
        examples=[_OUTPUT_EXAMPLE, _error("not_found", "Not found.")],
    )
    def get(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        query = s.AgentOutputQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        queryset = agent.outputs_for_party(deal, str(services.party_of(user, deal)))
        for name, value in query.validated_data.items():
            queryset = queryset.filter(**{"run_id" if name == "run_id" else name: value})
        paginator = CursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        response = paginator.get_paginated_response([agent.shape(o) for o in page or []])
        response["Cache-Control"] = "private, no-store"
        return response


class DealAgentOutputActionView(APIView):
    permission_classes = [IsActiveUser]
    action = ""

    @extend_schema(
        operation_id="deal_agent_output_action",
        request=None,
        responses=s.AgentOutputSerializer,
        examples=[
            _OUTPUT_EXAMPLE,
            _error("output_not_actionable", "Only a suggestion can be used."),
            _error("illegal_transition", "A dismissed suggestion cannot be used."),
            _error("not_found", "Not found."),
        ],
    )
    def post(self, request: Request, deal_id: str, output_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        if self.action == "use":
            output = agent.use(user, deal, output_id)
            return Response({"id": str(output.pk), "status": "used", "text": output.content.get("text", "")})
        output = agent.dismiss(user, deal, output_id)
        return Response({"id": str(output.pk), "status": "dismissed"})


class DealAgentOutputUseView(DealAgentOutputActionView):
    action = "use"


class DealAgentOutputDismissView(DealAgentOutputActionView):
    action = "dismiss"


class DealTermSheetView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_termsheet", responses=s.TermSheetSerializer, examples=[_error("not_found", "Not found.")]
    )
    def get(self, request: Request, deal_id: str) -> Response:
        deal = services.for_participant(cast("User", request.user), deal_id)
        return Response(termsheet.build(deal))


def _version(raw: str) -> int:
    if not raw.isdecimal() or int(raw) < 1:
        raise DomainError("not_found", "Not found.", 404)
    return int(raw)


class DealSummaryView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_summary_get",
        parameters=[OpenApiParameter("version", int, required=False)],
        responses=s.SummarySerializer,
        examples=[_error("not_found", "Not found.")],
    )
    def get(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        query = s.SummaryQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        row = summary.summary_for(deal, query.validated_data.get("version"))
        return Response(summary.shape(row, services.party_of(user, deal)))

    @extend_schema(
        operation_id="deal_summary_create",
        request=None,
        responses={200: s.SummarySerializer, 201: s.SummarySerializer},
        examples=[
            _error("summary_invalid", "Confirm every required term before finalising the deal."),
            _error("deal_locked", "This deal can no longer be finalised."),
            _error("rate_limited", "Too many summaries today."),
        ],
    )
    def post(self, request: Request, deal_id: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        row, created, fill = summary.create(user, deal)
        data = summary.shape(row, services.party_of(user, deal))
        data["ai_fill"] = fill
        return Response(data, status=201 if created else 200)


class DealSummaryConfirmView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_summary_confirm",
        request=None,
        responses=s.SummarySerializer,
        examples=[
            _error("version_conflict", "This record was changed by someone else. Reload and try again."),
            _error("review_pending", "The review is still running. Try again in a moment."),
            _error("summary_invalid", "The summary has issues to resolve."),
        ],
    )
    def post(self, request: Request, deal_id: str, version: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        row = summary.confirm(user, deal, _version(version))
        return Response(summary.shape(row, services.party_of(user, deal)))


class DealSummaryRequestChangesView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(
        operation_id="deal_summary_request_changes",
        request=s.RequestChangesSerializer,
        responses=s.SummarySerializer,
        examples=[_error("version_conflict", "This record was changed by someone else. Reload and try again.")],
    )
    def post(self, request: Request, deal_id: str, version: str) -> Response:
        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.RequestChangesSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        row = summary.request_changes(user, deal, _version(version), body.validated_data["message"])
        return Response(summary.shape(row, services.party_of(user, deal)))


class DealOffersView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(operation_id="deal_offers_list", responses={200: dict})
    def get(self, request: Request, deal_id: str) -> Response:
        from crowdraise.deals import offers

        deal = services.for_participant(cast("User", request.user), deal_id)
        return Response(offers.list_offers(deal))

    @extend_schema(operation_id="deal_offers_create", request=s.DealOfferCreateSerializer, responses={201: dict})
    def post(self, request: Request, deal_id: str) -> Response:
        from crowdraise.deals import offers

        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        body = s.DealOfferCreateSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        row = offers.submit_offer(
            user,
            deal,
            investment_amount_minor=body.validated_data["investment_amount_minor"],
            equity_pct=body.validated_data.get("equity_pct"),
            note=body.validated_data.get("note", ""),
        )
        return Response({"offer": offers.shape_offer(row)}, status=201)


class DealOfferRespondView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(operation_id="deal_offer_respond", request=s.DealOfferRespondSerializer, responses={200: dict})
    def post(self, request: Request, deal_id: str, offer_id: str) -> Response:
        from uuid import UUID

        from crowdraise.deals import offers

        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        try:
            oid = UUID(str(offer_id))
        except ValueError:
            raise DomainError("not_found", "Offer not found.", 404) from None
        body = s.DealOfferRespondSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        row = offers.respond_offer(
            user,
            deal,
            oid,
            action=body.validated_data["action"],
            rejection_reason=body.validated_data.get("rejection_reason", ""),
            investment_amount_minor=body.validated_data.get("investment_amount_minor"),
            equity_pct=body.validated_data.get("equity_pct"),
            note=body.validated_data.get("note", ""),
        )
        return Response({"offer": offers.shape_offer(row)})


class DealFinalizeView(APIView):
    permission_classes = [IsActiveUser]

    @extend_schema(operation_id="deal_finalize", request=None, responses={200: dict})
    def post(self, request: Request, deal_id: str) -> Response:
        from crowdraise.deals import offers

        user = cast("User", request.user)
        deal = services.for_participant(user, deal_id)
        return Response(offers.finalize_deal(user, deal))
