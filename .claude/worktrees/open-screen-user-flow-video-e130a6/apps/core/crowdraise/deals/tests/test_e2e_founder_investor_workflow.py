"""Comprehensive end-to-end Founder & Investor workflow tests covering all 13 requirements and edge cases."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.contracts.models import Contract
from crowdraise.deals.models import Deal, DealMessage, DealOffer, DealStatus
from crowdraise.files import storage
from crowdraise.files.models import Document
from crowdraise.legal.documents import digest
from crowdraise.legal.models import ContractVersion
from crowdraise.onboarding.models import FounderProfile, InvestorProfile
from crowdraise.startups.models import Artifact, PitchSession, ProjectContext, Startup, StartupStatus

pytestmark = pytest.mark.django_db(transaction=True)

API = "/api/v1"


def _client(user: User) -> APIClient:
    c = APIClient()
    res = c.post(
        f"{API}/auth/login",
        {"email": user.email, "password": "StrongPass!123"},
        format="json",
        HTTP_X_CLIENT="web",
    )
    assert res.status_code == 200, res.json()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {res.json()['access_token']}")
    return c


def _make_user(email: str, role: str, name: str) -> User:
    u = User.objects.create(
        email=email,
        full_name=name,
        role=role,
        status=UserStatus.ACTIVE,
        country="US",
        email_verified_at=timezone.now(),
    )
    u.set_password("StrongPass!123")
    u.save(update_fields=["password"])
    if role == Role.FOUNDER:
        FounderProfile.objects.create(
            user=u,
            headline="Serial fintech founder",
            background="10 years building B2B payments infrastructure.",
            skills=["Payments", "Python", "Fundraising"],
        )
    elif role == Role.INVESTOR:
        InvestorProfile.objects.create(
            user=u,
            industries=["fintech", "saas"],
            stages=["mvp"],
            ticket_min_minor=10_000,
            ticket_max_minor=50_000_000,
        )
    return u


def _publishable_startup(founder: User, *, ask_minor: int = 5_000_000, equity_pct: str = "10.00") -> Startup:
    s = Startup.objects.create(
        owner=founder,
        name="SolarLedger",
        slug="solarledger-e2e",
        tagline="Automated treasury for clean energy installers",
        industry="fintech",
        stage="mvp",
        status=StartupStatus.READY,
        funding_ask_minor=ask_minor,
        currency="USD",
        equity_offered_pct=Decimal(equity_pct),
        legal_entity_name="SolarLedger Inc.",
        entity_state="DE",
        ein="12-3456789",
    )
    PitchSession.objects.create(
        startup=s,
        progress_pct=100,
        answers={
            "problem": {
                "text": "Installers wait 60 days for rebate payouts.",
                "structured": {"summary": "60-day payout lag"},
            },
            "solution": {
                "text": "Instant milestone-backed treasury ledger.",
                "structured": {"summary": "Instant treasury"},
            },
            "funding_ask": {"text": "$50,000 seed ask", "structured": {"amount_minor": ask_minor}},
            "equity_offered": {"text": "10% equity", "structured": {"equity_pct": equity_pct}},
        },
    )
    ctx = ProjectContext.objects.create(startup=s, version=1, content={"identity": {"name": s.name}})
    for kind in ("feasibility", "deck", "proposal", "summary"):
        content = (
            {
                "overview": {"strengths": ["Strong unit economics"], "concerns": ["Early stage"]},
                "computed": {"score": 82, "verdict": "promising"},
            }
            if kind == "feasibility"
            else {"text": f"{kind} content"}
        )
        Artifact.objects.create(
            startup=s,
            kind=kind,
            version=1,
            context_version=ctx.version,
            status="ready",
            format="pdf",
            content=content,
        )
    return s


def test_full_founder_investor_e2e_workflow(monkeypatch: Any) -> None:
    stored: dict[UUID, bytes] = {}

    def fake_put(owner: Any, kind: str, filename: str, data: bytes, mime: str) -> Document:
        row = Document.objects.create(
            owner=owner,
            kind=kind,
            filename=filename,
            s3_key=f"e2e/{kind}/{filename}",
            mime=mime,
            size=len(data),
            sha256=digest(data),
            upload_status=Document.UploadStatus.UPLOADED,
            scan_status=Document.ScanStatus.CLEAN,
        )
        stored[row.pk] = data
        return row

    monkeypatch.setattr(storage, "put_bytes", fake_put)
    monkeypatch.setattr(storage, "read_bytes", lambda doc: stored[doc.pk])
    monkeypatch.setattr(storage, "presign_download", lambda doc, _u: (f"https://files.test/{doc.pk}", timezone.now()))

    founder = _make_user("founder.e2e@example.test", Role.FOUNDER, "Ada Founder")
    investor = _make_user("investor.e2e@example.test", Role.INVESTOR, "Ivan Investor")
    outsider = _make_user("outsider.e2e@example.test", Role.INVESTOR, "Oscar Outsider")
    fc, ic, oc = _client(founder), _client(investor), _client(outsider)

    # 1 & 2. Startup creation & publication ($50,000 ask, 10% offered equity)
    startup = _publishable_startup(founder, ask_minor=5_000_000, equity_pct="10.00")
    pub = fc.post(f"{API}/startups/{startup.pk}/publish", {"reviewed_flagged": True}, format="json")
    assert pub.status_code == 200, pub.json()
    assert pub.json()["status"] == "published"

    # 3. Startup automatically visible in Investor Marketplace feed & keyword search + full public details
    feed = ic.get(f"{API}/matching/feed")
    assert feed.status_code == 200
    assert any((item.get("startup_id") or item.get("id")) == str(startup.pk) for item in feed.json()["results"])

    search = ic.get(f"{API}/matching/search", {"q": "SolarLedger"})
    assert search.status_code == 200
    assert any((item.get("startup_id") or item.get("id")) == str(startup.pk) for item in search.json()["results"])

    detail = ic.get(f"{API}/startups/{startup.pk}/public")
    assert detail.status_code == 200
    d_json = detail.json()
    assert d_json["startup"]["funding_ask_minor"] == 5_000_000
    assert d_json["startup"]["equity_offered_pct"] == "10.00"
    assert d_json["startup"]["owner"]["full_name"] == "Ada Founder"
    assert "B2B payments" in d_json["startup"]["owner"]["background"]

    # 4 & 5. Open deal & submit partial investment offer ($500 on $50,000 ask at 10% -> 0.1% equity!)
    deal_res = ic.post(f"{API}/deals", {"startup_id": str(startup.pk)}, format="json")
    assert deal_res.status_code == 201
    deal_id = deal_res.json()["id"]
    assert deal_res.json()["startup"]["funding_ask_minor"] == 5_000_000
    assert deal_res.json()["startup"]["equity_offered_pct"] == "10.00"

    # Edge case: invalid investment amount (<= 0 or < $1)
    bad_amt = ic.post(f"{API}/deals/{deal_id}/offers", {"investment_amount_minor": 0}, format="json")
    assert bad_amt.status_code in (400, 422)

    # Edge case: outsider cannot submit offer or view deal
    assert (
        oc.post(f"{API}/deals/{deal_id}/offers", {"investment_amount_minor": 50_000}, format="json").status_code == 404
    )

    offer1_res = ic.post(
        f"{API}/deals/{deal_id}/offers",
        {"investment_amount_minor": 50_000, "note": "Initial partial check"},
        format="json",
    )
    assert offer1_res.status_code == 201, offer1_res.json()
    offer1 = offer1_res.json()["offer"]
    assert offer1["investment_amount_minor"] == 50_000
    assert offer1["auto_calculated_equity_pct"] == "0.1"
    assert offer1["equity_pct"] == "0.1"
    assert offer1["is_custom_equity"] is False
    assert offer1["status"] == "pending"

    # Edge case: duplicate identical pending offer rejected with 409
    dup = ic.post(
        f"{API}/deals/{deal_id}/offers",
        {"investment_amount_minor": 50_000, "note": "Initial partial check"},
        format="json",
    )
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_offer"

    # Edge case: investor cannot accept their own offer
    own_accept = ic.post(f"{API}/deals/{deal_id}/offers/{offer1['id']}/respond", {"action": "accept"}, format="json")
    assert own_accept.status_code == 409

    # Verify Founder Dashboard shows the pending offer with exact amount & equity
    f_dash = fc.get(f"{API}/dashboards/founder")
    assert f_dash.status_code == 200
    s_card = next(x for x in f_dash.json()["startups"] if x["id"] == str(startup.pk))
    assert s_card["offers"][0]["latest_offer"]["investment_amount_minor"] == 50_000
    assert s_card["offers"][0]["latest_offer"]["equity_pct"] == "0.1"

    # 6 & 7. Reject offer -> custom equity offer -> founder counter -> investor accepts
    rej = fc.post(
        f"{API}/deals/{deal_id}/offers/{offer1['id']}/respond",
        {"action": "reject", "rejection_reason": "Minimum check size is $1,000."},
        format="json",
    )
    assert rej.status_code == 200 and rej.json()["offer"]["status"] == "rejected"

    # Investor submits custom equity offer: $2,500 (auto=0.5%) asking for custom 0.75%
    offer2_res = ic.post(
        f"{API}/deals/{deal_id}/offers",
        {"investment_amount_minor": 250_000, "equity_pct": "0.75", "note": "Requesting 0.75% for early risk"},
        format="json",
    )
    assert offer2_res.status_code == 201
    offer2 = offer2_res.json()["offer"]
    assert offer2["auto_calculated_equity_pct"] == "0.5"
    assert offer2["equity_pct"] == "0.75"
    assert offer2["is_custom_equity"] is True

    # Founder counters with $2,500 for 0.6% equity
    counter_res = fc.post(
        f"{API}/deals/{deal_id}/offers/{offer2['id']}/respond",
        {
            "action": "counter",
            "investment_amount_minor": 250_000,
            "equity_pct": "0.6",
            "note": "Meet in the middle at 0.6%",
        },
        format="json",
    )
    assert counter_res.status_code == 200
    offer3 = counter_res.json()["offer"]
    assert offer3["proposed_by"] == "founder"
    assert offer3["equity_pct"] == "0.6"
    assert DealOffer.objects.get(pk=offer2["id"]).status == DealOffer.Status.COUNTERED

    # 8. Two-way messaging and persistence
    m1 = ic.post(
        f"{API}/deals/{deal_id}/messages",
        {
            "body": "Agreed on $2,500 for 0.6% equity if we get quarterly revenue reports.",
            "client_id": "11111111-1111-4111-8111-111111111111",
        },
        format="json",
    )
    assert m1.status_code == 201
    m2 = fc.post(
        f"{API}/deals/{deal_id}/messages",
        {"body": "Deal! Quarterly revenue reports are included.", "client_id": "22222222-2222-4222-8222-222222222222"},
        format="json",
    )
    assert m2.status_code == 201
    history = ic.get(f"{API}/deals/{deal_id}/messages")
    assert history.status_code == 200
    bodies = [m["body"] for m in history.json()["results"]]
    assert any("quarterly revenue reports" in b.lower() for b in bodies)
    assert any("Quarterly revenue reports are included" in b for b in bodies)

    # Investor accepts founder's counteroffer ($2,500 for 0.6%)
    acc = ic.post(f"{API}/deals/{deal_id}/offers/{offer3['id']}/respond", {"action": "accept"}, format="json")
    assert acc.status_code == 200 and acc.json()["offer"]["status"] == "accepted"

    # 9 & 10. Mutual deal confirmation -> transition to Contracts + auto draft v1
    fin1 = ic.post(f"{API}/deals/{deal_id}/finalize", format="json")
    assert fin1.status_code == 200, fin1.json()
    assert fin1.json()["mutually_confirmed"] is False
    assert fin1.json()["investor_confirmed"] is True
    assert fin1.json()["founder_confirmed"] is False
    assert fin1.json()["contract_id"] is None

    fin2 = fc.post(f"{API}/deals/{deal_id}/finalize", format="json")
    assert fin2.status_code == 200, fin2.json()
    assert fin2.json()["mutually_confirmed"] is True
    contract_id = fin2.json()["contract_id"]
    assert contract_id is not None

    deal_row = Deal.objects.get(pk=deal_id)
    assert deal_row.status == DealStatus.CONTRACTING
    assert str(deal_row.contract_id) == contract_id
    assert DealMessage.objects.filter(deal=deal_row).count() >= 5

    # 11. Automatic contract draft v1 reflects FINAL agreed terms ($2,500 / 0.6%) and transcript, NOT rejected $500/0.1%
    draft_res = ic.get(f"{API}/contracts/{contract_id}/draft")
    assert draft_res.status_code == 200
    v1 = draft_res.json()
    assert v1["status"] == "ready"
    assert v1["version"] == 1
    assert v1["ai_generated"] is True
    assert v1["is_legally_reviewed"] is False
    assert v1["is_mutually_approved"] is False
    assert len(v1["clauses"]) >= 6
    assert "2,500.00" in v1["content"]
    assert "0.6%" in v1["content"] or "0.60%" in v1["content"]
    assert "quarterly revenue reports" in v1["content"].lower()
    assert "USD 500.00" not in v1["content"]  # rejected offer excluded!

    # 12. Mutual approval -> post-approval clause edit creates v2 & RESETS approvals -> renewed mutual approval!
    app_i1 = ic.post(
        f"{API}/contracts/{contract_id}/draft/approve",
        {"version": v1["version"], "pdf_sha256": v1["pdf_sha256"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-app-i1",
    )
    assert app_i1.status_code == 200 and app_i1.json()["approvals"] == ["investor"]

    app_f1 = fc.post(
        f"{API}/contracts/{contract_id}/draft/approve",
        {"version": v1["version"], "pdf_sha256": v1["pdf_sha256"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-app-f1",
    )
    assert app_f1.status_code == 200
    assert app_f1.json()["is_mutually_approved"] is True
    assert app_f1.json()["approvals"] == ["founder", "investor"]

    # Now Founder adds a new clause after mutual approval -> MUST create v2 and RESET approvals to []
    updated_clauses = [
        *v1["clauses"],
        {
            "id": "quarterly-reporting",
            "title": "9. Quarterly Financial Reporting",
            "category": "negotiated",
            "body": "SolarLedger Inc. shall deliver unaudited quarterly revenue and cash-flow statements "
            "within 30 days of quarter end.",
        },
    ]
    edit_res = fc.put(
        f"{API}/contracts/{contract_id}/draft/clauses",
        {"clauses": updated_clauses, "change_summary": "Added dedicated quarterly reporting clause"},
        format="json",
    )
    assert edit_res.status_code == 200, edit_res.json()
    v2 = edit_res.json()
    assert v2["version"] == 2
    assert v2["approvals"] == []  # Prior approvals invalidated!
    assert v2["is_mutually_approved"] is False
    assert len(v2["clauses"]) == len(v1["clauses"]) + 1

    # Edge case: approving stale v1 fails with 409 draft_version_conflict
    stale = ic.post(
        f"{API}/contracts/{contract_id}/draft/approve",
        {"version": 1, "pdf_sha256": v1["pdf_sha256"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-app-stale",
    )
    assert stale.status_code == 409

    # Version history records v2 (current) and v1 (superseded)
    versions = ic.get(f"{API}/contracts/{contract_id}/versions")
    assert versions.status_code == 200
    vlist = versions.json()["results"]
    assert [v["version"] for v in vlist] == [2, 1]
    assert vlist[1]["superseded_at"] is not None

    # Renewed mutual approval on v2
    assert (
        ic.post(
            f"{API}/contracts/{contract_id}/draft/approve",
            {"version": 2, "pdf_sha256": v2["pdf_sha256"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="e2e-app-i2",
        ).status_code
        == 200
    )
    final_app = fc.post(
        f"{API}/contracts/{contract_id}/draft/approve",
        {"version": 2, "pdf_sha256": v2["pdf_sha256"]},
        format="json",
        HTTP_IDEMPOTENCY_KEY="e2e-app-f2",
    )
    assert final_app.status_code == 200
    assert final_app.json()["is_mutually_approved"] is True
    assert final_app.json()["approvals"] == ["founder", "investor"]

    # 13. Verify data persistence and synchronization across BOTH dashboards
    f_dash_final = fc.get(f"{API}/dashboards/founder").json()
    i_dash_final = ic.get(f"{API}/dashboards/investor").json()
    assert any(c["id"] == contract_id for c in f_dash_final["contracts"])
    assert any(c["contract_id"] == contract_id for c in i_dash_final["pending_contracts"])
    assert Contract.objects.get(pk=contract_id).version == 2
    assert ContractVersion.objects.filter(contract_id=contract_id).count() == 2
