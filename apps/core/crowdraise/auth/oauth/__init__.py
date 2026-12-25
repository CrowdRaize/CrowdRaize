"""OAuth providers `oauth_google` and `oauth_linkedin` (AUTH-F06), registered with the provider registry."""

from crowdraise.auth.oauth.base import OAuthIdentity, OAuthInvalid, OAuthProvider
from crowdraise.auth.oauth.fake import FakeOAuth
from crowdraise.auth.oauth.oidc import OidcOAuth
from crowdraise.platform import providers

SOCIAL_PROVIDERS = ("google", "linkedin")

__all__ = [
    "SOCIAL_PROVIDERS",
    "FakeOAuth",
    "OAuthIdentity",
    "OAuthInvalid",
    "OAuthProvider",
    "OidcOAuth",
    "register_providers",
]


def register_providers() -> None:
    for name in SOCIAL_PROVIDERS:
        providers.register(
            f"oauth_{name}",
            interface=OAuthProvider,
            real=lambda name=name: OidcOAuth(name),  # type: ignore[misc]
            fake=lambda name=name: FakeOAuth(name),  # type: ignore[misc]
            timeout_s=10.0,
        )
