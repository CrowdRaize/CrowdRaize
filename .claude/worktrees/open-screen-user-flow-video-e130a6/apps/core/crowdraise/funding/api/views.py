from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from django.conf import settings
from django.utils import timezone
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from crowdraise import contracts, ledger
from crowdraise.accounts.models import User
from crowdraise.auth.models import effective_permissions
from crowdraise.auth.permissions import IsActiveUser, admin_profile_of
from crowdraise.auth.serializers import error_example, error_response
from crowdraise.contracts import constants as cc
from crowdraise.contracts.models import Contract
from crowdraise.funding import constants as c
from crowdraise.funding import fees, services
from crowdraise.funding.api import serializers as s
from crowdraise.funding.models import FundingPhase, HeldPayment, Refund
from crowdraise.onboarding.eligibility import require_accreditation, require_financial_eligibility
from crowdraise.platform.errors import DomainError
from crowdraise.platform.idempotency import idempotent
from crowdraise.platform.throttling import GlobalUserThrottle

_CONTRACT = "6f1c2a4e-9d3b-4c1a-8e2f-1a2b3c4d5e6f"


def _not_found() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def _readable_contract(user: User, contract_id: str) -> Contract:
    """The contract for a party to it, or an admin with the contracts or monitoring permission; else 404."""
    try:
        return contracts.for_participant(user, contract_id, allow_admin=False)
    except DomainError as exc:
        if exc.code != "not_found":
            raise
    profile = admin_profile_of(user)
    if (
        profile is None
        or profile.deactivated_at is not None
        or not (effective_permissions(profile) & c.ADMIN_READ_AREAS)
    ):
        raise _not_found()
    try:
        pk = UUID(str(contract_id))
    except ValueError:
        raise _not_found() from None
    contract = Contract.objects.filter(pk=pk).first()
    if contract is None:
        raise _not_found()
    return contract


def _body(contract: Contract) -> dict[str, Any]:
    held = HeldPayment.objects.select_related("ledger_account").filter(contract_id=contract.pk).first()
    ready = held is not None and held.status != c.CREATING and held.ledger_account is not None
    balance = ledger.balance(held.ledger_account) if ready and held and held.ledger_account else 0
    return {
        "contract_id": contract.pk,
        "balance_minor": balance,
        "currency": held.currency if held else contract.currency,
        "status": c.CLOSED if held is not None and held.status == c.CLOSED else c.OPEN,
        "ready": ready,
    }


_ERRORS: dict[str, tuple[str, str, int, dict[str, Any]]] = {
    "held_payments_disabled": ("held_payments_disabled", "Payments aren't switched on yet.", 409, {}),
    "contract_on_hold": ("contract_on_hold", "This contract is on hold.", 409, {}),
    "held_payment_missing": (
        "held_payment_missing",
        "The held payment for this contract is not ready yet.",
        409,
        {},
    ),
    "phase_not_open": (
        "phase_not_open",
        "This payment can't be made yet.",
        409,
        {"opens_at": "2027-03-08T23:59:59Z"},
    ),
    "invalid_status_transition": (
        "invalid_status_transition",
        "Funding instructions can't be issued while this is paid.",
        409,
        {"status": "paid"},
    ),
    "method_not_allowed": ("method_not_allowed", "Investments can only be paid by ACH bank debit.", 422, {}),
    "accreditation_required": (
        "accreditation_required",
        "You need a current accredited-investor verification to sign or fund.",
        403,
        {"status": "expired", "expires_at": "2027-01-01T00:00:00Z"},
    ),
    "country_required": (
        "country_required",
        "Add your country in your profile to use payments and investments.",
        403,
        {"country": None, "supported_countries": ["US"]},
    ),
    "country_not_supported": (
        "country_not_supported",
        "Investing and fundraising on CrowdRaise are currently available to US residents only.",
        403,
        {"country": "GB", "supported_countries": ["US"]},
    ),
    "state_required": (
        "state_required",
        "Add your US state in your profile to continue.",
        403,
        {"country": "US", "supported_countries": ["US"]},
    ),
    "forbidden_role": ("forbidden_role", "Only the contract's investor can fund it.", 403, {}),
    "not_found": ("not_found", "Not found.", 404, {}),
    "idempotency_key_required": (
        "idempotency_key_required",
        "The Idempotency-Key header is required.",
        400,
        {},
    ),
}


def _error_responses(*codes: str) -> dict[int, OpenApiResponse]:
    """One documented error response per status, each with an example for every listed code."""
    by_status: dict[int, list[OpenApiExample]] = {}
    for code in codes:
        name, message, status, details = _ERRORS[code]
        by_status.setdefault(status, []).append(error_example(name, message, details, str(status)))
    return {status: error_response(f"{status} error.", *examples) for status, examples in sorted(by_status.items())}


class HeldPaymentView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="contracts_held_payment",
        summary="The contract's held payment (FUND-S01)",
        description=(
            "Where the investor's money for this contract sits until a milestone is released, with its balance from "
            "the ledger. `ready` is false while the processor account is being opened (and before AWAITING_FUNDING); "
            "refetch on the `held_payment.created` push. Founder, investor, or an admin with the contracts or "
            "monitoring permission; everyone else gets 404."
        ),
        responses={200: s.HeldPaymentSerializer, **_error_responses("not_found")},
        examples=[
            OpenApiExample(
                "ready",
                value={
                    "contract_id": _CONTRACT,
                    "balance_minor": 10000000,
                    "currency": "USD",
                    "status": "open",
                    "ready": True,
                },
                response_only=True,
                status_codes=["200"],
            ),
            OpenApiExample(
                "not_ready",
                value={
                    "contract_id": _CONTRACT,
                    "balance_minor": 0,
                    "currency": "USD",
                    "status": "open",
                    "ready": False,
                },
                response_only=True,
                status_codes=["200"],
            ),
            OpenApiExample(
                "closed",
                value={
                    "contract_id": _CONTRACT,
                    "balance_minor": 0,
                    "currency": "USD",
                    "status": "closed",
                    "ready": True,
                },
                response_only=True,
                status_codes=["200"],
            ),
        ],
    )
    def get(self, request: Request, contract_id: str) -> Response:
        contract = _readable_contract(cast("User", request.user), contract_id)
        return Response(s.HeldPaymentSerializer(_body(contract)).data)


# --- FUND-F04: phases and funding instructions -------------------------------------------------------------------


def _phase_row(phase: FundingPhase, *, show_blocked: bool) -> dict[str, Any]:
    return {
        "seq": phase.seq,
        "amount_minor": phase.amount_minor,
        "investor_fee_minor": phase.investor_fee_minor,
        "processing_cost_minor": phase.processing_cost_minor,
        "total_charged_minor": phase.total_charged_minor,
        "amount_due_minor": phase.amount_due_minor,
        "currency": phase.currency,
        "due_at": phase.due_at,
        "opens_at": phase.opens_at,
        "grace_ends_at": phase.due_at + timedelta(days=settings.FUNDING_GRACE_DAYS),
        "status": phase.status,
        "payment_started_at": phase.payment_started_at,
        "paid_at": phase.paid_at,
        "failure_reason": phase.failure_reason or None,
        "failure_kind": phase.failure_kind,
        "blocked_reason": (phase.blocked_reason or None) if show_blocked else None,
        "refunded_minor": phase.refunded_minor,
    }


_PHASE_EXAMPLE = {
    "seq": 1,
    "amount_minor": 10000000,
    "investor_fee_minor": 100000,
    "processing_cost_minor": 500,
    "total_charged_minor": 10100000,
    "amount_due_minor": 10100500,
    "currency": "USD",
    "due_at": "2027-03-15T23:59:59Z",
    "opens_at": "2027-03-01T10:00:00Z",
    "grace_ends_at": "2027-03-22T23:59:59Z",
    "status": "instructions_sent",
    "payment_started_at": None,
    "paid_at": None,
    "failure_reason": None,
    "failure_kind": None,
    "blocked_reason": None,
    "refunded_minor": 0,
}


class PhaseListView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="contracts_phases_list",
        summary="The contract's funding phases (FUND-S01)",
        description=(
            "Every payment the investor owes for this contract, oldest first (at most a dozen, so `next_cursor` is "
            "always null). Founder, investor, or an admin with the contracts or monitoring permission; others 404. "
            "`blocked_reason` is filled for the investor only."
        ),
        responses={200: s.PhaseListSerializer, **_error_responses("not_found")},
        examples=[
            OpenApiExample(
                "phases",
                value={"results": [_PHASE_EXAMPLE], "next_cursor": None},
                response_only=True,
                status_codes=["200"],
            ),
        ],
    )
    def get(self, request: Request, contract_id: str) -> Response:
        user = cast("User", request.user)
        contract = _readable_contract(user, contract_id)
        rows = FundingPhase.objects.filter(contract=contract).order_by("seq")
        show = user.pk == contract.investor_id
        return Response({"results": [_phase_row(p, show_blocked=show) for p in rows], "next_cursor": None})


def _investor_phase(user: User, contract_id: str, seq: str) -> FundingPhase:
    """The phase, for the contract's investor only: founder 403 `forbidden_role`, anyone else 404."""
    contract = contracts.for_participant(user, contract_id, allow_admin=False)
    if contract.investor_id != user.pk:
        raise DomainError("forbidden_role", "Only the contract's investor can fund it.", 403)
    try:
        number = int(seq)
    except ValueError:
        raise _not_found() from None
    phase = FundingPhase.objects.filter(contract=contract, seq=number).select_related("contract").first()
    if phase is None:
        raise _not_found()
    return phase


def _instructions(phase: FundingPhase) -> dict[str, Any]:
    live = (
        phase.status in c.PAYABLE_WITH_REQUEST
        and bool(phase.checkout_url)
        and phase.request_expires_at is not None
        and phase.request_expires_at > timezone.now()
    )
    return {
        "phase_seq": phase.seq,
        "phase_amount_minor": phase.amount_minor,
        "platform_fee_minor": phase.investor_fee_minor,
        "processing_cost_minor": phase.processing_cost_minor,
        "total_charged_minor": phase.total_charged_minor,
        "amount_due_minor": phase.amount_due_minor,
        "platform_fee_investor_pct": f"{fees.rates_for(phase.contract).investor_pct:.2f}",
        "currency": phase.currency,
        "due_at": phase.due_at,
        "checkout_url": phase.checkout_url if live else None,
        "expires_at": phase.request_expires_at if live else None,
        "payment_methods": list(c.PAYMENT_METHODS),
        "status": phase.status,
    }


_INSTRUCTIONS_EXAMPLE = {
    "phase_seq": 1,
    "phase_amount_minor": 10000000,
    "platform_fee_minor": 100000,
    "processing_cost_minor": 500,
    "total_charged_minor": 10100000,
    "amount_due_minor": 10100500,
    "platform_fee_investor_pct": "1.00",
    "currency": "USD",
    "due_at": "2027-03-15T23:59:59Z",
    "checkout_url": "https://checkout.example.com/pay/pr_1",
    "expires_at": "2027-03-02T10:00:00Z",
    "payment_methods": ["us_bank_account"],
    "status": "instructions_sent",
}
_READ_ERRORS = (
    "accreditation_required",
    "country_required",
    "country_not_supported",
    "state_required",
    "forbidden_role",
    "not_found",
)


class FundingInstructionsView(APIView):
    """Read or (re)issue the ACH payment request of one phase. Investments are paid by ACH bank debit only."""

    permission_classes = [IsActiveUser, require_financial_eligibility, require_accreditation]
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="contracts_phase_funding_instructions",
        summary="Funding instructions of one phase (FUND-S08)",
        description=(
            "What to pay for this phase and the hosted checkout link. No side effects: `checkout_url` and "
            "`expires_at` are null until instructions are issued (or after the request expired). Investor only."
        ),
        responses={200: s.FundingInstructionsSerializer, **_error_responses(*_READ_ERRORS)},
        examples=[
            OpenApiExample("instructions", value=_INSTRUCTIONS_EXAMPLE, response_only=True, status_codes=["200"]),
            OpenApiExample(
                "scheduled",
                value={**_INSTRUCTIONS_EXAMPLE, "checkout_url": None, "expires_at": None, "status": "scheduled"},
                response_only=True,
                status_codes=["200"],
            ),
        ],
    )
    def get(self, request: Request, contract_id: str, seq: str) -> Response:
        phase = _investor_phase(cast("User", request.user), contract_id, seq)
        return Response(s.FundingInstructionsSerializer(_instructions(phase)).data)

    @extend_schema(
        operation_id="contracts_phase_funding_instructions_issue",
        summary="Issue funding instructions for one phase",
        description=(
            "Creates (or reuses, while it has more than 5 minutes left) the phase's ACH payment request and returns "
            "the instructions. Needs an `Idempotency-Key`. The phase becomes paid only when the processor confirms "
            "the payment, never because of this call. Only `ach_debit` is accepted."
        ),
        request=s.IssueInstructionsSerializer,
        responses={
            200: s.FundingInstructionsSerializer,
            **_error_responses(
                "held_payments_disabled",
                "contract_on_hold",
                "held_payment_missing",
                "phase_not_open",
                "invalid_status_transition",
                "method_not_allowed",
                "idempotency_key_required",
                *_READ_ERRORS,
            ),
        },
        examples=[
            OpenApiExample("instructions", value=_INSTRUCTIONS_EXAMPLE, response_only=True, status_codes=["200"]),
        ],
    )
    @idempotent()
    def post(self, request: Request, contract_id: str, seq: str) -> Response:
        user = cast("User", request.user)
        phase = _investor_phase(user, contract_id, seq)
        body = s.IssueInstructionsSerializer(data=request.data or {})
        body.is_valid(raise_exception=True)
        if body.validated_data.get("method", c.FUNDING_METHOD) != c.FUNDING_METHOD:
            raise DomainError("method_not_allowed", "Investments can only be paid by ACH bank debit.", 422)
        phase = services.issue_instructions(phase.pk, actor_user=user, automatic=False)
        phase = FundingPhase.objects.select_related("contract").get(pk=phase.pk)
        return Response(s.FundingInstructionsSerializer(_instructions(phase)).data)


# --- FUND-F06: fee breakdown --------------------------------------------------------------------------------------


def _snapshot_amounts(contract: Contract) -> tuple[int, list[int], list[int]]:
    terms = contract.terms_snapshot or {}
    raw_total = terms.get("investment_amount")
    total = raw_total if isinstance(raw_total, int) else 0
    phases = [int(p["amount"]) for p in sorted(terms.get("funding_phases") or [], key=lambda p: int(p["seq"]))]
    if contract.funding_mode == cc.LUMP_SUM or not phases:
        phases = [total] if total > 0 else []
    releases = [
        int(m["release_amount"])
        for m in sorted(terms.get("milestones") or [], key=lambda m: int(m["seq"]))
        if int(m.get("release_amount") or 0) > 0
    ]
    return total, phases, releases


def _fee_breakdown(contract: Contract) -> dict[str, Any]:
    rates = fees.rates_for(contract)
    _total, planned_phases, releases = _snapshot_amounts(contract)
    rows = list(FundingPhase.objects.filter(contract=contract).order_by("seq"))
    if rows:
        per_phase = [
            {"seq": p.seq, "amount_minor": p.amount_minor, "fee_minor": p.investor_fee_minor, "status": p.status}
            for p in rows
        ]
    else:
        per_phase = [
            {"seq": i, "amount_minor": a, "fee_minor": fees.fee_at(a, rates.investor_pct), "status": "planned"}
            for i, a in enumerate(planned_phases, start=1)
            if a > 0
        ]
    per_milestone = []
    for i, amount in enumerate(releases, start=1):
        fee = fees.fee_at(amount, rates.founder_pct)
        per_milestone.append(
            {"seq": i, "release_amount_minor": amount, "fee_minor": fee, "net_to_founder_minor": amount - fee}
        )
    taken = fees.collected(contract)
    return {
        "contract_id": contract.pk,
        "frozen": rates.frozen,
        "currency": contract.currency,
        "platform_fee_investor_pct": f"{rates.investor_pct:.2f}",
        "platform_fee_founder_pct": f"{rates.founder_pct:.2f}",
        "investor_fees_minor": sum(p["fee_minor"] for p in per_phase),
        "founder_fees_minor": sum(m["fee_minor"] for m in per_milestone),
        "investor_fees_paid_minor": taken.investor_minor,
        "investor_fees_refunded_minor": taken.investor_refunded_minor,
        "founder_fees_taken_minor": taken.founder_minor,
        "per_phase": per_phase,
        "per_milestone": per_milestone,
    }


class FeeBreakdownView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="contracts_fees",
        summary="Platform fees of a contract (FeeBreakdown)",
        description=(
            "The investor's fee is added to each payment; the founder's fee is deducted from each milestone release; "
            "both are rounded half up per payment or release. Rates are fixed when the contract is sent for "
            "signature (`frozen`). Planned totals use the contract's rates; `*_paid`, `*_refunded` and `*_taken` "
            "come from the ledger. Founder, investor, or an admin with the contracts or monitoring permission; "
            "others 404. Works in every status, DRAFT included."
        ),
        responses={200: s.FeeBreakdownSerializer, **_error_responses("not_found")},
        examples=[
            OpenApiExample(
                "lump_sum_100000_usd",
                summary="A $100,000.00 contract paid in one phase, two milestones",
                value={
                    "contract_id": _CONTRACT,
                    "frozen": True,
                    "currency": "USD",
                    "platform_fee_investor_pct": "1.00",
                    "platform_fee_founder_pct": "1.00",
                    "investor_fees_minor": 100000,
                    "founder_fees_minor": 100000,
                    "investor_fees_paid_minor": 100000,
                    "investor_fees_refunded_minor": 0,
                    "founder_fees_taken_minor": 0,
                    "per_phase": [{"seq": 1, "amount_minor": 10000000, "fee_minor": 100000, "status": "paid"}],
                    "per_milestone": [
                        {
                            "seq": 1,
                            "release_amount_minor": 5000000,
                            "fee_minor": 50000,
                            "net_to_founder_minor": 4950000,
                        },
                        {
                            "seq": 2,
                            "release_amount_minor": 5000000,
                            "fee_minor": 50000,
                            "net_to_founder_minor": 4950000,
                        },
                    ],
                },
                response_only=True,
                status_codes=["200"],
            ),
        ],
    )
    def get(self, request: Request, contract_id: str) -> Response:
        contract = _readable_contract(cast("User", request.user), contract_id)
        return Response(s.FeeBreakdownSerializer(_fee_breakdown(contract)).data)


# --- FUND-F09: refunds ------------------------------------------------------------------------------------------------


def _refund_row(refund: Refund, *, show_fee: bool) -> dict[str, Any]:
    return {
        "id": refund.pk,
        "phase_seq": refund.phase.seq if refund.phase is not None else None,
        "amount_minor": refund.amount_minor,
        "platform_fee_refunded_minor": refund.platform_fee_refunded_minor if show_fee else None,
        "total_refunded_minor": refund.total_refunded_minor if show_fee else None,
        "currency": refund.currency,
        "reason": refund.reason,
        "status": refund.status,
        "created_at": refund.created_at,
    }


_REFUND_EXAMPLE = {
    "id": "0c7b9a52-3f1e-4d6a-9b2c-5e8f1a2b3c4d",
    "phase_seq": 1,
    "amount_minor": 10000000,
    "platform_fee_refunded_minor": 100000,
    "total_refunded_minor": 10100000,
    "currency": "USD",
    "reason": "termination",
    "status": "succeeded",
    "created_at": "2027-02-01T10:15:00Z",
}


class RefundListView(APIView):
    permission_classes = [IsActiveUser]
    throttle_classes = (GlobalUserThrottle,)

    @extend_schema(
        operation_id="contracts_refunds",
        summary="Refunds of a contract",
        description=(
            "Money given back to the investor, newest first. `amount_minor` is the held money refunded; the "
            "investor's platform fee on it comes back too (`platform_fee_refunded_minor`); processing costs are not "
            "refunded. The founder sees the two fee fields as null. Founder, investor, or an admin with the contracts "
            "or monitoring permission; others 404. An empty list when there are no refunds."
        ),
        responses={200: s.RefundListSerializer, **_error_responses("not_found")},
        examples=[
            OpenApiExample(
                "investor_view",
                summary="The investor sees the fee refunded with the amount",
                value={"results": [_REFUND_EXAMPLE], "next_cursor": None},
                response_only=True,
                status_codes=["200"],
            ),
            OpenApiExample(
                "founder_view",
                summary="The founder sees the refunded amount only",
                value={
                    "results": [{**_REFUND_EXAMPLE, "platform_fee_refunded_minor": None, "total_refunded_minor": None}],
                    "next_cursor": None,
                },
                response_only=True,
                status_codes=["200"],
            ),
        ],
    )
    def get(self, request: Request, contract_id: str) -> Response:
        user = cast("User", request.user)
        contract = _readable_contract(user, contract_id)
        show_fee = user.pk != contract.founder_id
        rows = Refund.objects.filter(contract=contract).select_related("phase").order_by("-created_at")
        body: dict[str, object] = {"results": [_refund_row(r, show_fee=show_fee) for r in rows], "next_cursor": None}
        return Response(s.RefundListSerializer(body).data)
