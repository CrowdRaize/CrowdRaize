"""The privacy boundary of the deal agent (NEGO-F08): the one place that builds what the AI service may see.

RULE (SEC-3): a party's payload contains shared data (messages, terms, startup) and that party's OWN positions and
outputs only. Nothing here reads the other party's positions or agent outputs. `assert_party_scoped` fails the run
loudly if a row that belongs to the other party ever reaches the payload.
"""

from typing import Any

from crowdraise.deals import benchmarks, checks, positions
from crowdraise.deals.models import AgentOutput, Deal, DealMessage, Term
from crowdraise.deals.terms import TERM_KEYS

MAX_MESSAGES = 50
MAX_BODY = 1000
MAX_EXCERPT = 6000
ALLOWED_KEYS = frozenset(
    {
        "startup", "context_excerpt", "messages", "terms", "own_positions", "previous_outputs",
        "deterministic_flags", "benchmarks", "focus",
    }
)  # fmt: skip


def _excerpt(deal: Deal) -> str:
    from crowdraise.startups import services as startups

    context = startups.get_context(deal.startup_id)
    return context.markdown[:MAX_EXCERPT] if context is not None else ""


def assert_party_scoped(payload: dict[str, Any], party: str, rows: list[Any]) -> None:
    """Raise if the payload has unknown keys or any private row used for it belongs to the other party."""
    unknown = set(payload) - ALLOWED_KEYS
    if unknown:
        raise AssertionError(f"deal agent payload has unexpected keys: {sorted(unknown)}")
    stray = [row for row in rows if row.party != party]
    if stray:
        raise AssertionError("deal agent payload used another party's private rows")


def build(deal: Deal, party: str, focus: str | None = None) -> dict[str, Any]:
    startup = deal.startup
    messages = list(DealMessage.objects.filter(deal=deal).order_by("-seq")[:MAX_MESSAGES])[::-1]
    term_rows = {t.key: t for t in Term.objects.filter(deal=deal)}
    own = positions.for_party(deal, party)
    suggestions = list(
        AgentOutput.objects.filter(deal=deal, party=party, kind=AgentOutput.Kind.SUGGESTION).order_by("-created_at")[:3]
    )
    present = [key for key in TERM_KEYS if key in term_rows]
    payload: dict[str, Any] = {
        "startup": {
            "name": startup.name,
            "industry": startup.industry,
            "stage": startup.stage,
            "tagline": startup.tagline,
            "funding_ask_minor": startup.funding_ask_minor,
            "currency": startup.currency,
        },
        "context_excerpt": _excerpt(deal),
        "messages": [
            {
                "seq": m.seq,
                "sender_kind": m.sender_kind,
                "body": "[removed]" if m.hidden else m.body[:MAX_BODY],
            }
            for m in messages
        ],
        "terms": [
            {
                "key": key,
                "value": term_rows[key].value,
                "state": term_rows[key].state,
                "version": term_rows[key].version,
                "founder_agreed": term_rows[key].founder_agreed_version == term_rows[key].version,
                "investor_agreed": term_rows[key].investor_agreed_version == term_rows[key].version,
            }
            for key in present
        ],
        "own_positions": [
            {"term_key": p.term_key, "limit_value": positions.shape(p)["limit_value"], "direction": p.direction}
            for p in own
        ],
        "previous_outputs": [{"text": o.content.get("text", ""), "status": o.status} for o in suggestions],
        "deterministic_flags": checks.run_checks(deal, party),
        "benchmarks": benchmarks.lookup(
            startup.stage, startup.industry, [k for k in present if k in benchmarks.BENCHMARK_TERMS]
        ),
        "focus": focus,
    }
    assert_party_scoped(payload, party, [*own, *suggestions])
    return payload
