"""The feasibility report as data (ADVS-F06): what the newest ready PITCH artifact says, minus internal scores."""

from typing import Any

from crowdraise.files import services as files_services
from crowdraise.platform.errors import DomainError
from crowdraise.startups import artifacts
from crowdraise.startups import services as startups

VERDICT_NOTE = "The score and verdict describe the founder's plan. They are not a recommendation to invest."
# Not passed through as sections: reshaped, returned at the top level, or internal checker output.
_NOT_SECTIONS = {
    "computed",
    "quality",
    "facts",
    "assumptions_and_gaps",
    "business_model",
    "financials",
    "legal",
    "operations",
}


def _sections(content: dict[str, Any]) -> dict[str, Any]:
    business = content.get("business_model") or {}
    financials = content.get("financials") or {}
    financial = {
        "unit_economics": business.get("unit_economics"),
        "revenue_streams": business.get("revenue_streams"),
        **{key: financials.get(key) for key in ("use_of_funds", "projection", "assumptions", "break_even_month")},
    }
    return {
        "financial": financial,
        "legal_regulatory": content.get("legal"),
        "operational": content.get("operations"),
        **{key: value for key, value in content.items() if key not in _NOT_SECTIONS},
    }


def report(user: Any, startup_id: Any) -> dict[str, Any]:
    startup = startups.get_for_viewer(user, startup_id)
    artifact = artifacts.latest_ready(startup.pk, "feasibility")
    if artifact is None or not artifact.content:
        raise DomainError("feasibility_not_found", "The feasibility report isn't available yet.", 404)
    content = artifact.content
    url, expires = None, None
    if artifact.file is not None:
        try:
            url, expires = files_services.presign_download(artifact.file, user)
        except Exception:  # the report stays readable without its file
            url, expires = None, None
    computed = content.get("computed") or {}
    return {
        "startup_id": str(startup.pk),
        "version": artifact.version,
        "context_version": artifact.context_version,
        "generated_at": artifact.updated_at,
        "score": computed.get("score"),
        "verdict": computed.get("verdict"),
        "verdict_note": VERDICT_NOTE,
        "sections": _sections(content),
        "facts": content.get("facts"),
        "assumptions_and_gaps": content.get("assumptions_and_gaps", []),
        "download_url": url,
        "download_expires_at": expires,
        "ai_generated": True,
        "ai_model": artifact.ai_model,
        "ai_prompt_version": artifact.ai_prompt_version,
        "advisory_scope": "information_only",
    }
