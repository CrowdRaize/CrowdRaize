"""Real OIDC adapters for Google and LinkedIn (AUTH-F06).

Endpoints live in `PROVIDER_CONFIG`, so a change on the provider's side is a one-line edit. Checked against each
provider's `/.well-known/openid-configuration` on 2026-12-03."""

import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from django.conf import settings
from jwt import PyJWK, PyJWKSet

from crowdraise.auth.oauth.base import OAuthIdentity, OAuthInvalid
from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError

JWKS_TTL_SECONDS = 3600
ALGORITHMS = ["RS256"]
LEEWAY_SECONDS = 30


@dataclass(frozen=True)
class OidcConfig:
    token_url: str
    jwks_url: str
    issuers: tuple[str, ...]
    client_id_setting: str
    client_secret_setting: str
    send_code_verifier: bool  # LinkedIn's discovery document does not advertise PKCE; see the AUTH-F06 report
    nonce_required: bool  # Google echoes the nonce it was given; LinkedIn only when the app sent one


PROVIDER_CONFIG: dict[str, OidcConfig] = {
    "google": OidcConfig(
        token_url="https://oauth2.googleapis.com/token",  # noqa: S106 - a URL, not a secret
        jwks_url="https://www.googleapis.com/oauth2/v3/certs",
        issuers=("https://accounts.google.com", "accounts.google.com"),
        client_id_setting="GOOGLE_CLIENT_ID",
        client_secret_setting="GOOGLE_CLIENT_SECRET",  # noqa: S106 - a setting name, not a secret
        send_code_verifier=True,
        nonce_required=True,
    ),
    "linkedin": OidcConfig(
        token_url="https://www.linkedin.com/oauth/v2/accessToken",  # noqa: S106 - a URL, not a secret
        jwks_url="https://www.linkedin.com/oauth/openid/jwks",
        issuers=("https://www.linkedin.com/oauth",),
        client_id_setting="LINKEDIN_CLIENT_ID",
        client_secret_setting="LINKEDIN_CLIENT_SECRET",  # noqa: S106 - a setting name, not a secret
        send_code_verifier=False,
        nonce_required=False,
    ),
}

_jwks_cache: dict[str, tuple[float, PyJWKSet]] = {}
_jwks_lock = threading.Lock()


def clear_jwks_cache() -> None:
    with _jwks_lock:
        _jwks_cache.clear()


class OidcOAuth:
    """Authorization-code exchange plus ID-token verification for one provider."""

    def __init__(self, provider: str) -> None:
        self.provider = provider
        self.config = PROVIDER_CONFIG[provider]
        self._http = providers.http_client(f"oauth_{provider}")

    def exchange_code(self, *, code: str, code_verifier: str, redirect_uri: str, nonce: str | None) -> OAuthIdentity:
        client_id = str(getattr(settings, self.config.client_id_setting))
        client_secret = str(getattr(settings, self.config.client_secret_setting))
        if not client_id or not client_secret:
            raise ProviderError(f"{self.provider} client credentials are not set")
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
        }
        if self.config.send_code_verifier:
            form["code_verifier"] = code_verifier
        id_token = self._request_id_token(form)
        claims = self._verify(id_token, client_id, nonce)
        return self._identity(claims)

    def _request_id_token(self, form: dict[str, str]) -> str:
        try:
            response = self._http.post(self.config.token_url, data=form, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise ProviderError(f"{self.provider} token endpoint is unreachable") from exc
        if response.status_code >= 500:
            raise ProviderError(f"{self.provider} token endpoint answered {response.status_code}")
        if response.status_code >= 400:
            raise OAuthInvalid(f"token endpoint refused the code ({response.status_code})")
        try:
            token = response.json().get("id_token")
        except (ValueError, AttributeError):
            raise OAuthInvalid("token endpoint sent an unreadable answer") from None
        if not isinstance(token, str) or not token:
            raise OAuthInvalid("no id_token in the answer")
        return token

    def _signing_key(self, id_token: str) -> PyJWK:
        try:
            kid = jwt.get_unverified_header(id_token).get("kid")
        except jwt.InvalidTokenError:
            raise OAuthInvalid("id_token header is unreadable") from None
        for key in self._jwks().keys:
            if key.key_id == kid:
                return key
        raise OAuthInvalid("no signing key matches the id_token")

    def _jwks(self) -> PyJWKSet:
        """The provider's key set, fetched at most once an hour."""
        with _jwks_lock:
            cached = _jwks_cache.get(self.provider)
            if cached is not None and time.monotonic() - cached[0] < JWKS_TTL_SECONDS:
                return cached[1]
            try:
                response = self._http.get(self.config.jwks_url)
            except httpx.HTTPError as exc:
                raise ProviderError(f"{self.provider} key set is unreachable") from exc
            if response.status_code != 200:
                raise ProviderError(f"{self.provider} key set answered {response.status_code}")
            try:
                key_set = PyJWKSet.from_dict(response.json())
            except (ValueError, jwt.PyJWTError):
                raise ProviderError(f"{self.provider} key set is unreadable") from None
            _jwks_cache[self.provider] = (time.monotonic(), key_set)
            return key_set

    def _verify(self, id_token: str, client_id: str, nonce: str | None) -> dict[str, Any]:
        key = self._signing_key(id_token)
        try:
            claims: dict[str, Any] = jwt.decode(
                id_token,
                key.key,
                algorithms=ALGORITHMS,
                audience=client_id,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.InvalidTokenError as exc:
            raise OAuthInvalid(f"id_token rejected: {type(exc).__name__}") from None
        if claims.get("iss") not in self.config.issuers:
            raise OAuthInvalid("id_token issuer is wrong")
        token_nonce = claims.get("nonce")
        if nonce is not None and (token_nonce is not None or self.config.nonce_required) and token_nonce != nonce:
            raise OAuthInvalid("id_token nonce does not match")
        return claims

    def _identity(self, claims: dict[str, Any]) -> OAuthIdentity:
        email = claims.get("email")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject or not isinstance(email, str) or "@" not in email:
            raise OAuthInvalid("id_token has no usable subject or email")
        verified = claims.get("email_verified")
        name = claims.get("name")
        return OAuthIdentity(
            provider=self.provider,
            subject=subject,
            email=email.strip().lower(),
            email_verified=verified is True or verified == "true",
            full_name=name.strip() if isinstance(name, str) else "",
        )
