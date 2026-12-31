# mypy: ignore-errors
# ruff: noqa: S101
"""Whole journeys through the legal module (legal.module.prompt.md section 4)."""

import io
from datetime import timedelta
from typing import Any

import pytest
from django.utils import timezone
from pypdf import PdfReader

from crowdraise.contracts import services
from crowdraise.contracts.models import Contract
from crowdraise.deals.models import Deal, DealStatus, DealSummary
from crowdraise.legal import drafts, signing
from crowdraise.legal.models import ContractVersion, DealRecord, LegalBriefing
from crowdraise.legal.tests.helpers import API, BRIEFING, CLEAN, api, assert_error
from crowdraise.legal.tests.test_fake_signing_record import back, finish, ready  # noqa: F401 - `ready` is a fixture
from crowdraise.legal.tests.test_templates import boss, evidence, fit  # noqa: F401 - fixtures
from crowdraise.onboarding.models import AccreditationCheck
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db


def test_legal_p01_p10_template_to_signed_record(ai, worker, contract, boss, evidence, files, request) -> None:  # noqa: F811
    template = fit(contract, boss, evidence)
    ai.on("contract_free_text", {"values": [{"key": "free_business_description", "text": "It makes tools."}]})
    signed_contract = request.getfixturevalue("ready")  # drafts, reviews, approves and sends
    finish(signed_contract)
    record = DealRecord.objects.get()
    assert record.template == {"key": template.key, "version": 1, "text_hash": template.text_hash}
    text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(files[record.signed_pdf_id])).pages)
    amount = f"{signed_contract.terms_snapshot['investment_amount'] / 100:,.2f}"
    assert amount in text and "It makes tools." in text and signed_contract.status == "AWAITING_FUNDING"
    assert set(LegalBriefing.objects.values_list("party", flat=True)) == {"founder", "investor"}


def test_legal_p04_changes_lead_to_a_new_contract(ai, worker, contract) -> None:
    ai.on("contract_review", CLEAN).on("legal_briefing", BRIEFING)
    first = drafts.create_draft(contract.founder, contract.pk)
    worker.run()
    drafts.decide(contract.founder, contract.pk, 1, first.pdf_sha256)
    drafts.decide(contract.investor, contract.pk, 1, first.pdf_sha256, reason="Please lower the amount.")
    deal = Deal.objects.get(pk=contract.deal_id)
    assert deal.status == DealStatus.OPEN
    old = DealSummary.objects.get(deal=deal, version=1)
    assert old.status == "superseded"

    DealSummary.objects.create(
        deal=deal, version=2, status="confirmed", terms=old.terms, fee_rates=old.fee_rates, source_hash="h2",
        created_by_party="founder",
    )  # fmt: skip
    Deal.objects.filter(pk=deal.pk).update(status=DealStatus.AGREED)
    second = services.create_from_deal(Deal.objects.get(pk=deal.pk), actor=deal.founder)
    assert drafts.create_draft(second.founder, second.pk).number == 1
    assert Contract.objects.get(pk=contract.pk).status == "TERMINATED"
    first.refresh_from_db()
    assert first.approvals.count() == 1 and ContractVersion.objects.count() == 2


def test_legal_p06_accreditation_can_expire_mid_flow(ready) -> None:  # noqa: F811
    checks = AccreditationCheck.objects.filter(investor=ready.investor)
    checks.update(expires_at=timezone.now() - timedelta(minutes=1))
    with pytest.raises(DomainError) as caught:
        signing.signing_link(ready.investor, ready.pk, back(ready))
    assert caught.value.status == 403 and "accreditation" in caught.value.code
    assert signing.signing_link(ready.founder, ready.pk, back(ready))  # the founder is not affected
    checks.update(expires_at=timezone.now() + timedelta(days=30))
    assert signing.signing_link(ready.investor, ready.pk, back(ready))


def test_legal_p09_admins_see_the_contract_but_nothing_private(ready, contracts_admin) -> None:  # noqa: F811
    client: Any = api(contracts_admin)
    for path in ("draft", "versions", "pdf", "signatures"):
        assert client.get(f"{API}/contracts/{ready.pk}/{path}").status_code == 200, path
    assert_error(client.get(f"{API}/contracts/{ready.pk}/briefing"), 404, "not_found")
    assert_error(client.get(f"{API}/deals/{ready.deal_id}/legal/risk"), 404, "not_found")
