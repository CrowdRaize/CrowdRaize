"""Deadlock detection and the private overlap check (NEGO-F10).

SECURITY RULE (SEC-3, SEC-9): `compute_overlap` is the only code that compares the two parties' limits, and what it
returns is one bit. No limit, and nothing derived from one, may reach a shared message, API response, WebSocket event,
notification, audit entry, log line or AI prompt. The audit log does not even carry the bit.
"""

import datetime as dt
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

import structlog
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from crowdraise.audit import services as audit
from crowdraise.deals import benchmarks, messages, positions, terms
from crowdraise.deals.agent import shape as shape_output
from crowdraise.deals.models import (
    AgentOutput,
    Deal,
    DealDeadlockEpisode,
    DealStatus,
    Party,
    SenderKind,
    Term,
    TermState,
)
from crowdraise.platform import rt

logger = structlog.get_logger(__name__)

Episode = DealDeadlockEpisode
OVERLAP, NO_OVERLAP = "overlap", "no_overlap"


def compute_overlap(position_a: tuple[Any, str], position_b: tuple[Any, str]) -> str:
    """`overlap` when some value satisfies both positions, else `no_overlap`. Each position is `(limit, direction)`.

    A `min` position accepts values at or above its limit, a `max` position values at or below it. Equal limits count
    as overlap; two `min` or two `max` positions always overlap. Pure: no I/O."""
    (limit_a, direction_a), (limit_b, direction_b) = (
        (Decimal(str(position_a[0])), position_a[1]),
        (
            Decimal(str(position_b[0])),
            position_b[1],
        ),
    )
    if direction_a == direction_b:
        return OVERLAP
    low, high = (limit_a, limit_b) if direction_a == "min" else (limit_b, limit_a)
    return OVERLAP if low <= high else NO_OVERLAP


# --- condition -------------------------------------------------------------------------------------------------------


def _is_stuck(term: Term, now: dt.datetime) -> bool:
    if term.state != TermState.UNDER_DISCUSSION:
        return False
    if term.discussion_count >= int(settings.NEGO_DEADLOCK_EXCHANGES):
        return True
    started = term.discussion_started_at
    return started is not None and now - started >= dt.timedelta(hours=int(settings.NEGO_DEADLOCK_HOURS))


def evaluate(deal_id: Any, term_keys: Iterable[str] | None = None) -> None:
    """Open an episode for every stuck term of an open deal (one transaction per deal)."""
    with transaction.atomic():
        deal = Deal.objects.select_related("startup").select_for_update(no_key=True).filter(pk=deal_id).first()
        if deal is None or deal.status != DealStatus.OPEN:
            return
        rows = Term.objects.select_for_update().filter(deal=deal, state=TermState.UNDER_DISCUSSION)
        if term_keys is not None:
            rows = rows.filter(key__in=list(term_keys))
        now = timezone.now()
        for term in rows:
            if (
                _is_stuck(term, now)
                and not Episode.objects.filter(deal=deal, term_key=term.key, closed_at=None).exists()
            ):
                _open(deal, term, now)


def scan() -> int:
    """The time rule (beat, every 15 minutes): evaluate each open deal with a possibly stuck term."""
    cutoff = timezone.now() - dt.timedelta(hours=int(settings.NEGO_DEADLOCK_HOURS))
    open_episode = Episode.objects.filter(deal=OuterRef("deal"), term_key=OuterRef("key"), closed_at=None)
    stuck = (
        Term.objects.filter(deal__status=DealStatus.OPEN, state=TermState.UNDER_DISCUSSION)
        .filter(Q(discussion_count__gte=int(settings.NEGO_DEADLOCK_EXCHANGES)) | Q(discussion_started_at__lte=cutoff))
        .exclude(Exists(open_episode))
        .values_list("deal_id", flat=True)
        .distinct()
    )
    deal_ids = list(stuck)
    for deal_id in deal_ids:
        evaluate(deal_id)
    return len(deal_ids)


# --- opening an episode ----------------------------------------------------------------------------------------------


def _open(deal: Deal, term: Term, now: dt.datetime) -> None:
    last = (
        Episode.objects.filter(deal=deal, term_key=term.key)
        .order_by("-number")
        .values_list("number", flat=True)
        .first()
    )
    try:
        with transaction.atomic():
            episode = Episode.objects.create(deal=deal, term_key=term.key, number=(last or 0) + 1, opened_at=now)
    except IntegrityError:
        return  # another worker opened it first
    audit.record(
        actor=None,
        action="deal.deadlock_opened",
        target_type="deal",
        target_id=deal.pk,
        data={"deal_id": str(deal.pk), "term_key": term.key, "number": episode.number},
    )
    if not _run_check(deal, episode):
        _nudge(deal, episode)


def _label(term_key: str) -> str:
    return terms.TERM_SPECS[term_key].label


def _private_notes(deal: Deal, episode: Episode, result: str | None, text: str) -> None:
    """One private `deadlock_note` per party (no numbers, no AI), published on each party's own channel."""
    for party in (Party.FOUNDER, Party.INVESTOR):
        note = AgentOutput.objects.create(
            deal=deal,
            party=party,
            kind=AgentOutput.Kind.DEADLOCK_NOTE,
            content={"term_key": episode.term_key, "episode": episode.number, "result": result, "text": text},
            ai_generated=False,
        )
        rt.publish(f"room:{deal.pk}:party:{party}", "agent.output", {"run_id": None, "outputs": [shape_output(note)]})


def _nudge(deal: Deal, episode: Episode) -> None:
    """Once per episode, identical whether zero or one party has set a position (so it reveals nothing)."""
    label = _label(episode.term_key)
    episode.nudged_at = timezone.now()
    episode.save(update_fields=["nudged_at", "updated_at"])
    messages.post_system_message(
        deal,
        f"{label} has been under discussion for a while. If each of you sets a private position for it, CrowdRaise "
        "can tell you whether your positions overlap, without showing either limit.",
        {"kind": "deadlock_nudge", "term_key": episode.term_key},
        kind=SenderKind.ORCHESTRATOR,
    )
    _private_notes(deal, episode, None, f"Set a private position for {label} to check for overlap.")


# --- the overlap check -----------------------------------------------------------------------------------------------


def _run_check(deal: Deal, episode: Episode) -> bool:
    """Run the one overlap check of this episode if both positions exist. Returns True when it ran."""
    if episode.checked_at is not None:
        return False
    rows = positions.both_for_term(deal, episode.term_key)
    if Party.FOUNDER not in rows or Party.INVESTOR not in rows:
        return False
    result = compute_overlap(
        (rows[Party.FOUNDER].limit_value, rows[Party.FOUNDER].direction),
        (rows[Party.INVESTOR].limit_value, rows[Party.INVESTOR].direction),
    )
    del rows
    label = _label(episode.term_key)
    episode.result, episode.checked_at = result, timezone.now()
    episode.save(update_fields=["result", "checked_at", "updated_at"])
    text = f"Your positions overlap on {label}. Keep negotiating." if result == OVERLAP else f"No overlap on {label}."
    reference = _market_reference(deal, episode.term_key)
    message = messages.post_system_message(
        deal,
        f"{text} {reference}" if reference else text,
        {"kind": "overlap_check", "term_key": episode.term_key, "result": result},
        kind=SenderKind.ORCHESTRATOR,
    )
    rt.publish(
        f"room:{deal.pk}",
        "orchestrator.proposal",
        {"term_key": episode.term_key, "result": result, "message_id": str(message.pk)},
    )
    verdict = "overlap" if result == OVERLAP else "do not overlap"
    _private_notes(
        deal,
        episode,
        result,
        f"Your private position and the other party's {verdict} on {label}; neither limit was shown.",
    )
    audit.record(
        actor=None,
        action="deal.overlap_checked",
        target_type="deal",
        target_id=deal.pk,
        data={"deal_id": str(deal.pk), "term_key": episode.term_key, "number": episode.number},
    )
    return True


def _market_reference(deal: Deal, term_key: str) -> str:
    found = benchmarks.cached(deal.startup.stage, deal.startup.industry, term_key)
    if not found or found.get("source") in (None, "none") or not found.get("summary"):
        return ""
    source = "knowledge base" if found["source"] == "kb" else str(found["source"])
    return f"Market reference (information only): {found['summary']} (source: {source})."


# --- hooks -----------------------------------------------------------------------------------------------------------


def on_term_change(deal: Deal, term: Term, kind: str, previous: dict[str, Any] | None) -> None:
    """Term change hook (inside the transaction): movement closes the episode and restarts the clocks."""
    reasons = {"value_changed": "value_changed", "confirmed": "confirmed", "removed": "removed"}
    reason = reasons.get(kind)
    if reason is None:
        return
    Episode.objects.filter(deal=deal, term_key=term.key, closed_at=None).update(
        closed_at=timezone.now(), closed_reason=reason, updated_at=timezone.now()
    )
    if kind == "value_changed":
        Term.objects.filter(pk=term.pk).update(discussion_count=0, discussion_started_at=timezone.now())
        term.discussion_count, term.discussion_started_at = 0, timezone.now()


def on_position_change(deal: Deal, party: str, changed: set[str]) -> None:
    """Positions hook: a position set during an open, unchecked episode may complete the pair."""
    if deal.status != DealStatus.OPEN:
        return
    for episode in Episode.objects.select_for_update().filter(deal=deal, term_key__in=changed, closed_at=None):
        _run_check(deal, episode)


def register() -> None:
    terms.register_change_hook(on_term_change)
    if on_position_change not in positions.on_change:
        positions.on_change.append(on_position_change)
