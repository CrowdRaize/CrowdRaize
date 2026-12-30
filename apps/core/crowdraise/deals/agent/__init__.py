"""The private deal agent (NEGO-F08): runs, limits, outputs and use/dismiss.

Every read of `AgentOutput` goes through `outputs_for_party` (SEC-3): the other party's rows are never reachable.
"""

import datetime as dt
from typing import Any

import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from crowdraise.accounts.models import User
from crowdraise.deals import checks, services
from crowdraise.deals.messages import iso
from crowdraise.deals.models import AgentOutput, AgentRun, Deal, DealStatus
from crowdraise.platform import ai, rt
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

BUSY_SECONDS = 120
MAX_FLAGS = 10
SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}


def outputs_for_party(deal: Deal, party: str) -> QuerySet[AgentOutput]:
    """The party's own outputs, newest first. The only way to read `AgentOutput`."""
    return AgentOutput.objects.filter(deal=deal, party=party).order_by("-created_at", "-id")


def shape(output: AgentOutput) -> dict[str, Any]:
    return {
        "id": str(output.pk),
        "run_id": str(output.run_id) if output.run_id else None,
        "kind": output.kind,
        "content": output.content,
        "status": output.status,
        "ai_generated": output.ai_generated,
        "ai_model": output.ai_model,
        "ai_prompt_version": output.ai_prompt_version,
        "advisory_scope": "information_only",
        "created_at": iso(output.created_at),
        "used_at": iso(output.used_at) if output.used_at else None,
    }


# --- starting a run ---------------------------------------------------------------------------------------------------


def _day_start() -> dt.datetime:
    return timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)


def _seconds_to_midnight() -> int:
    return max(1, int((_day_start() + dt.timedelta(days=1) - timezone.now()).total_seconds()))


def request_run(user: User, deal: Deal, party: str, *, focus: str | None, trigger: str) -> AgentRun | None:
    """Queue a run. On demand: raises `agent_busy` / `agent_daily_limit`. Automatic: returns None when it must skip."""
    from crowdraise.deals.tasks import run_agent

    auto = trigger == AgentRun.Trigger.AUTO
    with transaction.atomic():
        locked = Deal.objects.select_for_update(no_key=True).get(pk=deal.pk)
        if locked.status not in (DealStatus.OPEN, DealStatus.SUMMARY_PENDING):
            if auto:
                return None
            raise DomainError("deal_locked", "The agent cannot run on this deal now.", 409, {"status": locked.status})
        now = timezone.now()
        in_flight = AgentRun.objects.filter(
            deal=locked, party=party, status__in=(AgentRun.Status.QUEUED, AgentRun.Status.RUNNING)
        )
        in_flight.filter(created_at__lt=now - dt.timedelta(seconds=BUSY_SECONDS)).update(
            status=AgentRun.Status.FAILED, error_code="timeout", finished_at=now
        )
        if in_flight.exists():
            if auto:
                return None
            raise DomainError("agent_busy", "The agent is already working on this deal.", 409)
        today = AgentRun.objects.filter(requested_by=user, created_at__gte=_day_start())
        over_total = today.count() >= int(settings.NEGO_AGENT_DAILY_MAX)
        over_auto = auto and today.filter(trigger=AgentRun.Trigger.AUTO).count() >= int(
            settings.NEGO_AGENT_AUTO_DAILY_MAX
        )
        if over_total or over_auto:
            if auto:
                return None
            raise DomainError(
                "agent_daily_limit",
                "The daily limit of agent runs is reached.",
                429,
                {"retry_after": _seconds_to_midnight()},
            )
        run = AgentRun.objects.create(deal=locked, party=party, trigger=trigger, focus=focus, requested_by=user)
        transaction.on_commit(lambda: run_agent.delay(str(run.pk)))
    return run


# --- executing a run --------------------------------------------------------------------------------------------------


def merge_flags(rule_flags: list[dict[str, Any]], model_flags: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rule flags first, then model flags, skipping a model flag whose term already has a rule flag of equal or
    higher severity. At most 10."""
    merged = [
        {
            "term_key": f["term_key"],
            "severity": f["severity"],
            "reason": f["reason"],
            "source": "rule",
            "rule_id": f["id"],
        }
        for f in rule_flags
    ]
    best: dict[str | None, int] = {}
    for flag in merged:
        for key in {flag["term_key"]}:
            best[key] = max(best.get(key, 0), SEVERITY_RANK[flag["severity"]])
    for flag in rule_flags:
        for key in flag["term_keys"]:
            best[key] = max(best.get(key, 0), SEVERITY_RANK[flag["severity"]])
    for flag in model_flags:
        if flag["term_key"] is not None and best.get(flag["term_key"], 0) >= SEVERITY_RANK[flag["severity"]]:
            continue
        merged.append(
            {"term_key": flag["term_key"], "severity": flag["severity"], "reason": flag["reason"], "source": "llm"}
        )
    return merged[:MAX_FLAGS]


def execute(run_id: str) -> None:
    """The body of the `deals.run_agent` task."""
    import json
    from pathlib import Path

    import jsonschema

    from crowdraise.deals.agent import context

    run = AgentRun.objects.select_related("deal__startup", "requested_by").filter(pk=run_id).first()
    if run is None or run.status != AgentRun.Status.QUEUED:
        return
    run.status = AgentRun.Status.RUNNING
    run.save(update_fields=["status", "updated_at"])
    deal, party = run.deal, run.party
    channel = f"room:{deal.pk}:party:{party}"
    try:
        payload = context.build(deal, party, run.focus)
        result = ai.graph(
            "/v1/deals/agent",
            "deal_agent",
            user=run.requested_by,
            body={"party": party, "deal_context": payload},
        )
        schema = json.loads((Path(settings.SCHEMAS_DIR) / "ai" / "deal_agent_output.v1.json").read_text())
        jsonschema.Draft202012Validator(schema).validate(result.output)
    except (DomainError, jsonschema.ValidationError) as exc:
        code = exc.code if isinstance(exc, DomainError) else "ai_invalid_output"
        _fail(run, code, channel)
        return
    except Exception:
        logger.exception("deals.agent_failed", run_id=str(run.pk))
        _fail(run, "internal_error", channel)
        return
    label = ai.label_fields(result)
    output = result.output
    with transaction.atomic():
        rows = [
            AgentOutput(deal=deal, party=party, run=run, kind="analysis", content={"text": output["analysis"]}, **label)
        ]
        for flag in merge_flags(payload["deterministic_flags"], output["flags"]):
            fields = {"ai_generated": False} if flag["source"] == "rule" else label
            rows.append(AgentOutput(deal=deal, party=party, run=run, kind="flag", content=flag, **fields))
        if output["suggestion"]:
            rows.append(
                AgentOutput(deal=deal, party=party, run=run, kind="suggestion", content=output["suggestion"], **label)
            )
        AgentOutput.objects.bulk_create(rows)
        run.status = AgentRun.Status.SUCCEEDED
        run.finished_at = timezone.now()
        run.save(update_fields=["status", "finished_at", "updated_at"])
        rt.publish(channel, "agent.output", {"run_id": str(run.pk), "outputs": [shape(r) for r in rows]})


def _fail(run: AgentRun, code: str, channel: str) -> None:
    run.status = AgentRun.Status.FAILED
    run.error_code = code
    run.finished_at = timezone.now()
    run.save(update_fields=["status", "error_code", "finished_at", "updated_at"])
    rt.publish(channel, "agent.failed", {"run_id": str(run.pk), "code": code})


# --- use and dismiss --------------------------------------------------------------------------------------------------


def _own_output(user: User, deal: Deal, output_id: Any) -> AgentOutput:
    import uuid

    try:
        key = uuid.UUID(str(output_id))
    except ValueError:
        raise DomainError("not_found", "Not found.", 404) from None
    party = str(services.party_of(user, deal))
    output = outputs_for_party(deal, party).filter(pk=key).first()
    if output is None:
        raise DomainError("not_found", "Not found.", 404)
    return output


def use(user: User, deal: Deal, output_id: Any) -> AgentOutput:
    """Mark a suggestion used and hand its text to the client. Never sends a message (module rule 9)."""
    with transaction.atomic():
        output = AgentOutput.objects.select_for_update().get(pk=_own_output(user, deal, output_id).pk)
        if output.kind != AgentOutput.Kind.SUGGESTION:
            raise DomainError("output_not_actionable", "Only a suggestion can be used.", 409)
        if output.status == AgentOutput.Status.DISMISSED:
            raise DomainError("illegal_transition", "A dismissed suggestion cannot be used.", 409)
        if output.status != AgentOutput.Status.USED:
            output.status, output.used_at = AgentOutput.Status.USED, timezone.now()
            output.save(update_fields=["status", "used_at", "updated_at"])
    return output


def dismiss(user: User, deal: Deal, output_id: Any) -> AgentOutput:
    with transaction.atomic():
        output = AgentOutput.objects.select_for_update().get(pk=_own_output(user, deal, output_id).pk)
        if output.kind not in (AgentOutput.Kind.SUGGESTION, AgentOutput.Kind.FLAG):
            raise DomainError("output_not_actionable", "Only a suggestion or a flag can be dismissed.", 409)
        if output.status == AgentOutput.Status.USED:
            raise DomainError("illegal_transition", "A used suggestion cannot be dismissed.", 409)
        if output.status != AgentOutput.Status.DISMISSED:
            output.status = AgentOutput.Status.DISMISSED
            output.save(update_fields=["status", "updated_at"])
    return output


def validate_focus(focus: Any) -> str | None:
    if focus in (None, ""):
        return None
    if not isinstance(focus, str) or len(focus) > 500:
        raise ValidationError({"focus": ["Must be text of at most 500 characters."]})
    return focus.strip() or None


__all__ = ["checks", "dismiss", "execute", "merge_flags", "outputs_for_party", "request_run", "shape", "use"]
