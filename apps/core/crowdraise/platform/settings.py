"""`from crowdraise.platform import settings as platform_settings` (PLAT-F20). Implementation: `settings_service`."""

from crowdraise.platform.settings_service import (
    clear_validators,
    get,
    get_many,
    public,
    register_validator,
    set,
    set_many,
)

__all__ = ["clear_validators", "get", "get_many", "public", "register_validator", "set", "set_many"]
