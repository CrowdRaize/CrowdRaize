# mypy: ignore-errors
"""Shared setup for the MILE module tests (docs/13-mile/tests/README.md §1).

Builds on FUND's `funding/tests/support.py`: contracts come from real deals, money moves through the fake processor
and every outbox event and Celery task (eager) runs inside the test via `drain(dcc)`. The `fund_env` fixture checks
after every test that the ledger balances and no response, log or notification says "escrow" or "custody".
"""

import uuid
from datetime import timedelta
from typing import Any

from django.utils import timezone

from crowdraise import contracts, disputes
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory
from crowdraise.contracts.models import Contract
from crowdraise.contracts.transitions import Actor
from crowdraise.disputes.models import Dispute
from crowdraise.files.models import Document
from crowdraise.funding.tests.support import (  # noqa: F401 - re-exported for the MILE tests
    LUMP,
    api,
    assert_balanced,
    assert_no_forbidden_words,
    drain,
    make_contract,
    make_founder,
    make_investor,
    notifications_for,
    pay,
    phase,
)
from crowdraise.milestones import completion, payouts, releases, reminders, services
from crowdraise.milestones.models import Milestone, PayoutAccount
from crowdraise.notifications.models import Notification

API = "/api/v1"
TEXT = "The product is live and the first customers signed up this week."  # 64 characters
REASON = "The evidence does not show the agreed launch."


def terms(amounts: tuple[int, ...] = (5_000_000, 5_000_000), *, term_days: int | None = 365, **extra: Any) -> dict:
    """Lump-sum terms with one milestone per amount, due 30 days apart from 60 days out."""
    today = timezone.now().date()
    body = {
        **LUMP,
        "investment_amount": sum(amounts),
        "milestones": [
            {
                "seq": i,
                "title": f"Milestone {i}",
                "release_amount": amount,
                "due_date": (today + timedelta(days=30 + 30 * i)).isoformat(),
            }
            for i, amount in enumerate(amounts, start=1)
        ],
        **extra,
    }
    if term_days is not None:
        body["term_end_date"] = (today + timedelta(days=term_days)).isoformat()
    return body


def to_active(dcc: Any, contract: Contract) -> Contract:
    """Cooling-off elapsed → ACTIVE through the real CNTR transition."""
    Contract.objects.filter(pk=contract.pk).update(cooling_off_ends_at=timezone.now() - timedelta(minutes=1))
    with dcc(execute=True):
        contracts.transition(contract.pk, "cooling_off_elapsed", actor=Actor.system("test"))
    drain(dcc)
    return Contract.objects.get(pk=contract.pk)


def active_contract(
    dcc: Any,
    milestones: tuple[int, ...] = (5_000_000, 5_000_000),
    *,
    term_days: int | None = 365,
    onboard: bool = True,
    fee_rates: dict[str, str] | None = None,
    **kw: Any,
) -> Contract:
    """Funded through FUND (lump sum paid, treasury move done), cooling-off elapsed → ACTIVE; F01 milestones exist."""
    extra = {"fee_rates": fee_rates} if fee_rates is not None else {}
    contract = make_contract(dcc, terms(tuple(milestones), term_days=term_days), **extra, **kw)
    pay(dcc, contract)
    contract = to_active(dcc, contract)
    assert contract.status == "ACTIVE"
    assert Milestone.objects.filter(contract=contract).count() == len(milestones)
    if onboard:
        onboarded(dcc, contract.founder)
    return contract


def onboarded(dcc: Any, founder: Any) -> PayoutAccount:
    """The founder's payout account, `active` at the fake (F04)."""
    with dcc(execute=True):
        payouts.start_onboarding(founder)
    drain(dcc)
    account = PayoutAccount.objects.get(user=founder)
    assert account.status == "active"
    return account


def milestone(contract: Contract, seq: int = 1) -> Milestone:
    return Milestone.objects.get(contract=contract, seq=seq)


def evidence_doc(owner: Any, *, scan: str = "clean", kind: str = "milestone_evidence") -> Document:
    return Document.objects.create(
        owner=owner,
        kind=kind,
        filename="launch-report.pdf",
        s3_key=f"test/{uuid.uuid4()}",
        declared_mime="application/pdf",
        mime="application/pdf",
        size=1024,
        upload_status="uploaded",
        scan_status=scan,
    )


def post(dcc: Any, user: Any, path: str, body: dict | None = None, *, key: str | None = "new", admin: bool = False):
    """POST with a fresh `Idempotency-Key` (or `key`; None sends none), then drain."""
    headers = {} if key is None else {"HTTP_IDEMPOTENCY_KEY": str(uuid.uuid4()) if key == "new" else key}
    with dcc(execute=True):
        response = api(user, admin=admin).post(f"{API}{path}", body or {}, format="json", **headers)
    drain(dcc)
    return response


def submit(dcc: Any, m: Milestone, *, text: str = TEXT, docs: list | None = None, user: Any = None, **kw: Any):
    contract = Contract.objects.get(pk=m.contract_id)
    body = {"text": text, "document_ids": [str(d) for d in (docs or [])]}
    return post(dcc, user or contract.founder, f"/milestones/{m.pk}/submit", body, **kw)


def approve(dcc: Any, m: Milestone, *, user: Any = None, **kw: Any):
    contract = Contract.objects.get(pk=m.contract_id)
    return post(dcc, user or contract.investor, f"/milestones/{m.pk}/approve", {}, **kw)


def reject(dcc: Any, m: Milestone, reason: str | None = REASON, *, user: Any = None, **kw: Any):
    contract = Contract.objects.get(pk=m.contract_id)
    body = {} if reason is None else {"reason": reason}
    return post(dcc, user or contract.investor, f"/milestones/{m.pk}/reject", body, **kw)


def submitted(dcc: Any, contract: Contract, seq: int = 1) -> Milestone:
    m = milestone(contract, seq)
    response = submit(dcc, m)
    assert response.status_code == 200, response.content
    return milestone(contract, seq)


def released(dcc: Any, contract: Contract, seq: int = 1) -> Milestone:
    """Submit and approve: F05 posts the release, moves the money and sends the payout."""
    m = submitted(dcc, contract, seq)
    response = approve(dcc, m)
    assert response.status_code == 200, response.content
    return milestone(contract, seq)


def admin(perms: list[str] | None = None) -> Any:
    """An active admin with the given areas (2FA is satisfied by `api(user, admin=True)`)."""
    return AdminFactory(permissions=perms or [])


def run_sweeps(dcc: Any, now: Any = None) -> None:
    """Escalation, reminders, pending releases and completions at `now` (each safe to rerun)."""
    with dcc(execute=True):
        services.escalate_due(now)
        reminders.process(now)
        releases.process_pending(now)
        completion.evaluate_all(now)
    drain(dcc)


def raise_dispute(dcc: Any, subject: str, obj: Any, by: Any) -> Dispute:
    """A real `disputes.raise_` (the contract goes DISPUTED)."""
    with dcc(execute=True):
        dispute = disputes.raise_(subject_type=subject, subject_id=obj.pk, raised_by=by, reason=REASON)
    drain(dcc)
    return dispute


def set_applying(dispute: Dispute, outcome: str, amounts: dict | None = None, new_due_at: Any = None) -> Dispute:
    """What ADMN will do before it calls `milestones.apply_outcome`."""
    Dispute.objects.filter(pk=dispute.pk).update(
        status="applying", outcome=outcome, outcome_amounts=amounts or {}, new_due_at=new_due_at
    )
    return Dispute.objects.get(pk=dispute.pk)


def close_dispute(dispute: Dispute) -> None:
    """ADMN resolves the dispute and CNTR moves the contract back to ACTIVE (done by hand until ADMN exists)."""
    Dispute.objects.filter(pk=dispute.pk).update(status="resolved", resolved_at=timezone.now())
    Contract.objects.filter(pk=dispute.contract_id).update(status="ACTIVE")


def no_bank_details(*texts: str, last4: str = "", ref: str = "") -> None:
    for text in texts:
        if last4:
            assert last4 not in text, text
        if ref:
            assert ref not in text, text


def all_texts() -> list[str]:
    """Every notification body and payload and every audit row's data, for leak checks."""
    out = [f"{b} {p}" for b, p in Notification.objects.values_list("body", "payload")]
    out += [f"{a} {d}" for a, d in AuditLog.objects.values_list("action", "data")]
    return out
