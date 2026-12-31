# mypy: ignore-errors
# ruff: noqa: S101
"""The template library and drafting from a structured template (LEGAL-T14 to T30)."""

import copy
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

import pytest
from django.utils import timezone

from crowdraise import legal
from crowdraise.accounts.models import Role
from crowdraise.audit.models import AuditLog
from crowdraise.auth.tests.factories import AdminFactory, UserFactory
from crowdraise.contracts.tests.helpers import client_for
from crowdraise.files import storage
from crowdraise.legal import drafts, template_spec, templates
from crowdraise.legal.models import ContractTemplate, ContractVersion
from crowdraise.legal.tests.helpers import API, CLEAN, api, assert_error, structured_clauses
from crowdraise.platform import settings_service
from crowdraise.platform.errors import DomainError

pytestmark = pytest.mark.django_db
ADMIN_URL = f"{API}/admin/contract-templates"
PLACED = {
    "instrument", "investment_amount", "funding_mode", "equity_pct", "pre_money_valuation", "cooling_off_days",
    "governing_law", "funding_phases", "milestones", "currency",
}  # fmt: skip


@pytest.fixture
def boss(db: Any) -> Any:
    return AdminFactory(super=True)


@pytest.fixture
def evidence(files: Any, boss: Any, monkeypatch: Any) -> Any:
    row = storage.put_bytes(boss, "template_approval", "approval.pdf", b"%PDF-", "application/pdf")
    return row


def body(**changes: Any) -> dict[str, Any]:
    return {
        "key": "equity_standard",
        "title": "FIXTURE ONLY - not approved by counsel",
        "instrument": "equity",
        "clauses": structured_clauses(),
        "required_terms": ["instrument", "investment_amount", "equity_pct"],
        **changes,
    }


def counsel(evidence: Any, **changes: Any) -> dict[str, Any]:
    return {
        "counsel_name": "A. Lawyer",
        "counsel_firm": "Law LLP",
        "approved_at": timezone.localdate(),
        "approval_document_id": evidence.pk,
        "reason": "Approved by counsel today.",
        **changes,
    }


def approved(boss: Any, evidence: Any, **changes: Any) -> ContractTemplate:
    return templates.approve(boss, templates.create(boss, **body(**changes)), **counsel(evidence))


def codes(clauses: Any, required: Any = ("instrument",)) -> set[str]:
    return {row["code"] for row in template_spec.validate(clauses, list(required))}


def test_legal_t14_t15_validator() -> None:
    good = structured_clauses()
    assert template_spec.validate(good, ["instrument", "milestones"]) == []
    assert codes(structured_clauses(notices="{{nonsense}}")) == {"unknown_placeholder"}
    assert codes(structured_clauses(notices="{{ 12 }}")) == {"unknown_placeholder"}
    assert codes(structured_clauses(notices="<b>Hi</b>")) == {"html_not_allowed"}
    assert codes(structured_clauses(funding_schedule="Paid at once.")) == {"schedule_missing"}
    assert codes(good, ["instrument", "vesting"]) == {"required_term_unplaced"}
    renumbered, no_hint = copy.deepcopy(good), copy.deepcopy(good)
    renumbered[1]["number"] = "9"
    assert codes(renumbered) == {"bad_numbering"}
    no_hint[1]["free_text_hints"] = {}
    assert codes(no_hint) == {"free_text_unused"}
    assert codes(good[:-1]) == {"missing_clause_kind"}


def test_legal_t16_t19_life_of_a_template_over_the_api(boss, evidence) -> None:
    client = client_for(boss, mfa=True)
    made = client.post(ADMIN_URL, body(clauses=structured_clauses()[:-1]), format="json")
    assert made.status_code == 201, made.content
    row = made.json()
    assert row["status"] == "draft" and [item["code"] for item in row["problems"]] == ["missing_clause_kind"]
    path = f"{ADMIN_URL}/{row['id']}"
    data = {**counsel(evidence), "approved_at": str(timezone.localdate()), "approval_document_id": str(evidence.pk)}
    refused = client.post(f"{path}/versions/1/approve", data, format="json")
    assert assert_error(refused, 422, "template_invalid")["problems"]
    assert client.patch(path, {"clauses": structured_clauses()}, format="json").json()["problems"] == []
    done = client.post(f"{path}/versions/1/approve", data, format="json")
    assert done.status_code == 200 and done.json()["status"] == "approved" and len(done.json()["text_hash"]) == 64
    entry = AuditLog.objects.get(action="legal.template_approved")
    assert "Confidentiality" not in str(entry.data)
    assert_error(client.patch(path, {"title": "New"}, format="json"), 409, "template_not_editable")
    second = client.post(f"{path}/versions", {"changes": {"title": "Second"}}, format="json").json()
    assert (second["version"], second["status"], second["title"]) == (2, "draft", "Second")
    assert [item["version"] for item in client.get(ADMIN_URL).json()["results"]] == [2, 1]
    assert len(client.get(f"{ADMIN_URL}?status=draft").json()["results"]) == 1
    assert_error(client.get(f"{ADMIN_URL}/{uuid4()}"), 404, "not_found")
    assert_error(client.post(f"{path}/versions/9/approve", data, format="json"), 404, "not_found")


def test_legal_t17_counsel_record_is_required(boss, evidence) -> None:
    row = templates.create(boss, **body())
    client = client_for(boss, mfa=True)
    url = f"{ADMIN_URL}/{row.pk}/versions/1/approve"
    base = {**counsel(evidence), "approved_at": str(timezone.localdate()), "approval_document_id": str(evidence.pk)}
    for change in (
        {"counsel_name": ""},
        {"counsel_firm": ""},
        {"reason": "short"},
        {"approved_at": str(date.today() + timedelta(days=3))},
    ):
        assert_error(client.post(url, {**base, **change}, format="json"), 400, "validation_error")
    wrong = storage.put_bytes(boss, "other", "x.pdf", b"%PDF-", "application/pdf")
    assert_error(
        client.post(url, {**base, "approval_document_id": str(wrong.pk)}, format="json"), 422, "template_invalid"
    )
    row.refresh_from_db()
    assert row.status == "draft"


def test_legal_t19_approved_text_cannot_change(boss, evidence) -> None:
    row = approved(boss, evidence)
    row.title = "Changed"
    with pytest.raises(DomainError) as caught:
        row.save()
    assert caught.value.code == "template_not_editable"


def test_legal_t20_t21_one_active_key_and_retire(boss, evidence) -> None:
    first = approved(boss, evidence)
    with pytest.raises(DomainError) as caught:
        approved(boss, evidence, key="equity_other")
    assert caught.value.code == "instrument_template_exists"
    second = templates.approve(boss, templates.new_version(boss, first), **counsel(evidence))
    assert templates.active_for("equity") == second  # the new version takes over
    drafts.retire_template(boss, first.pk, "No longer used by us.")
    assert templates.active_for("equity") is None and templates.get_pinned("equity_standard", 1) == first
    assert set(ContractTemplate.objects.filter(key="equity_standard").values_list("status", flat=True)) == {"retired"}


def test_legal_t22_permissions(boss, evidence, founder, investor, contracts_admin) -> None:
    approved(boss, evidence)
    assert client_for(contracts_admin, mfa=True).get(ADMIN_URL).status_code == 403
    assert api(investor).get(ADMIN_URL).status_code == 403
    for user in (founder, investor):
        (row,) = api(user).get(f"{API}/contract-templates").json()["results"]
        assert set(row) == {"id", "key", "title", "instrument", "version", "counsel_firm", "approved_at"}
    assert_error(api(UserFactory(role=Role.ENGINEER)).get(f"{API}/contract-templates"), 403, "forbidden_role")


def test_legal_t23_template_terms(boss, evidence) -> None:
    assert legal.template_terms("equity") is None
    approved(boss, evidence)
    assert legal.template_terms("equity") == PLACED and legal.template_terms("safe") is None


def snapshot(contract: Any) -> dict[str, Any]:
    return {key: value for key, value in contract.terms_snapshot.items() if key in PLACED or key == "fees"}


def fit(contract: Any, boss: Any, evidence: Any, **bodies: str) -> ContractTemplate:
    """A template that has a place for every term this contract agreed on."""
    agreed = [key for key in template_spec.SUMMARY_TERM_KEYS if contract.terms_snapshot.get(key) not in (None, [], "")]
    extra = " ".join(f"{{{{{key}}}}}" for key in sorted(set(agreed) - PLACED))
    placed = "The investor invests {{investment_amount}}."
    for key in sorted(set(agreed) & PLACED - {"investment_amount", "funding_phases", "milestones", "currency"}):
        placed += f" {{{{{key}}}}}."
    text = {
        "investment_terms": f"{placed} {extra}".strip(),
        "termination": "The parties may stop.",
        "governing_law": "US law applies.",
        **bodies,
    }
    instrument = contract.terms_snapshot["instrument"]
    return approved(
        boss, evidence, instrument=instrument, clauses=structured_clauses(**text), required_terms=["investment_amount"]
    )


def test_legal_t25_t26_draft_from_a_structured_template(ai, worker, contract, boss, evidence) -> None:
    template = fit(contract, boss, evidence)
    text = "The company makes tools for small shops."
    ai.on("contract_free_text", {"values": [{"key": "free_business_description", "text": text}]})
    version = drafts.create_draft(contract.founder, contract.pk)
    contract.refresh_from_db()
    assert version.draft_source == "template_approved" and "{{" not in version.content
    assert (contract.template_key, contract.template_version) == (template.key, 1)
    assert version.numeric_check["passed"] and version.template_diff == {"passed": True, "differences": []}
    written = [clause for clause in version.clauses if clause["ai_written"]]
    assert [clause["body"] for clause in written] == [text] and text in version.content
    assert "Payment 1: USD" in version.content
    assert drafts.verified_pdf(version).startswith(b"%PDF-")

    # A retired template keeps serving the contracts drafted from it (T43).
    templates.retire(boss, template.key, "No longer used by us.")
    assert drafts.verified_pdf(ContractVersion.objects.get(pk=version.pk))


@pytest.mark.parametrize("text", ["Founded in 2020.", "Growing 10%", "Costs $", "{{x}}", "You should invest."])
def test_legal_t27_free_text_never_holds_a_number(ai, contract, boss, evidence, text) -> None:
    fit(contract, boss, evidence)
    ai.on("contract_free_text", {"values": [{"key": "free_business_description", "text": text}]})
    with pytest.raises(DomainError) as caught:
        drafts.create_draft(contract.founder, contract.pk)
    assert caught.value.code == "ai_invalid_output" and len(ai.prompts("contract_free_text")) == 2
    assert not ContractVersion.objects.exists()


def test_legal_t29_terms_and_template_must_fit(contract, boss, evidence) -> None:
    fit(contract, boss, evidence, investment_terms="{{investment_amount}} by {{instrument}}.")
    with pytest.raises(DomainError) as caught:
        drafts.create_draft(contract.founder, contract.pk)
    assert caught.value.code == "unmapped_term" and caught.value.details["term_keys"]


def test_legal_t50_tampered_template_is_refused(ai, worker, contract, boss, evidence) -> None:
    template = fit(contract, boss, evidence)
    ai.on("contract_free_text", {"values": [{"key": "free_business_description", "text": "A company."}]})
    ai.on("contract_review", CLEAN)
    version = drafts.create_draft(contract.founder, contract.pk)
    clauses = copy.deepcopy(template.clauses)
    clauses[-1]["body"] += " More."
    ContractTemplate.objects.filter(pk=template.pk).update(clauses=clauses)
    with pytest.raises(DomainError) as caught:
        drafts.verified_pdf(ContractVersion.objects.get(pk=version.pk))
    assert caught.value.code == "template_diff"


def test_template_only_mode_regenerates_from_the_template(contract, boss, evidence, monkeypatch) -> None:
    fit(contract, boss, evidence, recitals="The parties want to work together.")
    modes = {"LEGAL_DRAFTING_MODE": "template_only"}
    monkeypatch.setattr(settings_service, "get", modes.get)
    drafts.create_draft(contract.founder, contract.pk)
    assert drafts.create_draft(contract.founder, contract.pk, regenerate=True).draft_source == "template_approved"
    modes["LEGAL_DRAFTING_MODE"] = "full"
    assert drafts.create_draft(contract.founder, contract.pk, regenerate=True).draft_source != "template_approved"
