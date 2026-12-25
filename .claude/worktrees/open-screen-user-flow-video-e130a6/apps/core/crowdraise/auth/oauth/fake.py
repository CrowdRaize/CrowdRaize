"""The fake OAuth provider for automated runs and local development (A-03). No network, no secrets."""

from typing import Any

from crowdraise.auth.oauth.base import OAuthIdentity, OAuthInvalid
from crowdraise.platform.providers import ProviderError

DEFAULT_NAME = "Test User"


class FakeOAuth:
    """`code` is `fake:<sub>:<email>:<verified 1|0>[:<name>]`; `fake:error` simulates a provider outage."""

    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str, nonce: str | None) -> OAuthIdentity:
        self.calls.append(
            (
                "exchange_code",
                {"code": code, "code_verifier": code_verifier, "redirect_uri": redirect_uri, "nonce": nonce},
            )
        )
        if code == "fake:error":
            raise ProviderError("fake provider failure")
        parts = code.split(":", 4)
        if len(parts) < 4 or parts[0] != "fake" or not parts[1] or "@" not in parts[2] or parts[3] not in ("0", "1"):
            raise OAuthInvalid("malformed fake code")
        name = parts[4].strip() if len(parts) == 5 and parts[4].strip() else DEFAULT_NAME
        return OAuthIdentity(self.provider, parts[1], parts[2].strip().lower(), parts[3] == "1", name)
