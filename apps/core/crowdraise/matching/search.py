"""MATCH-F05 search, filtering, and sorting over StartupSearchDoc + MatchScore."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import structlog
from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db.models import F, Q, QuerySet
from django.http import QueryDict

from crowdraise.accounts.models import User
from crowdraise.onboarding.constants import INDUSTRIES, STAGES
from crowdraise.platform.errors import DomainError
from crowdraise.startups import services as startups_services
from crowdraise.startups.models import ModerationState, StartupStatus

from .engagement import engagement_state
from .models import MatchScore
from .pagination import KeysetCursor, parse_cursor_datetime, parse_cursor_int, parse_cursor_uuid
from .services import (
    card_from_match_score,
    ensure_fresh_for_investor,
    meta_for_investor,
    scorable_startups,
    score_missing_for_investor,
)

logger = structlog.get_logger(__name__)

_INDUSTRY_SET = frozenset(INDUSTRIES)
_STAGE_SET = frozenset(STAGES)
_SORTS = ("match", "newest", "ask")
_TOTAL_CAP = 1000
_ENGAGEMENT_MAX_LOOPS = 10


@dataclass(frozen=True)
class SearchParams:
    q: str = ""
    industries: tuple[str, ...] = ()
    stages: tuple[str, ...] = ()
    ask_min: int | None = None
    ask_max: int | None = None
    equity_min: Decimal | None = None
    equity_max: Decimal | None = None
    min_match: int = 0
    has_poc: bool | None = None
    sort: Literal["match", "newest", "ask"] = "match"
    exclude_engaged: bool = True
    limit: int = 20
    cursor: str | None = None

    def filter_hash(self) -> str:
        payload = {
            "q": self.q,
            "industries": sorted(self.industries),
            "stages": sorted(self.stages),
            "ask_min": self.ask_min,
            "ask_max": self.ask_max,
            "equity_min": str(self.equity_min) if self.equity_min is not None else None,
            "equity_max": str(self.equity_max) if self.equity_max is not None else None,
            "min_match": self.min_match,
            "has_poc": self.has_poc,
            "sort": self.sort,
            "exclude_engaged": self.exclude_engaged,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _split_multi(query_params: QueryDict, name: str) -> list[str]:
    values: list[str] = []
    for raw in query_params.getlist(name):
        for part in raw.split(","):
            stripped = part.strip()
            if stripped:
                values.append(stripped)
    return values


def _parse_int(raw: str | None, name: str, *, min_val: int, max_val: int | None = None) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        val = int(raw)
    except ValueError:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {name: ["Must be an integer."]}}
        ) from None
    if val < min_val or (max_val is not None and val > max_val):
        msg = f"Must be between {min_val} and {max_val}." if max_val is not None else f"Must be at least {min_val}."
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {name: [msg]}})
    return val


def _parse_decimal(raw: str | None, name: str) -> Decimal | None:
    if raw is None or raw == "":
        return None
    try:
        val = Decimal(raw)
    except InvalidOperation:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {name: ["Must be a decimal number."]}}
        ) from None
    if not val.is_finite() or val < Decimal("0") or val > Decimal("100"):
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {name: ["Must be between 0 and 100."]}})
    return val


def _parse_bool(raw: str | None, name: str) -> bool | None:
    if raw is None or raw == "":
        return None
    lowered = raw.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    raise DomainError("validation_error", "Invalid input.", 400, {"fields": {name: ["Must be 'true' or 'false'."]}})


def parse_search_params(query_params: QueryDict) -> SearchParams:
    q = (query_params.get("q") or "").strip()
    if len(q) > 100:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"q": ["Must be 100 characters or fewer."]}}
        )

    industries = _split_multi(query_params, "industry")
    if len(industries) > len(_INDUSTRY_SET):
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"industry": ["Too many industries."]}})
    for ind in industries:
        if ind not in _INDUSTRY_SET:
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {"industry": [f"Unknown industry: {ind}."]}}
            )

    stages = _split_multi(query_params, "stage")
    for stg in stages:
        if stg not in _STAGE_SET:
            raise DomainError(
                "validation_error", "Invalid input.", 400, {"fields": {"stage": [f"Unknown stage: {stg}."]}}
            )

    ask_min = _parse_int(query_params.get("ask_min"), "ask_min", min_val=0)
    ask_max = _parse_int(query_params.get("ask_max"), "ask_max", min_val=0)
    if ask_min is not None and ask_max is not None and ask_min > ask_max:
        msg = "Minimum must be less than or equal to the maximum."
        raise DomainError("validation_error", "Invalid input.", 400, {"fields": {"ask_min": [msg], "ask_max": [msg]}})

    equity_min = _parse_decimal(query_params.get("equity_min"), "equity_min")
    equity_max = _parse_decimal(query_params.get("equity_max"), "equity_max")
    if equity_min is not None and equity_max is not None and equity_min > equity_max:
        msg = "Minimum must be less than or equal to the maximum."
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"equity_min": [msg], "equity_max": [msg]}}
        )

    min_match = _parse_int(query_params.get("min_match"), "min_match", min_val=0, max_val=100)
    has_poc = _parse_bool(query_params.get("has_poc"), "has_poc")

    raw_sort = (query_params.get("sort") or "match").strip()
    if raw_sort not in _SORTS:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"sort": ["Must be 'match', 'newest', or 'ask'."]}}
        )
    sort_val: Literal["match", "newest", "ask"] = raw_sort  # type: ignore[assignment]

    exclude_engaged = _parse_bool(query_params.get("exclude_engaged"), "exclude_engaged")
    limit = _parse_int(query_params.get("limit"), "limit", min_val=1, max_val=100)
    cursor = query_params.get("cursor") or None

    return SearchParams(
        q=q,
        industries=tuple(dict.fromkeys(industries)),
        stages=tuple(dict.fromkeys(stages)),
        ask_min=ask_min,
        ask_max=ask_max,
        equity_min=equity_min,
        equity_max=equity_max,
        min_match=0 if min_match is None else min_match,
        has_poc=has_poc,
        sort=sort_val,
        exclude_engaged=True if exclude_engaged is None else exclude_engaged,
        limit=20 if limit is None else limit,
        cursor=cursor,
    )


def _parse_float(raw: Any) -> float:
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        raise ValueError("Expected float")
    return float(raw)


def _parse_optional_int(raw: Any) -> int | None:
    if raw is None:
        return None
    return parse_cursor_int(raw)


def _apply_search_cursor(
    qs: QuerySet[MatchScore],
    cursor: str | None,
    *,
    params: SearchParams,
    f_hash: str,
) -> QuerySet[MatchScore]:
    if not cursor:
        return qs

    has_q = bool(params.q)
    fields: tuple[tuple[str, bool], ...]
    if params.sort == "newest":
        expected = 3
        parsers: tuple[Callable[[Any], Any], ...] = (parse_cursor_datetime, parse_cursor_uuid)
        fields = (("startup__published_at", True), ("startup_id", True))
    elif params.sort == "ask":
        expected = 4
        parsers = (_parse_optional_int, parse_cursor_int, parse_cursor_uuid)
        fields = (("startup__funding_ask_minor", False), ("score", True), ("startup_id", True))
    elif has_q:
        expected = 5
        parsers = (parse_cursor_int, _parse_float, parse_cursor_datetime, parse_cursor_uuid)
        fields = (("score", True), ("text_rank", True), ("startup__published_at", True), ("startup_id", True))
    else:
        expected = 4
        parsers = (parse_cursor_int, parse_cursor_datetime, parse_cursor_uuid)
        fields = (("score", True), ("startup__published_at", True), ("startup_id", True))

    raw_vals = KeysetCursor.decode(cursor, expected_len=expected)
    if raw_vals[0] != f_hash:
        raise DomainError("invalid_cursor", "Invalid cursor.", 400)

    try:
        parsed = [p(v) for p, v in zip(parsers, raw_vals[1:], strict=True)]
    except (ValueError, TypeError):
        raise DomainError("invalid_cursor", "Invalid cursor.", 400) from None

    if params.sort == "ask":
        ask_val, score_val, sid_val = parsed
        if ask_val is None:
            return qs.filter(
                Q(startup__funding_ask_minor__isnull=True, score__lt=score_val)
                | Q(startup__funding_ask_minor__isnull=True, score=score_val, startup_id__lt=sid_val)
            )
        return qs.filter(
            Q(startup__funding_ask_minor__gt=ask_val)
            | Q(startup__funding_ask_minor__isnull=True)
            | Q(startup__funding_ask_minor=ask_val, score__lt=score_val)
            | Q(startup__funding_ask_minor=ask_val, score=score_val, startup_id__lt=sid_val)
        )

    combined = Q()
    for i, (field, desc) in enumerate(fields):
        eq_kwargs = {fields[j][0]: parsed[j] for j in range(i)}
        op = "lt" if desc else "gt"
        combined |= Q(**eq_kwargs, **{f"{field}__{op}": parsed[i]})
    return qs.filter(combined)


def _encode_search_cursor(row: MatchScore, *, params: SearchParams, f_hash: str) -> str:
    if params.sort == "newest":
        return KeysetCursor.encode((f_hash, row.startup.published_at, row.startup_id))
    if params.sort == "ask":
        return KeysetCursor.encode((f_hash, row.startup.funding_ask_minor, row.score, row.startup_id))
    if params.q:
        text_rank = float(getattr(row, "text_rank", 0.0) or 0.0)
        return KeysetCursor.encode((f_hash, row.score, text_rank, row.startup.published_at, row.startup_id))
    return KeysetCursor.encode((f_hash, row.score, row.startup.published_at, row.startup_id))


def search(investor: User, params: SearchParams) -> dict[str, Any]:
    """Run full-text search, filters, and sort over published visible startups for `investor`."""
    refreshing = not ensure_fresh_for_investor(investor)
    visible_scorable = scorable_startups().filter(pk__in=startups_services.visible_to(investor).values("pk"))
    if refreshing:
        score_missing_for_investor(investor, visible_scorable)

    qs = MatchScore.objects.select_related(
        "startup", "startup__owner", "startup__owner__founderprofile"
    ).filter(
        investor=investor,
        startup__status=StartupStatus.PUBLISHED,
        startup__moderation_state=ModerationState.VISIBLE,
    )

    if params.q:
        from crowdraise.matching import search_docs

        search_docs.sync_missing()
        query = SearchQuery(params.q, config="english", search_type="websearch")
        qs = qs.filter(startup__search_doc__search_vector=query).annotate(
            text_rank=SearchRank(F("startup__search_doc__search_vector"), query)
        )
    if params.industries:
        qs = qs.filter(startup__industry__in=params.industries)
    if params.stages:
        qs = qs.filter(startup__stage__in=params.stages)
    if params.ask_min is not None:
        qs = qs.filter(startup__funding_ask_minor__gte=params.ask_min)
    if params.ask_max is not None:
        qs = qs.filter(startup__funding_ask_minor__lte=params.ask_max)
    if params.equity_min is not None:
        qs = qs.filter(startup__equity_offered_pct__gte=params.equity_min)
    if params.equity_max is not None:
        qs = qs.filter(startup__equity_offered_pct__lte=params.equity_max)
    if params.min_match > 0:
        qs = qs.filter(score__gte=params.min_match)
    if params.has_poc is True:
        qs = qs.filter(startup__live_demo_url__isnull=False).exclude(startup__live_demo_url="")
    elif params.has_poc is False:
        qs = qs.filter(Q(startup__live_demo_url__isnull=True) | Q(startup__live_demo_url=""))

    if params.sort == "newest":
        qs = qs.order_by("-startup__published_at", "-startup_id")
    elif params.sort == "ask":
        qs = qs.order_by(F("startup__funding_ask_minor").asc(nulls_last=True), "-score", "-startup_id")
    elif params.q:
        qs = qs.order_by("-score", F("text_rank").desc(), "-startup__published_at", "-startup_id")
    else:
        qs = qs.order_by("-score", "-startup__published_at", "-startup_id")

    capped_count = len(list(qs.values_list("pk", flat=True)[: _TOTAL_CAP + 1]))
    total_is_capped = capped_count > _TOTAL_CAP
    total_estimate = _TOTAL_CAP if total_is_capped else capped_count

    f_hash = params.filter_hash()
    collected: list[MatchScore] = []
    scan_cursor = params.cursor
    has_more_in_db = False
    fetch_size = params.limit * 2 if params.exclude_engaged else params.limit
    loops = _ENGAGEMENT_MAX_LOOPS if params.exclude_engaged else 1

    for _ in range(loops):
        page_qs = _apply_search_cursor(qs, scan_cursor, params=params, f_hash=f_hash)
        batch = list(page_qs[: fetch_size + 1])
        batch_has_more = len(batch) > fetch_size
        page_rows = batch[:fetch_size]
        if not page_rows:
            has_more_in_db = False
            break

        if params.exclude_engaged:
            states = engagement_state(investor, [r.startup_id for r in page_rows])
            filtered = [r for r in page_rows if states.get(r.startup_id) not in ("contracted", "abandoned")]
        else:
            filtered = page_rows

        needed = params.limit - len(collected)
        if len(filtered) >= needed:
            collected.extend(filtered[:needed])
            has_more_in_db = len(filtered) > needed or batch_has_more
            break

        collected.extend(filtered)
        if not batch_has_more:
            has_more_in_db = False
            break
        scan_cursor = _encode_search_cursor(page_rows[-1], params=params, f_hash=f_hash)
        has_more_in_db = True

    next_cursor = (
        _encode_search_cursor(collected[-1], params=params, f_hash=f_hash) if (collected and has_more_in_db) else None
    )
    meta = meta_for_investor(investor, refreshing=refreshing)
    meta["total_is_capped"] = total_is_capped

    q_hash = hashlib.sha256(params.q.encode("utf-8")).hexdigest()[:8] if params.q else ""
    logger.info(
        "matching.search_served",
        user_id=str(investor.pk),
        q_len=len(params.q),
        q_hash=q_hash,
        sort=params.sort,
        returned=len(collected),
        refreshing=refreshing,
    )
    return {
        "results": [card_from_match_score(r) for r in collected],
        "next_cursor": next_cursor,
        "total_estimate": total_estimate,
        "meta": meta,
    }
