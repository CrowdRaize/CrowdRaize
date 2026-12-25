"""The OAuth provider contract (AUTH-F06): a code in, a verified identity out."""

from dataclasses import dataclass
from typing import Protocol

from crowdraise.platform.errors import DomainError

INVALID_MESSAGE = "We couldn't sign you in with that provider. Try again."


class OAuthInvalid(DomainError):  # noqa: N818 - public name fixed by the spec
    """The provider answered, but the answer is not acceptable (bad code, bad token). `reason` is for logs only."""

    def __init__(self, reason: str) -> None:
        super().__init__("social_auth_failed", INVALID_MESSAGE, 400)
        self.reason = reason


@dataclass(frozen=True)
class OAuthIdentity:
    provider: str
    subject: str  # the provider's stable `sub`
    email: str  # lower-cased
    email_verified: bool
    full_name: str


class OAuthProvider(Protocol):
    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str, nonce: str | None) -> OAuthIdentity:
        """Swap an authorization code for a verified identity.

        Raises `ProviderError` on transport or HTTP failures and `OAuthInvalid` on an unusable response or token.
        """
        ...
