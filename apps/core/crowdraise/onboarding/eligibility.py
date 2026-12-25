"""Who may use money features (ONBD-F08) and, for investors, who is accredited (ONBD-F13).

Money endpoints list the permissions they need after `IsActiveUser`:

    permission_classes = [IsActiveUser, require_financial_eligibility]           # fund, pay out, buy
    permission_classes = [IsActiveUser, require_financial_eligibility, require_accreditation]   # sign, fund (investors)

Endpoint families that must use `require_financial_eligibility`: FUND (contribute, payment phases), MILE (releases,
payout accounts), DIST (distributions) and MKT (purchases and seller payouts). Browsing and onboarding do not.
The check reads the stored country and state on every call, so a profile fix takes effect at once."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.conf import settings
from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from crowdraise.accounts.models import Role, User
from crowdraise.onboarding.models import PersonalDetails
from crowdraise.platform.errors import DomainError

if TYPE_CHECKING:
    from rest_framework.views import APIView

MESSAGES = {
    "country_required": "Add your country in your profile to use payments and investments.",
    "country_not_supported": "Investing and fundraising on CrowdRaise are currently available to US residents only.",
    "state_required": "Add your US state in your profile to continue.",
}


@dataclass(frozen=True)
class Eligibility:
    eligible: bool
    reason: str | None  # None | "country_required" | "country_not_supported" | "state_required"
    country: str | None
    supported_countries: tuple[str, ...]


def supported() -> tuple[str, ...]:
    return tuple(settings.FINANCIAL_SUPPORTED_COUNTRIES)


def state_of(user: User) -> str:
    return PersonalDetails.objects.filter(user=user).values_list("state", flat=True).first() or ""


def check(user: User) -> Eligibility:
    countries = supported()
    if user.role == Role.ADMIN:  # admin money actions are not user financial actions
        return Eligibility(True, None, user.country, countries)
    if not user.country:
        return Eligibility(False, "country_required", None, countries)
    if user.country not in countries:
        return Eligibility(False, "country_not_supported", user.country, countries)
    if user.country == "US" and not state_of(user):
        return Eligibility(False, "state_required", user.country, countries)
    return Eligibility(True, None, user.country, countries)


def _error(result: Eligibility) -> DomainError:
    assert result.reason is not None  # noqa: S101 - only called for an ineligible result
    return DomainError(
        result.reason,
        MESSAGES[result.reason],
        403,
        {"country": result.country, "supported_countries": list(result.supported_countries)},
    )


def assert_financial_eligible(user: User) -> None:
    result = check(user)
    if not result.eligible:
        raise _error(result)


class require_financial_eligibility(BasePermission):  # noqa: N801 - lower case on purpose, used like a function
    """Raises the specific `country_required`, `country_not_supported` or `state_required` 403."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        assert_financial_eligible(request.user)  # type: ignore[arg-type]
        return True


def require_accreditation_check(user: User) -> None:
    from crowdraise.onboarding.accreditation import service

    if user.role == Role.INVESTOR:
        service.assert_current(user)


class require_accreditation(BasePermission):  # noqa: N801 - lower case on purpose, like its sibling
    """Investors need a current accredited-investor verification (Rule 506(c)); other roles pass. Used by LEGAL
    send/sign and FUND funding, next to `require_financial_eligibility`."""

    def has_permission(self, request: Request, view: "APIView") -> bool:
        require_accreditation_check(request.user)  # type: ignore[arg-type]
        return True
