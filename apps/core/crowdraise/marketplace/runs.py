"""Running a hosted agent (MKT-F07). The fee is reserved before the run is queued and taken only when it succeeds.

Lock order: purchase, credit account, reservation, run.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jsonschema
import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import F, QuerySet
from django.utils import timezone

from crowdraise import events, jobs, ledger
from crowdraise.accounts.models import User
from crowdraise.jobs.models import Job
from crowdraise.marketplace import access, browse, buying, credits
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import (
    AgentListing,
    AgentRun,
    ChargeStatus,
    Delivery,
    ListingStatus,
    Purchase,
    PurchaseStatus,
    RunStatus,
)
from crowdraise.notifications.services import notify
from crowdraise.platform import ai, ai_budget
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

ACTIVE = (RunStatus.QUEUED, RunStatus.RUNNING)
# What the buyer reads for each way a run can fail. Any other code is shown as `run_failed`.
ERRORS = {
    "output_invalid": "The agent didn't return the result it promises.",
    "output_blocked": "The result was blocked because it repeated the agent's private instructions.",
    "step_limit": "The agent needed too many steps.",
    "tool_limit": "The agent used its tools too often.",
    "token_limit": "The agent reached its length limit before it finished.",
    "time_limit": "The agent took too long.",
    "ai_unavailable": "The AI service was unavailable.",
    "ai_paused_budget": "AI features are paused for now.",
    "run_failed": "The run failed.",
}


# --- Inputs -------------------------------------------------------------------------------------------------------


def _invalid(fields: dict[str, list[str]]) -> DomainError:
    return DomainError("validation_error", "Invalid input.", 400, {"fields": fields})


def schema_errors(schema: dict[str, Any], value: dict[str, Any]) -> dict[str, list[str]]:
    """Problems per field. Fields outside the schema are refused, although the seller's schema doesn't say so."""
    properties = schema.get("properties") or {}
    errors: dict[str, list[str]] = {str(name): ["Unknown field."] for name in value if name not in properties}
    for name in schema.get("required") or []:
        if name not in value:
            errors[str(name)] = ["This field is required."]
    for name, spec in properties.items():
        if name in value:
            found = next(jsonschema.Draft202012Validator(spec).iter_errors(value[name]), None)
            if found is not None:
                errors[str(name)] = [_message(found)]
    return errors


def _message(error: Any) -> str:
    wanted = error.validator_value
    texts = {
        "type": f"Must be of type {wanted}.",
        "enum": "Must be one of the listed values.",
        "minLength": f"Must be at least {wanted} characters.",
        "maxLength": f"Must be at most {wanted} characters.",
        "minimum": f"Must be at least {wanted}.",
        "maximum": f"Must be at most {wanted}.",
    }
    return texts.get(error.validator, "Invalid value.")


def _check_inputs(schema: dict[str, Any], inputs: dict[str, Any]) -> None:
    errors = schema_errors(schema, inputs)
    if errors:
        raise _invalid(errors)
    text = json.dumps(inputs, ensure_ascii=False)
    if len(text) > c.RUN_INPUT_MAX:
        raise _invalid({"inputs": [f"Must be at most {c.RUN_INPUT_MAX:,} characters in total."]})
    if "\\u0000" in json.dumps(inputs).replace("\\\\", ""):
        raise _invalid({"inputs": ["Must not contain null characters."]})


# --- Limits -------------------------------------------------------------------------------------------------------


def _over(scope: str, limit: int, resets_at: datetime) -> DomainError:
    seconds = max(1, int((resets_at - timezone.now()).total_seconds()))
    return DomainError(
        "run_quota_exceeded",
        "You have reached the limit of runs for now.",
        429,
        {
            "scope": scope,
            "limit": limit,
            "resets_at": resets_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "retry_after": seconds,
        },
    )


def _check_limits(purchase: Purchase, user: User) -> None:
    """Failed runs count too: they used AI budget (MKT-A19)."""
    runs = AgentRun.objects.filter(purchase=purchase)
    if runs.filter(status__in=ACTIVE).count() >= c.RUN_CONCURRENT_MAX:
        raise DomainError(
            "run_limit_concurrent",
            "Two runs of this agent are still going. Wait for one to finish.",
            409,
            {"limit": c.RUN_CONCURRENT_MAX},
        )
    today = timezone.now().astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    daily = settings.MKT_DAILY_RUN_CAP
    if runs.filter(created_at__gte=today).count() >= daily:
        raise _over("purchase_day", daily, tomorrow)
    mine = AgentRun.objects.filter(purchase__buyer=user)
    if not browse.charging_enabled():
        month, monthly = today.replace(day=1), settings.MKT_PILOT_MONTHLY_RUNS
        if mine.filter(created_at__gte=month).count() >= monthly:
            raise _over("user_month", monthly, (month + timedelta(days=32)).replace(day=1))
    cap = ai_budget.policy().hosted_runs_daily_cap
    if cap is not None and mine.filter(created_at__gte=today).count() >= cap:
        raise _over("platform_day", cap, tomorrow)


def _check_budget() -> None:
    current = ai_budget.policy()
    if not current.allows("reducible"):
        until = current.paused_until
        raise DomainError(
            "ai_paused_budget",
            "Agents are paused because the monthly AI budget is nearly used up.",
            503,
            {"until": until.strftime("%Y-%m-%dT%H:%M:%SZ") if until else None},
        )


# --- Starting a run -----------------------------------------------------------------------------------------------


@transaction.atomic
def start(user: User, purchase_id: Any, inputs: dict[str, Any]) -> AgentRun:
    purchase = access.require(user, purchase_id, lock=True)
    version = purchase.listing_version
    if version.content["delivery"] != Delivery.HOSTED:
        raise DomainError("not_hosted", "This agent is a download. It doesn't run on CrowdRaise.", 409)
    if purchase.listing.status == ListingStatus.SUSPENDED:
        raise DomainError("listing_suspended", "This agent is suspended.", 409)
    _check_inputs(version.content["inputs_schema"], inputs)
    credits.lock(user.pk)  # the limits per user need one run at a time over all purchases
    _check_limits(purchase, user)
    _check_budget()
    fee = version.per_run_fee_minor if browse.charging_enabled() else 0
    run = AgentRun.objects.create(
        purchase=purchase, listing_version=version, inputs=inputs, fee_minor=fee, currency=version.currency
    )
    if fee:
        run.reservation = credits.reserve(user.pk, version.currency, fee, "agent_run", run.pk)
    job = jobs.start(c.RUN_JOB, owner=user, target=("agent_run", run.pk), params={"run_id": str(run.pk)})
    run.job_id = job.pk
    run.save(update_fields=["reservation", "job_id", "updated_at"])
    return run


def runs_of(user: User) -> QuerySet[AgentRun]:
    return AgentRun.objects.filter(purchase__buyer=user).select_related("listing_version")


def get_run(user: User, run_id: Any) -> AgentRun:
    """Past results stay readable for the buyer, also after a refund."""
    try:
        run = runs_of(user).filter(pk=UUID(str(run_id))).first()
    except ValueError:
        run = None
    if run is None:
        raise access.not_found()
    return run


# --- The job ------------------------------------------------------------------------------------------------------


def execute(job: Job, run_id: str) -> dict[str, Any]:
    claimed = AgentRun.objects.filter(pk=run_id, status=RunStatus.QUEUED).update(
        status=RunStatus.RUNNING, started_at=timezone.now(), updated_at=timezone.now()
    )
    if not claimed:  # a retried or repeated job: a finished run is never run or charged again
        raise DomainError("run_finished", "This run is over. Start a new one.", 409)
    run = AgentRun.objects.select_related("listing_version").get(pk=run_id)
    content = run.listing_version.content
    hosted = content["hosted"]
    payload = {
        "definition": {
            "system_prompt": hosted["system_prompt"],
            "tools": hosted["tools"],
            "model": hosted["model"],
            "max_tokens_per_run": hosted["max_tokens_per_run"],
            "outputs_schema": content["outputs_schema"],
        },
        "inputs": run.inputs,
        "token_budget": c.RUN_TOKEN_BUDGET,
    }
    try:
        # No user: a run has its own limits and must not use up the buyer's daily chat quota.
        answer = ai.call(c.RUN_TASK, c.RUN_PATH, payload, user=None)
    except DomainError as exc:
        code = "ai_paused_budget" if exc.code == "ai_paused" else exc.code
        raise _fail(run.pk, code) from exc
    except Exception:
        _fail(run.pk, "run_failed")
        raise
    usage, model = answer.get("usage") or {}, str(answer.get("model") or "")
    output, error = answer.get("output"), str(answer.get("error") or "")
    if not error and (not isinstance(output, dict) or schema_errors(content["outputs_schema"], output)):
        error = "output_invalid"
    if error:
        raise _fail(run.pk, error, usage=usage, model=model)
    _succeed(run.pk, _storable(output), usage, model)
    return {"run_id": str(run.pk)}


def _storable(output: Any) -> dict[str, Any]:
    """PostgreSQL refuses null characters in JSON."""
    return {key: value.replace("\x00", "") if isinstance(value, str) else value for key, value in output.items()}


def _locked(run_id: Any) -> AgentRun:
    """The run with its purchase and the buyer's credits locked before it (the lock order)."""
    purchase_id = AgentRun.objects.values_list("purchase_id", flat=True).get(pk=run_id)
    purchase = Purchase.objects.select_for_update().get(pk=purchase_id)
    credits.lock(purchase.buyer_id)
    return (
        AgentRun.objects.select_for_update(of=("self",))
        .select_related("purchase__listing", "listing_version", "reservation")
        .get(pk=run_id)
    )


def _payload(run: AgentRun) -> dict[str, str]:
    return {"run_id": str(run.pk), "purchase_id": str(run.purchase_id), "listing_id": str(run.purchase.listing_id)}


@transaction.atomic
def _succeed(run_id: Any, output: dict[str, Any], usage: dict[str, Any], model: str) -> None:
    run = _locked(run_id)
    if run.status != RunStatus.RUNNING:  # the sweeper gave up on it, and the fee was returned
        raise DomainError("run_finished", "This run is over. Start a new one.", 409)
    purchase = run.purchase
    if run.reservation is not None and purchase.access_revoked_at is not None:
        credits.cancel(run.reservation)  # refunded while it ran (MKT-F10): nobody pays for it
    elif run.reservation is not None:
        fee, currency = buying.platform_fee(run.fee_minor), run.currency
        lines = [
            (ledger.account("marketplace_payable", ("user", purchase.listing.seller_id), currency), run.fee_minor - fee)
        ]
        if fee:
            lines.append((buying.platform_account("platform_fees", currency), fee))
        credits.capture(run.reservation, lines, key=f"mkt-run:{run.pk}", memo="Agent run")
        run.charge_status = ChargeStatus.CHARGED
    run.status, run.outputs, run.usage, run.model = RunStatus.SUCCEEDED, output, usage, model
    run.finished_at = timezone.now()
    run.save()
    AgentListing.objects.filter(pk=purchase.listing_id).update(run_count=F("run_count") + 1)
    Purchase.objects.filter(pk=purchase.pk, status=PurchaseStatus.PAID).update(
        status=PurchaseStatus.DELIVERED, updated_at=timezone.now()
    )
    _announce(run, "run.completed", "is ready.")


@transaction.atomic
def _fail(run_id: Any, code: str, *, usage: dict[str, Any] | None = None, model: str = "") -> DomainError:
    """Close the run without a charge. Returns the error for the job."""
    code = code if code in ERRORS else "run_failed"
    run = _locked(run_id)
    if run.status in ACTIVE:
        if run.reservation is not None:
            credits.cancel(run.reservation)
        run.status, run.error_code, run.usage, run.model = RunStatus.FAILED, code, usage or {}, model
        run.finished_at = timezone.now()
        run.save()
        _announce(run, "run.failed", "failed. You were not charged.")
    return DomainError(code, ERRORS[code], 409)


def _announce(run: AgentRun, event: str, ending: str) -> None:
    payload = _payload(run)
    events.emit(event, payload, dedupe_key=f"{event}:{run.pk}")
    notify(
        run.purchase.buyer_id,
        event,
        body=f"Your run of {buying.title_of(run.purchase)} {ending}",
        payload=payload,
        path=f"/marketplace/purchases/{run.purchase_id}/runs/{run.pk}",
        dedupe_key=f"{event}:{run.pk}",
    )
    logger.info("marketplace.run_finished", run_id=str(run.pk), status=str(run.status), error_code=run.error_code)


def on_job_failed(run_id: str) -> None:
    """The worker died, or the sweeper stopped the job: free the reservation."""
    if AgentRun.objects.filter(pk=run_id, status__in=ACTIVE).exists():
        _fail(run_id, "run_failed")
