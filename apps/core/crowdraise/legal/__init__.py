"""Legal: private risk reports, contract drafting and review, briefings, signing and the deal record."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crowdraise.accounts.models import User
    from crowdraise.contracts.models import Contract


def template_terms(instrument: str | None) -> frozenset[str] | None:
    from crowdraise.legal import templates

    return templates.template_terms(instrument)


def get_review_report(contract: "Contract") -> dict[str, Any] | None:
    from crowdraise.legal import review

    return review.get_review_report(contract)


def return_to_parties(contract: "Contract", reason: str, actor: "User") -> None:
    from crowdraise.legal import review

    review.return_to_parties(contract, reason, actor)
