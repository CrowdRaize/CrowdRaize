"""Factories for the AUTH tests. One Argon2 hash is computed per run and shared, so building users stays fast."""

# factory_boy ships no complete type information; this file is its only user.
# mypy: disable-error-code="attr-defined,no-untyped-call"

from functools import lru_cache
from typing import Any, cast

import factory
from django.contrib.auth.hashers import make_password
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus

PASSWORD = "correct horse battery staple"  # noqa: S105 - a test value


@lru_cache(maxsize=1)
def _password_hash() -> str:
    return make_password(PASSWORD)


class _UserFactory(factory.django.DjangoModelFactory):  # type: ignore[type-arg]
    class Meta:
        model = User

    class Params:
        pending_email = factory.Trait(status=UserStatus.PENDING_EMAIL, email_verified_at=None)
        pending_onboarding = factory.Trait(status=UserStatus.PENDING_ONBOARDING)
        suspended = factory.Trait(status=UserStatus.SUSPENDED)
        deactivated = factory.Trait(status=UserStatus.DEACTIVATED)
        rejected = factory.Trait(status=UserStatus.REJECTED)
        social_only = factory.Trait(password=factory.LazyFunction(lambda: make_password(None)))

    email = factory.Sequence(lambda n: f"user{n}@example.com")
    full_name = "Test User"
    role = Role.FOUNDER
    status = UserStatus.ACTIVE
    email_verified_at = factory.LazyFunction(timezone.now)
    password = factory.LazyFunction(_password_hash)


def UserFactory(**fields: Any) -> User:  # noqa: N802 - used like the factory class it wraps
    """A saved user. Traits: `pending_email`, `pending_onboarding`, `suspended`, `deactivated`, `rejected`,
    `social_only`. The wrapper keeps call sites typed as `User`."""
    return cast(User, _UserFactory(**fields))


def AdminFactory(  # noqa: N802 - used like the factory class it wraps
    *,
    super: bool = False,
    permissions: list[str] | None = None,
    enrolled: bool = True,
    **fields: Any,  # noqa: A002 - reads best at call sites
) -> User:
    """A saved, active admin with an `AdminProfile`. `super=True` makes a Super Admin; `permissions` lists the areas.
    By default the admin has an authenticator app (a confirmed secret and no recovery codes); `enrolled=False` gives
    the first-login state."""
    import pyotp

    from crowdraise.auth.models import AdminProfile

    user = cast(User, _UserFactory(role=Role.ADMIN, **fields))
    profile = AdminProfile.objects.create(user=user, is_super_admin=super, permissions=permissions or [])
    if enrolled:
        profile.totp_secret = pyotp.random_base32(length=32)
        profile.totp_confirmed_at = timezone.now()
        profile.save(update_fields=["totp_secret", "totp_confirmed_at"])
    return user


def mfa_family(user: User) -> str:
    """A live session of `user` that passed the second factor; returns its family id (for `force_authenticate`)."""
    import uuid
    from datetime import timedelta

    from crowdraise.auth.models import RefreshToken

    now = timezone.now()
    row = RefreshToken.objects.create(
        user=user,
        family_id=uuid.uuid4(),
        jti=uuid.uuid4(),
        token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        mfa=True,
        family_started_at=now,
        expires_at=now + timedelta(hours=12),
    )
    return str(row.family_id)


def force_mfa(client: Any, user: User) -> None:
    """`force_authenticate` as `user` in a session that passed the second factor."""
    client.force_authenticate(user, token={"fam": mfa_family(user)})
