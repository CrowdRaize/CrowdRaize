"""A private plain-English briefing for each party on each contract version (LEGAL-F07; SEC-3, SEC-9)."""

import json
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import transaction

from crowdraise import events, jobs
from crowdraise.accounts.models import User
from crowdraise.audit import services as audit
from crowdraise.contracts import selectors
from crowdraise.jobs.models import Job
from crowdraise.legal import ai_text, verification
from crowdraise.legal import constants as c
from crowdraise.legal.models import ContractVersion, LegalBriefing, LegalRiskReport
from crowdraise.legal.readability import flesch_reading_ease
from crowdraise.notifications import notify
from crowdraise.platform import ai
from crowdraise.platform.errors import DomainError

JOB_KIND = "legal.generate_briefing"
READABLE = 50
SECTIONS = ("protections", "obligations", "risks", "deadlines", "scenarios")


def start_for_both(version_id: str) -> None:
    """One job per party, owned by that party, so nobody else can follow it."""
    version = ContractVersion.objects.select_related("contract__founder", "contract__investor").get(pk=version_id)
    for party, user in (("founder", version.contract.founder), ("investor", version.contract.investor)):
        done = LegalBriefing.objects.filter(version=version, party=party).exists()
        if done or Job.objects.filter(kind=JOB_KIND, owner=user, target_id=str(version.pk)).exists():
            continue
        jobs.start(JOB_KIND, owner=user, target=("contract_version", version.pk), params={"party": party})


def _problems(output: Any, version: ContractVersion) -> list[str]:
    if not isinstance(output, dict) or not output.get("plain_text"):
        return ["Return every section and a plain_text."]
    problems = ai_text.wording_problems(output)
    known = verification.figures_in(version.content)
    agreed = verification.figures_of(version.contract.terms_snapshot)
    said = verification.figures_in(json.dumps(output, ensure_ascii=False))
    problems += [
        f"USD {value:,.2f} is not in the contract." for value in sorted(said.money - known.money - agreed.money)
    ]
    problems += [f"{value}% is not in the contract." for value in sorted(said.pct - known.pct - agreed.pct)]
    dates = {str(row.get("date")) for row in output.get("deadlines") or []} | said.dates
    problems += [f"{value} is not a date in the contract." for value in sorted(dates - agreed.dates)]
    return problems


def run(job: Job, *, party: str) -> dict[str, Any]:
    version = ContractVersion.objects.select_related("contract").get(pk=job.target_id)
    contract, user = version.contract, job.owner
    if selectors.party_of(user, contract) != party:
        raise DomainError("not_found", "Not found.", 404)
    if version.superseded_at is not None or LegalBriefing.objects.filter(version=version, party=party).exists():
        return {"skipped": True}
    blocks = [
        {"source": "contract_text", "content": version.content},
        {"source": "deal_terms", "content": json.dumps(contract.terms_snapshot, ensure_ascii=False)},
    ]
    own = LegalRiskReport.objects.filter(deal_id=contract.deal_id, user=user, party=party).order_by("-created_at")
    if (report := own.first()) is not None:
        content = json.dumps({"summary": report.summary, "risks": report.risks}, ensure_ascii=False)
        blocks.append({"source": "own_report", "content": content})

    def call(extra: list[dict[str, str]]) -> ai.AIResult:
        return ai.structured(
            "legal_briefing",
            "legal_briefing",
            "v1",
            "legal/legal_briefing.v1",
            user=user,
            input={"party": party, "jurisdiction": c.JURISDICTION_LABELS[c.DEFAULT_JURISDICTION]},
            data_blocks=[*blocks, *extra],
        )

    try:
        result = ai_text.checked(call, lambda output: _problems(output, version))
        score = flesch_reading_ease(result.output["plain_text"])
        if score < READABLE:  # one more try; keep whichever reads better
            again = call([{"source": "corrections", "content": "Use shorter sentences and everyday words."}])
            if not _problems(again.output, version):
                second = flesch_reading_ease(again.output["plain_text"])
                if second > score:
                    result, score = again, second
    except DomainError as exc:
        if exc.code == "ai_unavailable":
            raise jobs.Retryable(exc.code) from None
        raise
    with transaction.atomic():
        row = LegalBriefing.objects.create(
            contract=contract,
            version=version,
            party=party,
            user=user,
            **{name: result.output[name] for name in SECTIONS},
            plain_text=f"{c.LEGAL_DISCLAIMER}\n\n{result.output['plain_text']}",
            reading_ease=Decimal(str(round(max(min(score, 999), -999), 1))),
            readability_ok=round(score, 1) >= READABLE,
            **ai.label_fields(result),
        )
        data = {"contract_id": str(contract.pk), "version": version.number, "party": party}
        audit.record(
            actor=None, action="legal.briefing_created", target_type="contract", target_id=contract.pk, data=data
        )
        events.emit("legal.briefing_ready", data, dedupe_key=f"legal.briefing_ready:{row.pk}")
        notify(
            user.pk,
            "legal.briefing_ready",
            body=f"Your private briefing for version {version.number} is ready.",
            path=f"/contracts/{contract.pk}/briefing",
            dedupe_key=f"briefing:{version.pk}:{party}",
        )
    return {"briefing_id": str(row.pk)}


def get(user: User, contract_id: UUID) -> dict[str, Any]:
    """The caller's own newest briefing. Admins and everyone else get 404, like a party without one yet."""
    contract = selectors.for_participant(user, contract_id, allow_admin=False)
    rows = LegalBriefing.objects.select_related("version").filter(contract=contract, user=user)
    row = rows.order_by("-version__number").first()
    if row is None:
        raise DomainError("not_found", "Not found.", 404)
    return {
        "contract_id": contract.pk,
        "contract_version": row.version.number,
        "party": row.party,
        **{name: getattr(row, name) for name in SECTIONS},
        "plain_text": row.plain_text,
        "reading_ease": float(row.reading_ease),
        "readability_ok": row.readability_ok,
        "created_at": row.created_at,
        **c.LABELS,
    }
