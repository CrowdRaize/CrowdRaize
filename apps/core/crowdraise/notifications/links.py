"""Web paths to links of the mobile app (MOB-F01).

The server maps them, so an installed app stays correct when web paths change. It lives beside the paths and not in
`mobile`, because `deliver` needs it and `mobile` already depends on this app."""

import re
from typing import Any
from uuid import UUID

SCHEME = "crowdraise://"
HOME = f"{SCHEME}notifications"  # every path without a screen in the app opens the list
PAYMENT_TYPES = ("phase.", "payment.", "refund.")
MILESTONE_TYPES = ("milestone.", "release.")
_PAGE = re.compile(r"/(deals|contracts|disputes)/([0-9a-fA-F-]{36})(?![^/?#])")


def _uuid(value: Any) -> str | None:
    try:
        return str(UUID(str(value)))
    except ValueError:
        return None


def to_app_link(path: str, event_type: str, payload: dict[str, Any]) -> str:
    if path.startswith(("/onboarding/", "/account-status")):
        return f"{SCHEME}onboarding"
    if path.startswith("/settings/"):
        return f"{SCHEME}settings"
    match = _PAGE.match(path)
    target = _uuid(match[2]) if match else None
    if match is None or target is None:
        return HOME
    link = f"{SCHEME}{match[1]}/{target}"
    if match[1] != "contracts":
        return link
    if path.endswith("#payments") or event_type.startswith(PAYMENT_TYPES):
        return f"{link}?tab=payments"
    milestone = _uuid(payload.get("milestone_id"))
    if milestone and ("tab=milestones" in path or event_type.startswith(MILESTONE_TYPES)):
        return f"{link}/milestones/{milestone}"
    return link
