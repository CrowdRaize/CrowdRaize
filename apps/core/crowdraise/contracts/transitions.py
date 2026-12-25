"""The contract state machine as data (spec §9, CNTR-F02): events, the 26-pair table, payload schemas, labels and the
guard and hook registries. No payment, e-sign or ledger code is imported here (A-02)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from crowdraise.contracts import constants as c

if TYPE_CHECKING:
    from crowdraise.accounts.models import User
    from crowdraise.contracts.models import Contract


@dataclass(frozen=True)
class Actor:
    kind: str
    user_id: UUID | None = None
    label: str = ""

    @classmethod
    def user(cls, user: "User") -> "Actor":
        return cls("user", user.pk)

    @classmethod
    def admin(cls, user: "User") -> "Actor":
        return cls("admin", user.pk)

    @classmethod
    def system(cls, label: str = "") -> "Actor":
        return cls("system", None, label)

    @classmethod
    def webhook(cls, source: str) -> "Actor":
        return cls("webhook", None, source)


EVENT_LABELS: dict[str, str] = {
    "send_for_signature": "Sent for signature",
    "cancel": "Cancelled",
    "envelope_completed": "Signed by both parties",
    "envelope_failed": "Signing failed",
    "lump_sum_paid": "Investment paid",
    "phase_paid": "Phase paid",
    "final_phase_paid": "Final phase paid",
    "funding_defaulted": "Payment deadline missed",
    "cooling_off_elapsed": "Cooling-off ended",
    "dispute_raised": "Dispute raised",
    "milestone_approved": "Milestone approved",
    "distribution_completed": "Distribution completed",
    "completed": "Contract completed",
    "terminated_mutual": "Terminated by agreement",
    "terminated_admin": "Terminated by CrowdRaise",
    "dispute_resolved_continue": "Dispute resolved, contract continues",
    "dispute_resolved_terminate": "Dispute resolved, contract terminated",
}
EVENTS = tuple(EVENT_LABELS)


@dataclass(frozen=True)
class GuardContext:
    contract: "Contract"
    event: str
    actor: Actor
    payload: dict[str, Any]
    now: datetime
    from_status: str = ""


Target = str | Callable[[GuardContext], str]


@dataclass(frozen=True)
class Rule:
    to: Target


def _rules() -> dict[tuple[str, str], Rule]:
    t: dict[tuple[str, str], Rule] = {}

    def add(froms: str | tuple[str, ...], event: str, to: Target) -> None:
        for source in (froms,) if isinstance(froms, str) else froms:
            t[(source, event)] = Rule(to)

    add(c.DRAFT, "send_for_signature", c.PENDING_SIGNATURES)
    add(c.DRAFT, "cancel", c.TERMINATED)
    add(
        (c.DRAFT, c.PENDING_SIGNATURES, c.AWAITING_FUNDING, c.PARTIALLY_FUNDED, c.COOLING_OFF, c.DISPUTED, c.ACTIVE),
        "terminated_admin",
        c.TERMINATED,
    )
    add(c.PENDING_SIGNATURES, "envelope_completed", c.AWAITING_FUNDING)
    add(c.PENDING_SIGNATURES, "envelope_failed", c.TERMINATED)
    add(c.AWAITING_FUNDING, "lump_sum_paid", c.COOLING_OFF)
    add(c.AWAITING_FUNDING, "phase_paid", c.PARTIALLY_FUNDED)
    add((c.AWAITING_FUNDING, c.PARTIALLY_FUNDED), "funding_defaulted", c.TERMINATED)
    add(c.PARTIALLY_FUNDED, "phase_paid", c.PARTIALLY_FUNDED)
    add(c.PARTIALLY_FUNDED, "final_phase_paid", c.COOLING_OFF)
    add(c.COOLING_OFF, "cooling_off_elapsed", c.ACTIVE)
    add((c.COOLING_OFF, c.ACTIVE), "dispute_raised", c.DISPUTED)
    add(c.ACTIVE, "milestone_approved", c.ACTIVE)
    add(c.ACTIVE, "distribution_completed", c.ACTIVE)
    add(c.ACTIVE, "completed", c.COMPLETED)
    add(c.ACTIVE, "terminated_mutual", c.TERMINATED)
    add(c.DISPUTED, "dispute_resolved_continue", _continue_target)
    add(c.DISPUTED, "dispute_resolved_terminate", c.TERMINATED)
    return t


def _continue_target(ctx: GuardContext) -> str:
    """CNTR-A8: back to cooling-off only when the dispute began there and the period has not run out."""
    ends = ctx.contract.cooling_off_ends_at
    if ctx.payload.get("raised_from_status") == c.COOLING_OFF and ends is not None and ctx.now < ends:
        return c.COOLING_OFF
    return c.ACTIVE


class ReadOnlyTable(dict[tuple[str, str], Rule]):
    def __setitem__(self, key: tuple[str, str], value: Rule) -> None:
        raise TypeError("TABLE is read-only")


TABLE = ReadOnlyTable(_rules())


def allowed_events(status: str) -> list[str]:
    return [event for (source, event) in TABLE if source == status]


def static_targets(event: str) -> set[str]:
    out: set[str] = set()
    for (_source, name), rule in TABLE.items():
        if name == event:
            out.update((rule.to,) if isinstance(rule.to, str) else (c.ACTIVE, c.COOLING_OFF))
    return out


def assert_table_complete() -> None:
    """Every non-terminal state can be terminated by an admin and every target is a known state."""
    for state in c.STATES:
        if state not in c.TERMINAL and (state, "terminated_admin") not in TABLE:
            raise AssertionError(f"{state} has no terminated_admin transition")
    for (source, event), rule in TABLE.items():
        if source in c.TERMINAL or source not in c.STATES or event not in EVENTS:
            raise AssertionError(f"bad table row {(source, event)}")
        targets = {rule.to} if isinstance(rule.to, str) else {c.ACTIVE, c.COOLING_OFF}
        if not targets <= set(c.STATES):
            raise AssertionError(f"unknown target for {(source, event)}")


# ---- payload schemas -------------------------------------------------------------------------------------------


def _int_ge1(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _text(low: int, high: int) -> Callable[[Any], bool]:
    return lambda v: isinstance(v, str) and low <= len(v.strip()) and len(v) <= high


def _one_of(*options: str) -> Callable[[Any], bool]:
    return lambda v: v in options


def _truthy(value: Any) -> bool:
    return value is True


def _present(value: Any) -> bool:
    return value not in (None, "")


def _eq(expected: str) -> Callable[[Any], bool]:
    return lambda v: v == expected


PAYLOAD_SCHEMAS: dict[str, dict[str, Callable[[Any], bool]]] = {
    "send_for_signature": {"both_approved": _truthy, "numeric_verification_passed": _truthy},
    "cancel": {"reason": _text(1, 2000)},
    "envelope_completed": {"envelope_id": _present},
    "envelope_failed": {"envelope_id": _present, "outcome": _one_of("declined", "voided", "expired")},
    "lump_sum_paid": {"phase_seq": _int_ge1},
    "phase_paid": {"phase_seq": _int_ge1},
    "final_phase_paid": {"phase_seq": _int_ge1},
    "funding_defaulted": {"phase_seq": _int_ge1, "refund": _eq("remaining")},
    "cooling_off_elapsed": {},
    "dispute_raised": {"dispute_id": _present, "kind": _present},
    "milestone_approved": {"milestone_id": _present},
    "distribution_completed": {"distribution_id": _present},
    "completed": {"all_milestones_released": _truthy},
    "terminated_mutual": {"termination_request_id": _present, "refund": _eq("remaining")},
    "terminated_admin": {"reason": _text(10, 2000), "refund": _one_of("none", "remaining")},
    "dispute_resolved_continue": {"dispute_id": _present, "raised_from_status": _one_of(c.COOLING_OFF, c.ACTIVE)},
    "dispute_resolved_terminate": {"dispute_id": _present, "refund": _one_of("full", "remaining")},
}


def invalid_payload_keys(event: str, payload: dict[str, Any]) -> list[str]:
    return [key for key, ok in PAYLOAD_SCHEMAS[event].items() if key not in payload or not ok(payload[key])]


# ---- registries ------------------------------------------------------------------------------------------------


@dataclass
class Registry:
    guards: dict[str, list[Callable[[GuardContext], None]]] = field(default_factory=dict)
    enter_hooks: dict[str, list[Callable[[GuardContext], None]]] = field(default_factory=dict)
    open_dispute_checks: list[Callable[["Contract"], bool]] = field(default_factory=list)


REGISTRY = Registry()


def register_guard(event: str, fn: Callable[[GuardContext], None]) -> None:
    if event not in EVENTS:
        raise ValueError(f"unknown contract event {event!r}")
    REGISTRY.guards.setdefault(event, []).append(fn)


def register_enter_hook(status: str, fn: Callable[[GuardContext], None]) -> None:
    if status not in c.STATES:
        raise ValueError(f"unknown contract status {status!r}")
    REGISTRY.enter_hooks.setdefault(status, []).append(fn)


def register_open_dispute_check(fn: Callable[["Contract"], bool]) -> None:
    """CNTR-F05 registers `fn(contract) -> bool`; the `cooling_off_elapsed` guard refuses while it returns True."""
    REGISTRY.open_dispute_checks.append(fn)


def _check_table() -> None:
    if len(TABLE) != 26:
        raise AssertionError(f"the contract table must have 26 pairs, found {len(TABLE)}")
    assert_table_complete()


_check_table()
