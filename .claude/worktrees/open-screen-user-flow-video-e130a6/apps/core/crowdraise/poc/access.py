"""Team and owner object-level access helpers for PoC Studio endpoints (POC-F05+)."""

from __future__ import annotations

import re

from crowdraise.accounts.models import User
from crowdraise.auth.permissions import FORBIDDEN_ROLE_MESSAGE
from crowdraise.platform.errors import DomainError
from crowdraise.poc import members
from crowdraise.poc.models import PocSite

POC_ID_RE = re.compile(r"^[a-z0-9]{10}$")


def get_poc_for_team(user: User, poc_id: str) -> PocSite:
    """Return `PocSite` if `poc_id` exists and `user` is an active team member; else 404 `not_found`."""
    if not isinstance(poc_id, str) or not POC_ID_RE.fullmatch(poc_id):
        raise DomainError("not_found", "Not found.", 404)
    poc = PocSite.objects.select_related("startup", "live_version").filter(poc_id=poc_id).first()
    if poc is None or not members.is_team_member(user, poc.startup):
        raise DomainError("not_found", "Not found.", 404)
    return poc


def get_poc_for_owner(user: User, poc_id: str) -> PocSite:
    """Return `PocSite` if `user` is the startup owner; 403 for team editors, 404 for non-team users."""
    poc = get_poc_for_team(user, poc_id)
    if not members.is_owner(user, poc.startup):
        raise DomainError("forbidden_role", FORBIDDEN_ROLE_MESSAGE, 403)
    return poc
