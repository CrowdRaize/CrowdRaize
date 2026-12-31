"""The independent AI review of a contract version, the hold it can place, and the way back (LEGAL-F03, F06)."""

import json
from typing import Any
from uuid import UUID, uuid4

import structlog
from django.db import transaction

from crowdraise import contracts, events, jobs
from crowdraise.accounts.models import Role, User
from crowdraise.audit import services as audit
from crowdraise.contracts import constants
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.jobs.models import Job
from crowdraise.legal import ai_text
from crowdraise.legal.models import AiReviewHold, ContractVersion
from crowdraise.notifications import notify
from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError

logger = structlog.get_logger(__name__)

JOB_KIND = "legal.review_version"
BLOCKING = ("medium", "high")


def start(version: ContractVersion, user: User) -> Job:
    """Queue the review of `version`, or return the job that is already doing it."""
    going = Job.objects.filter(
        kind=JOB_KIND, target_id=str(version.pk), status__in=(Job.Status.QUEUED, Job.Status.RUNNING)
    ).first()
    return going or jobs.start(JOB_KIND, owner=user, target=("contract_version", version.pk))


def restart(user: User, contract_id: UUID) -> Job:
    """A party starts the review again after it failed (for example while the AI was unavailable)."""
    from crowdraise.legal import drafts

    with transaction.atomic():
        contract = drafts.participant(user, contract_id, lock=True)
        version = drafts.latest(contract)
        if contract.status != constants.DRAFT or version is None:
            raise DomainError("not_draft", "There is no draft to review.", 409)
        if version.review_report is not None:
            raise DomainError("already_reviewed", "This version has already been reviewed.", 409)
        return start(version, user)


def _problems(output: Any) -> list[str]:
    if not isinstance(output, dict) or not isinstance(output.get("issues"), list):
        return ["Return a summary and a list of issues."]
    return ai_text.wording_problems(output)


def _earlier_rounds(version: ContractVersion) -> list[dict[str, Any]]:
    if version.draft_round == 1:
        return []
    first = ContractVersion.objects.get(contract_id=version.contract_id, number=version.number - 1)
    return list((first.review_report or {}).get("rounds", []))


def _ask_reviewer(version: ContractVersion) -> dict[str, Any]:
    """The reviewer sees the contract text and the agreed terms only: not the chat, and not how the draft was made."""
    blocks = [
        {"source": "contract_text", "content": version.content},
        {"source": "deal_terms", "content": json.dumps(version.contract.terms_snapshot, ensure_ascii=False)},
    ]
    try:
        result = ai_text.checked(
            lambda extra: ai.structured(
                "contract_review",
                "contract_review",
                "v1",
                "legal/contract_review.v1",
                user=None,
                input={},
                data_blocks=[*blocks, *extra],
            ),
            _problems,
        )
    except DomainError as exc:
        if exc.code == "ai_unavailable":
            raise jobs.Retryable(exc.code) from None
        raise
    issues = [{"id": str(uuid4()), **issue} for issue in result.output["issues"]]
    return {
        "passed": not any(issue["severity"] in BLOCKING for issue in issues),
        "summary": result.output.get("summary", ""),
        "rounds": [*_earlier_rounds(version), {"round": version.draft_round, "issues": issues}],
        **ai.label_fields(result),
    }


def run(job: Job) -> dict[str, Any]:
    """Review once per version, then hold and announce it. Safe to run again: finished steps are skipped."""
    version = ContractVersion.objects.select_related("contract").get(pk=job.target_id)
    if version.superseded_at is not None or version.contract.status != constants.DRAFT:
        return {"skipped": True}
    report = version.review_report or _ask_reviewer(version)
    with transaction.atomic():
        contract = Contract.objects.select_for_update().get(pk=version.contract_id)
        version = ContractVersion.objects.select_for_update().get(pk=version.pk)
        if version.superseded_at is not None or contract.status != constants.DRAFT:
            return {"skipped": True}
        if version.review_report is None:
            version.review_report = report
            version.save(update_fields=["review_report", "updated_at"])
            Contract.objects.filter(pk=contract.pk).update(review_report=report)
            audit.record(
                actor=None,
                action="legal.draft_reviewed",
                target_type="contract",
                target_id=contract.pk,
                data={"version": version.number, "passed": report["passed"]},
            )
    if _may_redraft(version, report):
        from crowdraise.legal import drafts

        if drafts.redraft(version, report["rounds"][-1]["issues"]) is not None:
            return {"passed": False, "redrafted": True}
    with transaction.atomic():
        contract = Contract.objects.select_for_update().get(pk=version.contract_id)
        version.refresh_from_db()
        if version.superseded_at is not None or contract.status != constants.DRAFT:
            return {"skipped": True}
        _announce(contract, version)
        _hold_if_high(contract, version, report)
    return {"passed": report["passed"]}


def _may_redraft(version: ContractVersion, report: dict[str, Any]) -> bool:
    return bool(
        not report["passed"]
        and version.draft_round == 1
        and version.draft_source == ContractVersion.DraftSource.AI_GENERATED
        and not AiReviewHold.objects.filter(version=version).exists()
    )


def _announce(contract: Contract, version: ContractVersion) -> None:
    if (
        not (version.numeric_check or {}).get("passed")
        or (version.template_diff or {"passed": True})["passed"] is False
    ):
        return
    events.emit(
        "contract.draft_ready",
        {
            "contract_id": str(contract.pk),
            "version_id": str(version.pk),
            "version": version.number,
            "startup_id": str(contract.startup_id),
        },
        dedupe_key=f"contract.draft_ready:{version.pk}",
    )
    if version.draft_source == ContractVersion.DraftSource.MANUAL_EDIT:
        return  # `update_clauses` has already told the other party
    for user_id in (contract.founder_id, contract.investor_id):
        notify(
            user_id,
            "contract.draft_ready",
            body=f"Version {version.number} of your contract is ready to review.",
            path=f"/contracts/{contract.pk}",
            dedupe_key=f"draft_ready:{version.pk}:{user_id}",
        )


def _hold_if_high(contract: Contract, version: ContractVersion, report: dict[str, Any]) -> None:
    high = [issue["id"] for issue in report["rounds"][-1]["issues"] if issue["severity"] == "high"]
    if not high:
        return
    # One row per version: a hold an admin has cleared is never placed again for the same text.
    _, created = AiReviewHold.objects.get_or_create(
        version=version, defaults={"contract": contract, "high_issue_ids": high}
    )
    if not created:
        return
    # Every source keeps its own hold, so clearing an older one does not release this contract.
    contracts.set_hold(
        contract,
        "ai_review",
        f"AI review flagged {len(high)} high-risk clause(s) in version {version.number}.",
        Actor.system(),
    )
    data = {"contract_id": str(contract.pk), "version": version.number, "high_count": len(high)}
    events.emit("legal.review_hold_applied", data, dedupe_key=f"legal.review_hold:{version.pk}")
    audit.record(
        actor=None, action="legal.review_hold_applied", target_type="contract", target_id=contract.pk, data=data
    )


def require_not_failed(version: ContractVersion) -> None:
    """A failed review stops a draft that is not a lawyer's text, unless an admin has cleared the hold it placed
    (LEGAL-A6). A template draft is only ever stopped by the hold itself."""
    report = version.review_report
    if report is None or report["passed"] or version.draft_source == ContractVersion.DraftSource.TEMPLATE_APPROVED:
        return
    if AiReviewHold.objects.filter(version=version).exists():  # still on hold: the caller has already refused
        return
    raise DomainError(
        "review_not_passed",
        "The AI review found problems in this draft. Edit its clauses or generate a new draft.",
        422,
        {"issue_count": len(report["rounds"][-1]["issues"])},
    )


def require_finished(version: ContractVersion) -> None:
    """Sending waits for the review: nothing is signed while a high-risk clause could still be found."""
    if version.review_report is None:
        raise DomainError("review_pending", "The AI review of this draft has not finished yet.", 409)
    require_not_failed(version)


def counts(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a party may see of a review: whether it passed and how many issues, never their text (LEGAL-A7)."""
    if report is None:
        return None
    return {
        "passed": report["passed"],
        "rounds": [
            {
                "round": row["round"],
                "issue_count": len(row["issues"]),
                "high_count": sum(issue["severity"] == "high" for issue in row["issues"]),
            }
            for row in report["rounds"]
        ],
    }


def get_review_report(contract: Contract) -> dict[str, Any] | None:
    """The full review of the latest version, for admin screens. It checks no permission: the calling endpoint must
    require the `contracts` area. It never contains risk reports, questions or briefings (SEC-9)."""
    version = ContractVersion.objects.filter(contract=contract).order_by("-number").first()
    if version is None or version.review_report is None:
        return None
    report = version.review_report
    return {
        "contract_id": str(contract.pk),
        "version": version.number,
        "draft_source": version.draft_source,
        "passed": report["passed"],
        "summary": report["summary"],
        "rounds": report["rounds"],
        "clauses": [{"id": clause.get("id"), "title": clause.get("title")} for clause in version.clauses],
    }


@transaction.atomic
def return_to_parties(contract: Contract, reason: str, actor: User) -> None:
    """An admin sends a held draft back to negotiation. It works like a party's change request."""
    from crowdraise.legal import drafts

    if actor.role != Role.ADMIN:
        raise PermissionError("return_to_parties is for admins")
    reason = reason.strip()
    if not 10 <= len(reason) <= 2000:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"reason": ["Must be 10 to 2000 characters."]}}
        )
    contract = Contract.objects.select_for_update(of=("self",)).select_related("deal").get(pk=contract.pk)
    if contract.status != constants.DRAFT:
        raise DomainError("illegal_transition", "The contract is no longer a draft.", 409)
    if contract.on_hold:
        contract = contracts.clear_hold(contract, Actor.admin(actor), reason)
    drafts.return_to_negotiation(
        contract, drafts.latest(contract), actor=actor, engine_actor=Actor.admin(actor), reason=reason
    )
    for user_id in (contract.founder_id, contract.investor_id):
        notify(
            user_id,
            "contract.returned",
            body=f"Your contract was returned to negotiation after admin review: {reason[:300]}",
            path=f"/deals/{contract.deal_id}",
            dedupe_key=f"legal.returned:{contract.pk}:{user_id}",
        )
    audit.record(
        actor=actor,
        action="legal.returned_to_parties",
        target_type="contract",
        target_id=contract.pk,
        data={"deal_id": str(contract.deal_id)},
        reason=reason,
    )
