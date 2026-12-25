"""Who a domain event concerns (DASH-F06 rule 2). Only active founders and investors are returned."""

import logging
from typing import Any
from uuid import UUID

from crowdraise.dashboards import readers

logger = logging.getLogger(__name__)
RELATED = ("milestone_id", "release_id", "phase_id", "refund_id")


def _uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _resolve(event_type: str, payload: dict[str, Any]) -> set[UUID]:
    if (cid := _uuid(payload.get("contract_id"))) is not None:
        people = readers.contract_parties(cid)
        if people:
            return people
    for key in RELATED:
        if (oid := _uuid(payload.get(key))) is not None and (cid := readers.contract_of_related(key, oid)):
            people = readers.contract_parties(cid)
            if people:
                return people
    if (did := _uuid(payload.get("distribution_id"))) is not None:
        people = readers.distribution_recipients(did)
        if people:
            return people
    if (deal_id := _uuid(payload.get("deal_id"))) is not None:
        people = readers.deal_parties(deal_id)
        if people:
            return people
    if (sid := _uuid(payload.get("startup_id"))) is not None:
        if event_type == "progress.updated":
            return readers.watchers_of_startup(sid)
        owner = readers.startup_owner_id(sid)
        return {owner} if owner else set()
    return set()


def users_for(event_type: str, payload: dict[str, Any]) -> set[UUID]:
    people = _resolve(event_type, payload)
    if not people:
        logger.warning("dashboards.push_unresolved", extra={"event_type": event_type})
        return set()
    return readers.active_dashboard_users(people)
