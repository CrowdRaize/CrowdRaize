from typing import Any

from django.apps import AppConfig


class CrowdAuthConfig(AppConfig):
    """Authentication and authorization. The label differs from `django.contrib.auth` so the two can coexist."""

    name = "crowdraise.auth"
    label = "crowdauth"
    verbose_name = "Authentication"

    def ready(self) -> None:
        from crowdraise.audit import services as audit
        from crowdraise.auth import (
            admins,
            me,
            oauth,
            schema,  # noqa: F401  (registers the OpenAPI bearer scheme)
        )
        from crowdraise.platform import public_config

        oauth.register_providers()
        admins.register()
        audit.register_role_resolver(audit_role)
        me.register_me_extension(admins.me_block)
        public_config.register_public_feature("social_providers", social_providers)


def social_providers() -> list[str]:
    """The providers the sign-in screen may offer: configured for real, or any of them in fake mode."""
    from django.conf import settings

    from crowdraise.auth.oauth import SOCIAL_PROVIDERS
    from crowdraise.platform import providers

    available = []
    for name in SOCIAL_PROVIDERS:
        configured = str(getattr(settings, f"{name.upper()}_CLIENT_ID", "") or "")
        if providers.modes().get(f"oauth_{name}") == "fake" or configured:
            available.append(name)
    return available


def audit_role(user: Any) -> str:
    """A Super Admin's audit entries carry `super_admin` instead of `admin` (AUTH-F10)."""
    from crowdraise.auth.permissions import admin_profile_of

    profile = admin_profile_of(user)
    if profile is not None and profile.is_super_admin:
        return "super_admin"
    return str(user.role)
