"""MKT-F07 hosted runs in Core: MKT-T47 to T55, T59 and T60 of docs/17-mkt/tests/README.md."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone

from crowdraise import ledger
from crowdraise.accounts.models import User
from crowdraise.events.models import OutboxEvent
from crowdraise.events.testing import drain
from crowdraise.jobs import registry
from crowdraise.jobs import services as job_services
from crowdraise.jobs.models import Job
from crowdraise.marketplace import buying, credits
from crowdraise.marketplace import constants as c
from crowdraise.marketplace.models import AgentListing, AgentRun, CreditReservation, Purchase
from crowdraise.marketplace.tests.support import (
    PROMPT,
    PURCHASES,
    URL,
    bought,
    client_for,
    error,
    give_credits,
    make_buyer,
    on_sale,
    portable_on_sale,
    publish,
    set_status,
)
from crowdraise.platform import ai_budget, providers
from crowdraise.platform.errors import DomainError

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("fund_env")]
INPUTS = {"topic": "Boats"}


@pytest.fixture
def ai() -> Any:
    return providers.get("llm")


@pytest.fixture
def owned(charging: Any, dcc: Any) -> Purchase:
    """A paid hosted purchase with a run fee of 100, and credits for ten runs."""
    buyer = make_buyer()
    purchase = bought(buyer, on_sale(), dcc)
    give_credits(buyer, 1000)
    return purchase


def start(purchase: Purchase, user: User | None = None, inputs: Any = INPUTS, key: str = "") -> Any:
    return client_for(user or purchase.buyer).post(
        f"{PURCHASES}/{purchase.pk}/runs",
        {"inputs": inputs},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
    )


def answer(output: Any, err: str | None = None) -> dict[str, Any]:
    return {"output": output, "error": err, "model": "m", "usage": {"input_tokens": 10, "output_tokens": 5}}


def finished(purchase: Purchase, dcc: Any) -> AgentRun:
    with dcc(execute=True):
        response = start(purchase)
    assert response.status_code == 202, response.content
    return AgentRun.objects.get(pk=response.json()["run_id"])


def test_mkt_t47_successful_run(owned: Purchase, ai: Any, dcc: Any) -> None:
    seller = ("user", owned.listing.seller_id)
    before = ledger.balance(ledger.account("marketplace_payable", seller, "USD"))
    fees = ledger.balance(buying.platform_account("platform_fees", "USD"))
    ai.script(c.RUN_PATH, answer({"post": "We sell boats."}))
    run = finished(owned, dcc)
    assert (run.status, run.charge_status, run.fee_minor) == ("succeeded", "charged", 100)
    assert run.outputs == {"post": "We sell boats."} and run.usage["output_tokens"] == 5
    assert credits.available(owned.buyer_id) == 900 and credits.reserved(owned.buyer_id) == 0
    assert ledger.balance(ledger.account("marketplace_payable", seller, "USD")) - before == 90
    assert ledger.balance(buying.platform_account("platform_fees", "USD")) - fees == 10
    owned.refresh_from_db()
    assert owned.status == "delivered" and AgentListing.objects.get(pk=owned.listing_id).run_count == 1
    assert OutboxEvent.objects.filter(type="run.completed").count() == 1
    sent = ai.calls[-1][1]["json"]
    assert sent["definition"]["system_prompt"] == PROMPT and sent["inputs"] == INPUTS
    client = client_for(owned.buyer)
    detail = client.get(f"/api/v1/marketplace/runs/{run.pk}").json()
    assert (detail["outputs"], detail["inputs"], detail["ai_generated"]) == (run.outputs, INPUTS, True)
    row = client.get(f"{PURCHASES}/{owned.pk}/runs").json()["results"][0]
    assert "inputs" not in row and "outputs" not in row
    assert PROMPT not in str(detail) + str(row)


@pytest.mark.parametrize(
    ("inputs", "field"),
    [
        ({}, "topic"),
        ({"topic": 5}, "topic"),
        ({"topic": "a", "extra": 1}, "extra"),
        ({"topic": "a\x00"}, "inputs"),
    ],
)
def test_mkt_t48_bad_inputs(owned: Purchase, inputs: Any, field: str) -> None:
    details = error(start(owned, inputs=inputs), 400, "validation_error")
    assert list(details["fields"]) == [field]
    assert not AgentRun.objects.exists() and not Job.objects.filter(kind=c.RUN_JOB).exists()


def test_mkt_t48_all_inputs_together_have_a_limit() -> None:
    from crowdraise.marketplace import runs

    schema = {"type": "object", "properties": {"text": {"type": "string"}}}
    with pytest.raises(DomainError) as caught:
        runs._check_inputs(schema, {"text": "a" * 20_000})
    assert list((caught.value.details or {})["fields"]) == ["inputs"]


def test_mkt_t49_not_enough_credits(charging: Any, dcc: Any) -> None:
    buyer = make_buyer()
    purchase = bought(buyer, on_sale(), dcc)
    give_credits(buyer, 50)
    details = error(start(purchase), 402, "insufficient_credits")
    assert (details["available_minor"], details["needed_minor"]) == (50, 100)
    assert not AgentRun.objects.exists()


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (answer(None, "output_invalid"), "output_invalid"),
        (answer({"wrong": 1}), "output_invalid"),
        (answer(None, "output_blocked"), "output_blocked"),
        (answer(None, "time_limit"), "time_limit"),
        (answer(None, "something_new"), "run_failed"),
        (providers.ProviderError("down"), "ai_unavailable"),
        (RuntimeError("bug"), "run_failed"),
    ],
)
def test_mkt_t51_failed_runs_are_free(owned: Purchase, ai: Any, dcc: Any, reply: Any, code: str) -> None:
    ai.script(c.RUN_PATH, reply)
    run = finished(owned, dcc)
    assert (run.status, run.charge_status, run.error_code) == ("failed", "not_charged", code)
    assert credits.available(owned.buyer_id) == 1000 and run.reservation.status == "cancelled"  # type: ignore[union-attr]
    assert OutboxEvent.objects.filter(type="run.failed").count() == 1
    owned.refresh_from_db()
    assert owned.status == "paid"
    shown = client_for(owned.buyer).get(f"/api/v1/marketplace/runs/{run.pk}").json()
    assert shown["error"]["code"] == code and shown["error"]["message"] and shown["outputs"] is None


def test_mkt_t51_a_finished_run_is_not_run_again(owned: Purchase, ai: Any, dcc: Any) -> None:
    ai.script(c.RUN_PATH, answer(None, "time_limit"))
    run = finished(owned, dcc)
    ai.script(c.RUN_PATH, answer({"post": "x"}))
    with dcc(execute=True):
        assert client_for(owned.buyer).post(f"/api/v1/jobs/{run.job_id}/retry").status_code in (200, 202)
    run.refresh_from_db()
    assert run.status == "failed" and credits.available(owned.buyer_id) == 1000


def test_mkt_t52_concurrent_and_daily_limits(owned: Purchase, settings: Any) -> None:
    for _ in range(2):
        assert start(owned).status_code == 202
    error(start(owned), 409, "run_limit_concurrent")
    assert credits.reserved(owned.buyer_id) == 200
    AgentRun.objects.update(status="failed")
    settings.MKT_DAILY_RUN_CAP = 2
    details = error(start(owned), 429, "run_quota_exceeded")
    assert details["scope"] == "purchase_day" and details["resets_at"].endswith("T00:00:00Z")
    AgentRun.objects.update(created_at=timezone.now() - timedelta(days=1))
    assert start(owned).status_code == 202


def test_mkt_t53_pilot_quota_over_all_purchases(charging: Any, settings: Any, dcc: Any) -> None:
    charging(False)
    settings.MKT_PILOT_MONTHLY_RUNS = 2
    buyer = make_buyer()
    purchases = [bought(buyer, on_sale(), dcc) for _ in range(2)]
    for purchase in purchases:
        assert start(purchase).status_code == 202
    assert error(start(purchases[0]), 429, "run_quota_exceeded")["scope"] == "user_month"
    assert not CreditReservation.objects.exists()
    assert set(AgentRun.objects.values_list("fee_minor", flat=True)) == {0}
    charging(True)
    error(start(purchases[0]), 402, "insufficient_credits")  # T32: new runs are paid once charging is on


def test_mkt_t54_platform_cap_and_budget(owned: Purchase, monkeypatch: pytest.MonkeyPatch) -> None:
    now = timezone.now()
    assert start(owned).status_code == 202
    monkeypatch.setitem(ai_budget.HOSTED_RUN_CAPS, "degrade_1", 1)
    monkeypatch.setattr(ai_budget, "policy", lambda: ai_budget.BudgetPolicy("degrade_1", now))
    assert error(start(owned), 429, "run_quota_exceeded")["scope"] == "platform_day"
    monkeypatch.setattr(ai_budget, "policy", lambda: ai_budget.BudgetPolicy("essential_only", now))
    monkeypatch.setitem(ai_budget.HOSTED_RUN_CAPS, "essential_only", None)
    assert error(start(owned), 503, "ai_paused_budget")["until"]
    assert AgentRun.objects.count() == 1


def test_mkt_t55_who_can_run_what(owned: Purchase, dcc: Any) -> None:
    for user in (make_buyer(), owned.listing.seller):
        error(start(owned, user), 404, "not_found")
        error(client_for(user).get(f"{PURCHASES}/{owned.pk}/runs"), 404, "not_found")
    download = bought(owned.buyer, portable_on_sale(), dcc)
    error(start(download), 409, "not_hosted")
    run_id = start(owned).json()["run_id"]
    error(client_for(owned.listing.seller).get(f"/api/v1/marketplace/runs/{run_id}"), 404, "not_found")
    set_status(owned.listing, "suspended")
    error(start(owned), 409, "listing_suspended")
    Purchase.objects.filter(pk=owned.pk).update(status="refunded", access_revoked_at=timezone.now())
    error(start(owned), 404, "not_found")
    url = f"{PURCHASES}/{owned.pk}/runs"
    error(client_for(owned.buyer).post(url, {"inputs": INPUTS}, format="json"), 400, "idempotency_key_required")


def test_mkt_t59_a_dead_worker_frees_the_credits(owned: Purchase, settings: Any) -> None:
    run = AgentRun.objects.get(pk=start(owned).json()["run_id"])
    AgentRun.objects.filter(pk=run.pk).update(status="running")
    long_ago = timezone.now() - timedelta(seconds=settings.JOB_TIMEOUT_SECONDS + 1)
    Job.objects.filter(target_id=str(run.pk)).update(status="running", started_at=long_ago)
    assert credits.reserved(owned.buyer_id) == 100
    assert job_services.sweep_stuck() == 1
    drain()
    run.refresh_from_db()
    assert (run.status, run.error_code) == ("failed", "run_failed") and credits.available(owned.buyer_id) == 1000
    from crowdraise.marketplace import runs

    with pytest.raises(DomainError):  # the lost worker comes back after all
        runs._succeed(run.pk, {"post": "late"}, {}, "m")
    assert credits.available(owned.buyer_id) == 1000


def test_mkt_t60_runs_use_the_purchased_version(owned: Purchase, ai: Any, dcc: Any) -> None:
    seller = client_for(owned.listing.seller)
    version = seller.get(f"{URL}/{owned.listing_id}").json()["version"]
    changes = {"version": version, "per_run_fee_minor": 500, "title": "New title"}
    assert seller.patch(f"{URL}/{owned.listing_id}", changes, format="json").status_code == 200
    publish(owned.listing_id)
    run = finished(owned, dcc)
    assert (run.status, run.fee_minor, run.listing_version.version) == ("succeeded", 100, 1)


def test_mkt_f07_the_job_kind_is_registered() -> None:
    assert registry.get_function(c.RUN_JOB).__name__ == "run_agent"
