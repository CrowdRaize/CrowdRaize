"""Social sign-in with Google and LinkedIn (AUTH-F06). Views call these; they hold the rules."""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt as pyjwt
import structlog
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.accounts.status import set_status
from crowdraise.audit import services as audit
from crowdraise.auth import login, sessions
from crowdraise.auth.models import EmailToken, SocialAccount
from crowdraise.auth.oauth import SOCIAL_PROVIDERS, OAuthIdentity, OAuthInvalid
from crowdraise.platform import providers
from crowdraise.platform.errors import DomainError
from crowdraise.platform.providers import ProviderError, ProviderUnavailable

logger = structlog.get_logger(__name__)

SIGNUP_TYPE = "social_signup"
SIGNUP_ROLES = (Role.FOUNDER.value, Role.INVESTOR.value, Role.ENGINEER.value)
DEFAULT_NAME = "CrowdRaise user"
VERIFIER_PATTERN = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
PROVIDER_LABELS = {"google": "Google", "linkedin": "LinkedIn"}


@dataclass(frozen=True)
class NeedsRole:
    signup_token: str
    email: str
    full_name: str


def unknown_provider() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def token_invalid() -> DomainError:
    return DomainError(
        "token_invalid", "This sign-up link is invalid or has expired. Start again.", 400, {"resend_url": None}
    )


def allowed_redirect(uri: str) -> bool:
    return uri in {str(item).strip() for item in settings.AUTH_OAUTH_REDIRECT_URIS}


def _ttl() -> timedelta:
    return timedelta(minutes=int(settings.AUTH_SIGNUP_TOKEN_TTL_MINUTES))


def _signup_token(identity: OAuthIdentity) -> str:
    now = datetime.now(UTC)
    claims = {
        "typ": SIGNUP_TYPE,
        "provider": identity.provider,
        "sub": identity.subject,
        "email": identity.email,
        "name": identity.full_name,
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + _ttl()).timestamp()),
    }
    return pyjwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm="HS256")


def _read_signup_token(raw: str) -> dict[str, Any]:
    try:
        claims: dict[str, Any] = pyjwt.decode(
            raw, settings.JWT_SIGNING_KEY, algorithms=["HS256"], options={"require": ["exp", "jti", "sub"]}
        )
    except pyjwt.InvalidTokenError:
        raise token_invalid() from None
    if claims.get("typ") != SIGNUP_TYPE or claims.get("provider") not in SOCIAL_PROVIDERS:
        raise token_invalid()
    return claims


def _check_status(user: User) -> None:
    """The same gates as password login. An admin never signs in through a provider."""
    if user.role == Role.ADMIN:
        raise DomainError(
            "admin_password_only", "Admin accounts sign in with a password and an authenticator code.", 403
        )
    if user.status == UserStatus.DEACTIVATED:
        raise login.invalid_credentials()
    if user.status == UserStatus.SUSPENDED:
        raise DomainError("account_suspended", "This account is suspended. Contact support.", 403)


def _link(user: User, identity: OAuthIdentity) -> SocialAccount:
    """Attach the identity. A user whose email was never verified gets verified here, and loses the password: whoever
    pre-registered that address may have chosen it (pre-hijacking)."""
    if SocialAccount.objects.filter(user=user, provider=identity.provider).exists():
        raise OAuthInvalid("this account is already linked to another identity of the provider")
    account = SocialAccount.objects.create(
        user=user, provider=identity.provider, subject=identity.subject, email=identity.email
    )
    if user.status == UserStatus.PENDING_EMAIL:
        user.email_verified_at = timezone.now()
        user.set_unusable_password()
        user.save(update_fields=["email_verified_at", "password", "updated_at"])
        set_status(user, UserStatus.PENDING_ONBOARDING, actor=user)
        EmailToken.objects.filter(user=user, used_at__isnull=True).update(used_at=timezone.now())
        sessions.revoke_all(user, "status_changed")
        events.emit("user.email_verified", {"user_id": str(user.pk)}, dedupe_key=f"user.email_verified:{user.pk}")
    audit.record(
        actor=user,
        action="auth.social_linked",
        target_type="user",
        target_id=user.pk,
        data={"provider": identity.provider},
    )
    return account


def _sign_in(user: User, account: SocialAccount, request: Any, client: str) -> login.LoginResult:
    _check_status(user)
    account.last_login_at = timezone.now()
    account.save(update_fields=["last_login_at", "updated_at"])
    return login.finish_login(user, request, client=client, method=account.provider)


def _resolve(identity: OAuthIdentity, request: Any, client: str) -> login.LoginResult | None:
    """Sign in or link when the identity is known (by subject, then by email). None means a brand-new person."""
    account = (
        SocialAccount.objects.select_for_update().filter(provider=identity.provider, subject=identity.subject).first()
    )
    if account is not None:
        user = User.objects.select_for_update(no_key=True).get(pk=account.user_id)
        return _sign_in(user, account, request, client)
    by_email = User.objects.select_for_update(no_key=True).filter(email=identity.email).first()
    if by_email is None:
        return None
    _check_status(by_email)  # an admin is refused before anything is linked
    return _sign_in(by_email, _link(by_email, identity), request, client)


def social_sign_in(
    provider: str, *, code: str, code_verifier: str, redirect_uri: str, nonce: str | None, client: str, request: Any
) -> login.LoginResult | NeedsRole:
    if provider not in SOCIAL_PROVIDERS:
        raise unknown_provider()
    adapter = providers.get(f"oauth_{provider}")
    try:
        identity = adapter.exchange_code(code=code, code_verifier=code_verifier, redirect_uri=redirect_uri, nonce=nonce)
    except ProviderError:
        logger.warning("auth.social_provider_error", provider=provider)
        raise ProviderUnavailable(f"oauth_{provider}") from None
    if not identity.email_verified:
        raise DomainError(
            "social_email_unverified",
            f"Your {PROVIDER_LABELS[provider]} email isn't verified. "
            "Verify it there, or sign up with email and password.",
            400,
        )
    with transaction.atomic():
        result = _resolve(identity, request, client)
    if result is not None:
        return result
    return NeedsRole(_signup_token(identity), identity.email, identity.full_name)


def complete_role(
    *, signup_token: str, role: str, full_name: str | None, client: str, request: Any
) -> login.LoginResult:
    claims = _read_signup_token(signup_token)
    if not cache.add(f"auth:signup:{claims['jti']}", 1, int(_ttl().total_seconds())):
        raise token_invalid()
    identity = OAuthIdentity(
        provider=str(claims["provider"]),
        subject=str(claims["sub"]),
        email=str(claims.get("email", "")),
        email_verified=True,
        full_name=str(claims.get("name", "")),
    )
    name = (full_name or identity.full_name or "").strip() or DEFAULT_NAME
    try:
        with transaction.atomic():
            existing = _resolve(identity, request, client)
            if existing is not None:
                return existing
            return _create_user(identity, role, name, request, client)
    except IntegrityError:  # a parallel request created the same person
        with transaction.atomic():
            existing = _resolve(identity, request, client)
        if existing is None:
            raise
        return existing


def _create_user(identity: OAuthIdentity, role: str, name: str, request: Any, client: str) -> login.LoginResult:
    user = User(
        email=identity.email,
        full_name=name[:120],
        role=role,
        status=UserStatus.PENDING_EMAIL,
        email_verified_at=timezone.now(),
    )
    user.set_unusable_password()
    user.save()
    set_status(user, UserStatus.PENDING_ONBOARDING, actor=user)  # the provider proved the mailbox
    account = SocialAccount.objects.create(
        user=user, provider=identity.provider, subject=identity.subject, email=identity.email
    )
    events.emit(
        "user.registered",
        {"user_id": str(user.pk), "role": role, "method": identity.provider},
        dedupe_key=f"user.registered:{user.pk}",
    )
    events.emit("user.email_verified", {"user_id": str(user.pk)}, dedupe_key=f"user.email_verified:{user.pk}")
    audit.record(
        actor=user,
        action="auth.registered",
        target_type="user",
        target_id=user.pk,
        data={"role": role, "method": identity.provider},
    )
    return _sign_in(user, account, request, client)
