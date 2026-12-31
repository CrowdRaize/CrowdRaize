"""Private legal risk reports and follow-up questions (LEGAL-F01).

SEC-3 and SEC-9: a report or question is only ever read for the party that owns it. Everyone else, admins included,
gets 404. Prompts hold the shared terms, the caller's role and the caller's own earlier output, and nothing else."""

import hashlib
import json
from typing import Any
from uuid import uuid4

from django.db import transaction

from crowdraise import deals, jobs
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.deals.models import Deal, DealStatus, Term
from crowdraise.deals.terms import TERM_KEYS
from crowdraise.jobs.models import Job
from crowdraise.legal import ai_text, limits
from crowdraise.legal import constants as c
from crowdraise.legal.models import LegalQA, LegalRiskReport
from crowdraise.platform import ai, rt
from crowdraise.platform.errors import DomainError

JOB_KIND = "legal.risk_analysis"
Source = LegalRiskReport.Source


def _deal(user: User, deal_id: Any) -> tuple[Deal, str]:
    deal = deals.for_participant(user, deal_id)
    party = deals.party_of(user, deal)
    if party is None:
        raise DomainError("not_found", "Not found.", 404)
    return deal, party


def _require_open(deal: Deal) -> None:
    if deal.status == DealStatus.ABANDONED:
        raise DomainError("deal_closed", "This deal has ended.", 409)


def shared_terms(deal: Deal) -> tuple[dict[str, Any], str]:
    """The confirmed summary's terms, else the terms on the shared panel. Never a private position."""
    summary = deals.confirmed_summary(deal)
    if summary is not None:
        return dict(summary.terms), Source.CONFIRMED_SUMMARY
    rows = Term.objects.filter(deal=deal).values_list("key", "value")
    return dict(rows), Source.CURRENT_TERMS


def _canonical(terms: dict[str, Any]) -> str:
    return json.dumps(terms, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _inputs(party: str) -> dict[str, str]:
    return {"party": party, "jurisdiction": c.JURISDICTION_LABELS[c.DEFAULT_JURISDICTION]}


def start_analysis(user: User, deal_id: Any) -> Job:
    """Start a report job, or return the caller's job for this deal when one is still going."""
    deal, party = _deal(user, deal_id)
    with transaction.atomic():
        locked = Deal.objects.select_for_update().get(pk=deal.pk)
        _require_open(locked)
        going = Job.objects.filter(
            kind=JOB_KIND, owner=user, target_id=str(deal.pk), status__in=(Job.Status.QUEUED, Job.Status.RUNNING)
        ).first()
        if going is not None:
            return going
        return jobs.start(JOB_KIND, owner=user, target=("deal", deal.pk), params={"party": party})


def _report_problems(output: Any) -> list[str]:
    risks = output.get("risks") if isinstance(output, dict) else None
    if not isinstance(risks, list) or not output.get("summary"):
        return ["Return a summary and a list of risks."]
    problems = ai_text.wording_problems(output)
    if any(risk.get("term_key") not in (None, *TERM_KEYS) for risk in risks):
        problems.append("Use only the listed term keys.")
    if any(not risk.get("term_key") and not risk.get("clause_ref") for risk in risks):
        problems.append("Every risk names a term_key or a clause_ref.")
    return problems


def run_analysis(job: Job, *, party: str) -> dict[str, Any]:
    user = job.owner
    deal, actual = _deal(user, job.target_id)
    if actual != party:
        raise DomainError("not_found", "Not found.", 404)
    _require_open(deal)
    terms, source = shared_terms(deal)
    canonical = _canonical(terms)
    blocks = [{"source": "deal_terms", "content": canonical}]
    result = ai_text.checked(
        lambda extra: ai.structured(
            "legal_risk",
            "legal_risk",
            "v1",
            "legal/legal_risk.v1",
            user=user,
            input=_inputs(party),
            data_blocks=[*blocks, *extra],
        ),
        _report_problems,
    )
    with transaction.atomic():
        report = LegalRiskReport.objects.create(
            deal=deal,
            contract_id=deal.contract_id,
            party=party,
            user=user,
            terms_hash=hashlib.sha256(canonical.encode()).hexdigest(),
            source=source,
            summary=result.output["summary"],
            risks=[{"id": str(uuid4()), **risk} for risk in result.output["risks"]],
            jurisdiction=c.DEFAULT_JURISDICTION,
            **ai.label_fields(result),
        )
        audit.record(
            actor=user,
            action="legal.risk_analysed",
            target_type="deal",
            target_id=deal.pk,
            data={"report_id": str(report.pk), "party": party},
        )
    rt.publish(f"room:{deal.pk}:party:{party}", "legal.risk_ready", {"report_id": str(report.pk)})
    return {"report_id": str(report.pk)}


def _latest(deal: Deal, user: User, party: str) -> LegalRiskReport | None:
    return LegalRiskReport.objects.filter(deal=deal, user=user, party=party).order_by("-created_at").first()


def _qa(deal: Deal, user: User, limit: int) -> list[LegalQA]:
    return list(LegalQA.objects.filter(deal=deal, user=user).order_by("-created_at")[:limit])


def get_report(user: User, deal_id: Any) -> tuple[LegalRiskReport, list[LegalQA]]:
    deal, party = _deal(user, deal_id)
    report = _latest(deal, user, party)
    if report is None:
        raise DomainError("no_risk_report", "You have not run a legal risk analysis for this deal yet.", 404)
    return report, _qa(deal, user, c.QA_SHOWN)


def _check_daily_limit(user: User) -> None:
    asked = LegalQA.objects.filter(user=user, created_at__gte=limits.day_start()).count()
    limits.require_below(asked, c.QUESTIONS_PER_DAY, "You have asked today's maximum number of legal questions.")


def _answer_problems(output: Any) -> list[str]:
    if not isinstance(output, str) or not output.strip():
        return ["Answer the question."]
    return ai_text.wording_problems(output)


def ask(user: User, deal_id: Any, question: str) -> LegalQA:
    deal, party = _deal(user, deal_id)
    _require_open(deal)
    _check_daily_limit(user)
    terms, _ = shared_terms(deal)
    report = _latest(deal, user, party)
    blocks = [{"source": "deal_terms", "content": _canonical(terms)}]
    if report is not None:
        own = {"summary": report.summary, "risks": report.risks}
        blocks.append({"source": "own_report", "content": json.dumps(own, ensure_ascii=False)})
    earlier = [{"question": row.question, "answer": row.answer} for row in _qa(deal, user, c.QA_IN_PROMPT)]
    if earlier:
        blocks.append({"source": "own_previous_qa", "content": json.dumps(earlier[::-1], ensure_ascii=False)})
    blocks.append({"source": "user_question", "content": question})
    result = ai_text.checked(
        lambda extra: ai.complete(
            "legal_qa", "legal_qa", "v1", user=user, input=_inputs(party), data_blocks=[*blocks, *extra]
        ),
        _answer_problems,
    )
    labels = ai.label_fields(result)
    return LegalQA.objects.create(
        report=report,
        deal=deal,
        party=party,
        user=user,
        question=question,
        answer=ai_text.shorten(result.output, c.ANSWER_MAX_CHARS),
        ai_model=labels["ai_model"],
        ai_prompt_version=labels["ai_prompt_version"],
    )


def qa_shape(row: LegalQA) -> dict[str, Any]:
    return {"id": row.pk, "question": row.question, "answer": row.answer, "created_at": row.created_at}


def report_shape(report: LegalRiskReport, qa: list[LegalQA]) -> dict[str, Any]:
    return {
        "id": report.pk,
        "deal_id": report.deal_id,
        "party": report.party,
        "source": report.source,
        "jurisdiction": report.jurisdiction,
        "jurisdiction_label": c.JURISDICTION_LABELS[report.jurisdiction],
        "summary": report.summary,
        "risks": report.risks,
        "created_at": report.created_at,
        "ai_model": report.ai_model,
        "ai_prompt_version": report.ai_prompt_version,
        **c.LABELS,
        "qa": [qa_shape(row) for row in qa],
    }
