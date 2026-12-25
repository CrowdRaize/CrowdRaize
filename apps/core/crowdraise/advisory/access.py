"""Who may talk about which startup (ADVS-F04, module rule 7). Checked on every create, read and message."""

from typing import Any

from crowdraise import advisory
from crowdraise.accounts.models import Role
from crowdraise.platform.errors import DomainError
from crowdraise.startups import services as startups
from crowdraise.startups.models import ModerationState, Startup

ROLE_FOR_MODE = {"investor_dd": Role.INVESTOR, "founder_advisor": Role.FOUNDER}


def _not_found() -> DomainError:
    return DomainError("not_found", "Not found.", 404)


def require_role(user: Any, *roles: str) -> None:
    if user.role not in roles:
        raise DomainError("forbidden_role", "Your account type cannot use this feature.", 403)


def require_session_access(user: Any, startup: Any, mode: str) -> Startup:
    """`startup` is an id or a `Startup`. Returns the startup, or raises `forbidden_role` / `not_found`."""
    require_role(user, ROLE_FOR_MODE[mode])
    startup_id = getattr(startup, "pk", startup)
    if mode == "founder_advisor":
        found = startups.get_owned(user, startup_id)
    else:
        try:
            found = startups.get_for_viewer(user, startup_id)
        except DomainError:
            other = Startup.objects.filter(pk=startup_id).first() if startups._is_uuid(startup_id) else None
            if other is None or not advisory.has_access(user, other):
                raise _not_found() from None
            found = other
    if found.moderation_state == ModerationState.REMOVED:  # no access rule overrides a removal
        raise _not_found()
    return found
