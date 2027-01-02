"""MATCH-F02 services: score persistence, batch recomputation, freshness checks, and notifications."""

from __future__ import annotations

import time
from collections.abc import Iterable
from datetime import timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

import structlog
from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.notifications import notify
from crowdraise.onboarding import profiles
from crowdraise.onboarding.accreditation import service as accreditation_service
from crowdraise.onboarding.models import InvestorProfile
from crowdraise.startups import services as startups_services
from crowdraise.startups.models import ModerationState, Startup, StartupStatus

from . import search_docs
from .constants import FORBIDDEN_WORDING, MATCH_DISCLAIMER, MATCH_HIGH_THRESHOLD, MATCH_WEIGHTS, MATCH_WEIGHTS_VERSION
from .engagement import engagement_state
from .models import MatchScore
from .pagination import KeysetCursor, parse_cursor_datetime, parse_cursor_int, parse_cursor_uuid
from .scoring import InvestorPrefs, StartupFacts, inputs_hash, reasons_for, score, startup_hash

logger = structlog.get_logger(__name__)

_BATCH_SIZE = 500
_RECONCILE_PAIR_LIMIT = 50_000
_NON_SCORABLE_RETENTION_DAYS = 30
_UPDATE_FIELDS = [
    "score",
    "breakdown",
    "neutral_factors",
    "weights_version",
    "prefs_hash",
    "startup_hash",
    "computed_at",
]


# What `StartupFacts` is made of.
_FACT_FIELDS = ("pk", "industry", "stage", "funding_ask_minor", "currency")


def active_investors() -> QuerySet[User]:
    """Return all active investor users."""
    return User.objects.filter(role=Role.INVESTOR, status=UserStatus.ACTIVE)


def scorable_startups() -> QuerySet[Startup]:
    """Return all startups eligible for scoring and discovery."""
    return Startup.objects.filter(status=StartupStatus.PUBLISHED, moderation_state=ModerationState.VISIBLE)


def _assert_clean_body(body: str) -> None:
    lowered = body.lower()
    for term in FORBIDDEN_WORDING:
        if term in lowered:
            raise AssertionError(f"Forbidden wording {term!r} found in match notification: {body!r}")


def _prefs_map_for_investors(investors: list[User]) -> dict[UUID, InvestorPrefs]:
    if not investors:
        return {}
    rows = {row.user_id: row for row in InvestorProfile.objects.filter(user_id__in=[u.pk for u in investors])}
    empty = InvestorPrefs.from_preferences(None)
    result: dict[UUID, InvestorPrefs] = {}
    for inv in investors:
        row = rows.get(inv.pk)
        if row is None or not (
            row.industries
            or row.stages
            or row.ticket_min_minor is not None
            or row.ticket_max_minor is not None
            or row.risk_appetite
        ):
            result[inv.pk] = empty
        else:
            result[inv.pk] = InvestorPrefs(
                industries=tuple(row.industries),
                stages=tuple(row.stages),
                ticket_min_minor=row.ticket_min_minor,
                ticket_max_minor=row.ticket_max_minor,
                currency=row.currency or None,
                risk_appetite=row.risk_appetite or None,
            )
    return result


def upsert_scores(pairs: Iterable[tuple[User, InvestorPrefs, Startup]]) -> list[MatchScore]:
    """Compute scores for pairs and bulk-upsert in batches of 500."""
    now = timezone.now()
    stored: list[MatchScore] = []
    batch: list[MatchScore] = []

    for investor, prefs, startup in pairs:
        facts = StartupFacts.from_startup(startup)
        res = score(prefs, facts)
        row = MatchScore(
            investor=investor,
            startup=startup,
            score=res.score,
            breakdown={k: str(v) for k, v in res.breakdown.items()},
            neutral_factors=list(res.neutral_factors),
            weights_version=res.weights_version,
            prefs_hash=inputs_hash(prefs),
            startup_hash=startup_hash(facts),
            computed_at=now,
        )
        batch.append(row)
        if len(batch) >= _BATCH_SIZE:
            MatchScore.objects.bulk_create(
                batch,
                update_conflicts=True,
                unique_fields=["investor", "startup"],
                update_fields=_UPDATE_FIELDS,
            )
            stored.extend(batch)
            batch = []

    if batch:
        MatchScore.objects.bulk_create(
            batch,
            update_conflicts=True,
            unique_fields=["investor", "startup"],
            update_fields=_UPDATE_FIELDS,
        )
        stored.extend(batch)

    return stored


def recompute_for_investor(investor_id: UUID | str) -> int:
    """Recompute scores for one active investor across all scorable startups (never notifies)."""
    t0 = time.monotonic()
    investor = active_investors().filter(pk=investor_id).first()
    if investor is None:
        return 0
    prefs = InvestorPrefs.from_preferences(profiles.get_investor_preferences(investor))
    startups = list(scorable_startups())
    rows = upsert_scores((investor, prefs, s) for s in startups)
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info("matching.recomputed", scope="investor", id=str(investor_id), rows=len(rows), ms=elapsed_ms)
    return len(rows)


def _notify_for_startup_pair(investor_id: UUID, startup: Startup, reason: Literal["published", "edited"]) -> None:
    with transaction.atomic():
        row = MatchScore.objects.select_for_update().filter(investor_id=investor_id, startup_id=startup.pk).first()
        if row is None:
            return
        now = timezone.now()
        payload = {
            "startup_id": str(startup.pk),
            "score": row.score,
            "disclaimer": MATCH_DISCLAIMER,
            "advisory_scope": "information_only",
        }
        path = f"/startups/{startup.pk}/view?src=notification"

        if row.score >= MATCH_HIGH_THRESHOLD and row.notified_type != "match.high":
            body = f"{startup.name} fits your stated investment preferences ({row.score}% match). {MATCH_DISCLAIMER}"
            _assert_clean_body(body)
            notify(
                investor_id,
                "match.high",
                body=body,
                payload=payload,
                path=path,
                dedupe_key=f"match.high:{investor_id}:{startup.pk}",
            )
            row.notified_type = "match.high"
            row.notified_at = now
            row.save(update_fields=["notified_type", "notified_at", "updated_at"])
        elif (
            reason == "published"
            and Decimal(str(row.breakdown.get("industry", "0"))) == Decimal("1")
            and row.notified_type == ""
        ):
            body = f"{startup.name} was just published in an industry you follow. {MATCH_DISCLAIMER}"
            _assert_clean_body(body)
            notify(
                investor_id,
                "startup.published",
                body=body,
                payload=payload,
                path=path,
                dedupe_key=f"startup.published:{investor_id}:{startup.pk}",
            )
            row.notified_type = "startup.published"
            row.notified_at = now
            row.save(update_fields=["notified_type", "notified_at", "updated_at"])


def recompute_for_startup(startup_id: UUID | str, *, reason: Literal["published", "edited"]) -> int:
    """Recompute scores for one scorable startup across all active investors, then notify."""
    t0 = time.monotonic()
    startup = scorable_startups().filter(pk=startup_id).first()
    if startup is None:
        return 0
    investors = list(active_investors())
    prefs_map = _prefs_map_for_investors(investors)
    rows = upsert_scores((inv, prefs_map[inv.pk], startup) for inv in investors)

    if reason in {"published", "edited"}:
        for inv in investors:
            _notify_for_startup_pair(inv.pk, startup, reason)

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    logger.info("matching.recomputed", scope="startup", id=str(startup_id), rows=len(rows), ms=elapsed_ms)
    return len(rows)


def ensure_fresh_for_investor(investor: User, startup_ids: list[UUID] | None = None) -> bool:
    """Ensure scores for `investor` are fresh; recomputes inline up to MATCH_INLINE_RECOMPUTE_MAX.

    Returns True when scores are fresh, False when an async recompute was enqueued.
    """
    from .tasks import recompute_investor

    prefs = InvestorPrefs.from_preferences(profiles.get_investor_preferences(investor))
    p_hash = inputs_hash(prefs)

    qs = scorable_startups()
    if startup_ids is not None:
        qs = qs.filter(pk__in=startup_ids)

    total_scorable = qs.count() if startup_ids is not None else None
    max_inline: int = getattr(settings, "MATCH_INLINE_RECOMPUTE_MAX", 2000)

    if startup_ids is None:
        rows = list(qs.values_list(*_FACT_FIELDS, named=True)[: max_inline + 1])
        if len(rows) > max_inline:
            scorable_count = scorable_startups().count()
            fresh_count = MatchScore.objects.filter(
                investor=investor,
                startup__status=StartupStatus.PUBLISHED,
                startup__moderation_state=ModerationState.VISIBLE,
                prefs_hash=p_hash,
                weights_version=MATCH_WEIGHTS_VERSION,
            ).count()
            if fresh_count < scorable_count:
                recompute_investor.delay(str(investor.pk))
                return False
            return True
    else:
        _ = total_scorable
        rows = list(qs.values_list(*_FACT_FIELDS, named=True))
    if not rows:
        return True

    # This runs on every feed request, so it reads only the scored fields and hashes equal facts once. Full startups
    # are loaded only for the stale ones.
    existing = {
        startup_id: hashes
        for startup_id, *hashes in MatchScore.objects.filter(
            investor=investor, startup_id__in=[row.pk for row in rows]
        ).values_list("startup_id", "prefs_hash", "startup_hash", "weights_version")
    }
    hash_of: dict[StartupFacts, str] = {}
    stale: list[UUID] = []
    for row in rows:
        facts = StartupFacts.from_startup(row)
        if facts not in hash_of:
            hash_of[facts] = startup_hash(facts)
        if existing.get(row.pk) != [p_hash, hash_of[facts], MATCH_WEIGHTS_VERSION]:
            stale.append(row.pk)

    if stale:
        upsert_scores((investor, prefs, startup) for startup in qs.filter(pk__in=stale))
    return True


def rebuild_all(*, investor_id: UUID | None = None, startup_id: UUID | None = None) -> tuple[int, int, int]:
    """Recompute scores for the selected scope without sending notifications.

    Returns (scored_rows, investor_count, startup_count).
    """
    inv_qs = active_investors()
    if investor_id is not None:
        inv_qs = inv_qs.filter(pk=investor_id)
    st_qs = scorable_startups()
    if startup_id is not None:
        st_qs = st_qs.filter(pk=startup_id)

    investors = list(inv_qs)
    startups = list(st_qs)
    if not investors or not startups:
        return 0, len(investors), len(startups)

    prefs_map = _prefs_map_for_investors(investors)
    rows = upsert_scores((inv, prefs_map[inv.pk], s) for inv in investors for s in startups)
    return len(rows), len(investors), len(startups)


def reconcile_scores() -> dict[str, int]:
    """Daily beat job: delete stale non-scorable/inactive rows, recompute outdated versions and missing pairs."""
    cutoff = timezone.now() - timedelta(days=_NON_SCORABLE_RETENTION_DAYS)

    deleted_inactive, _ = MatchScore.objects.filter(
        ~Q(investor__role=Role.INVESTOR, investor__status=UserStatus.ACTIVE)
    ).delete()
    deleted_non_scorable, _ = MatchScore.objects.filter(
        ~Q(startup__status=StartupStatus.PUBLISHED, startup__moderation_state=ModerationState.VISIBLE),
        computed_at__lt=cutoff,
        startup__updated_at__lt=cutoff,
    ).delete()

    investors = list(active_investors())
    startups = list(scorable_startups())
    prefs_map = _prefs_map_for_investors(investors)
    inv_by_id = {u.pk: u for u in investors}
    st_by_id = {s.pk: s for s in startups}

    existing_pairs = set(
        MatchScore.objects.filter(investor__in=investors, startup__in=startups).values_list("investor_id", "startup_id")
    )
    outdated_pairs = list(
        MatchScore.objects.filter(investor__in=investors, startup__in=startups)
        .exclude(weights_version=MATCH_WEIGHTS_VERSION)
        .values_list("investor_id", "startup_id")
    )

    to_score: list[tuple[User, InvestorPrefs, Startup]] = []
    truncated = False

    for inv_id, st_id in outdated_pairs:
        if len(to_score) >= _RECONCILE_PAIR_LIMIT:
            truncated = True
            break
        to_score.append((inv_by_id[inv_id], prefs_map[inv_id], st_by_id[st_id]))

    if not truncated:
        for inv in investors:
            if truncated:
                break
            for s in startups:
                if (inv.pk, s.pk) not in existing_pairs:
                    if len(to_score) >= _RECONCILE_PAIR_LIMIT:
                        truncated = True
                        break
                    to_score.append((inv, prefs_map[inv.pk], s))

    if truncated:
        logger.warning("matching.reconcile_truncated", limit=_RECONCILE_PAIR_LIMIT)

    scored = len(upsert_scores(to_score)) if to_score else 0
    docs_synced = search_docs.sync_missing()
    counts = {
        "scored": scored,
        "deleted_inactive": deleted_inactive,
        "deleted_non_scorable": deleted_non_scorable,
        "search_docs_synced": docs_synced,
    }
    logger.info("matching.reconciled", **counts)
    return counts


_FEED_KEY_SPECS = (
    ("score", True, parse_cursor_int),
    ("startup__published_at", True, parse_cursor_datetime),
    ("startup_id", True, parse_cursor_uuid),
)
_ENGAGEMENT_FILTER_MAX_LOOPS = 10


def _founder_summary(startup: Startup) -> dict[str, Any]:
    owner = startup.owner
    parts = (owner.full_name or "").split()
    display_name = "Founder" if not parts else parts[0] if len(parts) == 1 else f"{parts[0]} {parts[-1][0].upper()}."
    try:
        fp = owner.founderprofile
    except Exception:
        fp = None
    return {
        "id": str(startup.owner_id),
        "display_name": display_name,
        "headline": fp.headline if fp else "",
        "links": dict(fp.links) if fp and fp.links else {},
    }


def card_from_match_score(row: MatchScore) -> dict[str, Any]:
    """Serialize one MatchScore + prefetched Startup into a discovery card dict."""
    s = row.startup
    return {
        "startup_id": str(row.startup_id),
        "name": s.name,
        "tagline": s.tagline,
        "industry": s.industry,
        "stage": s.stage,
        "funding_ask_minor": s.funding_ask_minor,
        "currency": s.currency,
        "equity_offered_pct": f"{s.equity_offered_pct:.2f}" if s.equity_offered_pct is not None else None,
        "score": row.score,
        "match_pct": row.score,
        "has_live_poc": bool(s.live_demo_url),
        "published_at": s.published_at.isoformat() if s.published_at else None,
        "founder": _founder_summary(s),
    }


def meta_for_investor(investor: User, *, refreshing: bool) -> dict[str, Any]:
    """Build the standard LI-11/LI-3 meta block for feed and search responses."""
    pct, _ = profiles.completeness_of(investor)
    return {
        "disclaimer": MATCH_DISCLAIMER,
        "advisory_scope": "information_only",
        "ai_generated": False,
        "profile_completeness_pct": pct,
        "profile_complete": pct == 100,
        "scores_refreshing": refreshing,
        "accreditation_status": accreditation_service.status_of(investor),
    }


def score_missing_for_investor(investor: User, candidate_qs: QuerySet[Startup]) -> None:
    """Score any visible startups that do not yet have a MatchScore row for this investor."""
    missing = list(candidate_qs.exclude(match_scores__investor=investor))
    if missing:
        prefs = InvestorPrefs.from_preferences(profiles.get_investor_preferences(investor))
        upsert_scores((investor, prefs, s) for s in missing)


def collect_paginated_cards(
    base_qs: QuerySet[MatchScore],
    *,
    investor: User,
    limit: int,
    cursor: str | None,
    exclude_engaged: bool,
    key_specs: tuple[tuple[str, bool, Any], ...],
    cursor_values_fn: Any,
) -> tuple[list[dict[str, Any]], str | None]:
    """Keyset-paginate MatchScore rows, optionally filtering out engaged startups in an over-fetch loop."""
    collected: list[MatchScore] = []
    scan_cursor = cursor
    has_more_in_db = False
    fetch_size = limit * 2 if exclude_engaged else limit

    loops = _ENGAGEMENT_FILTER_MAX_LOOPS if exclude_engaged else 1
    for _ in range(loops):
        page_qs = KeysetCursor.apply(base_qs, scan_cursor, key_specs)
        batch = list(page_qs[: fetch_size + 1])
        batch_has_more = len(batch) > fetch_size
        page_rows = batch[:fetch_size]
        if not page_rows:
            has_more_in_db = False
            break

        if exclude_engaged:
            states = engagement_state(investor, [r.startup_id for r in page_rows])
            filtered = [r for r in page_rows if states.get(r.startup_id) not in ("contracted", "abandoned")]
        else:
            filtered = page_rows

        needed = limit - len(collected)
        if len(filtered) >= needed:
            collected.extend(filtered[:needed])
            # More exist if there were extra filtered items in this batch or more rows in DB.
            has_more_in_db = len(filtered) > needed or batch_has_more
            break

        collected.extend(filtered)
        if not batch_has_more:
            has_more_in_db = False
            break
        scan_cursor = KeysetCursor.encode(cursor_values_fn(page_rows[-1]))
        has_more_in_db = True

    next_cursor = KeysetCursor.encode(cursor_values_fn(collected[-1])) if (collected and has_more_in_db) else None
    return [card_from_match_score(r) for r in collected], next_cursor


def feed(
    investor: User,
    *,
    limit: int = 20,
    cursor: str | None = None,
    exclude_engaged: bool = True,
) -> dict[str, Any]:
    """Return the ranked discovery feed for `investor`."""
    refreshing = not ensure_fresh_for_investor(investor)
    visible_scorable = scorable_startups().filter(pk__in=startups_services.visible_to(investor).values("pk"))
    if refreshing:
        score_missing_for_investor(investor, visible_scorable)

    base_qs = (
        MatchScore.objects.select_related("startup", "startup__owner", "startup__owner__founderprofile")
        .filter(
            investor=investor,
            startup__status=StartupStatus.PUBLISHED,
            startup__moderation_state=ModerationState.VISIBLE,
        )
        .order_by("-score", "-startup__published_at", "-startup_id")
    )

    results, next_cursor = collect_paginated_cards(
        base_qs,
        investor=investor,
        limit=limit,
        cursor=cursor,
        exclude_engaged=exclude_engaged,
        key_specs=_FEED_KEY_SPECS,
        cursor_values_fn=lambda r: (r.score, r.startup.published_at, r.startup_id),
    )

    logger.info("matching.feed_served", user_id=str(investor.pk), returned=len(results), refreshing=refreshing)
    return {
        "results": results,
        "next_cursor": next_cursor,
        "meta": meta_for_investor(investor, refreshing=refreshing),
    }


def score_detail(investor: User, startup_id: UUID) -> dict[str, Any]:
    """Return the score, breakdown, weights, and factual reasons for one published visible startup."""
    from crowdraise.platform.errors import DomainError

    startup = (
        startups_services.visible_to(investor)
        .filter(
            pk=startup_id,
            status=StartupStatus.PUBLISHED,
            moderation_state=ModerationState.VISIBLE,
        )
        .first()
    )
    if startup is None:
        raise DomainError("not_found", "Not found.", 404)

    ensure_fresh_for_investor(investor, [startup.pk])
    prefs = InvestorPrefs.from_preferences(profiles.get_investor_preferences(investor))
    facts = StartupFacts.from_startup(startup)
    res = score(prefs, facts)
    reasons = reasons_for(res, prefs, facts)

    row = MatchScore.objects.filter(investor=investor, startup=startup).first()
    if row is None or row.score != res.score:
        upsert_scores([(investor, prefs, startup)])

    pct, _ = profiles.completeness_of(investor)
    return {
        "startup_id": str(startup.pk),
        "score": res.score,
        "breakdown": {k: float(v) for k, v in res.breakdown.items()},
        "weights": dict(MATCH_WEIGHTS),
        "weights_version": res.weights_version,
        "neutral_factors": list(res.neutral_factors),
        "reasons": reasons,
        "profile_completeness_pct": pct,
        "profile_complete": pct == 100,
        "disclaimer": MATCH_DISCLAIMER,
        "advisory_scope": "information_only",
        "ai_generated": False,
    }
