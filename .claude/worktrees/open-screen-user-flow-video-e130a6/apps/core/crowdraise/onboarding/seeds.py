"""Demo data (ONBD-F01, ONBD-F02): complete profiles and finished wizard steps for the active demo users, basics only
for the pending one. Written straight to the tables, so seeding emits no events. Idempotent."""

from typing import Any

from django.utils import timezone

from crowdraise.accounts.models import Role
from crowdraise.onboarding import completeness, wizard
from crowdraise.onboarding.models import (
    EngineerProfile,
    FounderProfile,
    InvestorProfile,
    OnboardingState,
    PersonalDetails,
)
from crowdraise.platform import seed

ACTIVE = ("founder1", "founder2", "investor1", "investor2", "engineer1")
BASICS = {"state": "CA", "phone": "+14155550100", "date_of_birth": "1990-01-15"}


def _founder(user: object) -> dict[str, Any]:
    return {
        "headline": "Building tools for small teams",
        "background": "Ten years of product and engineering work; two earlier ventures.",
        "skills": ["product", "go-to-market", "python"],
        "education": [{"institution": "State University", "degree": "BSc Computer Science", "year": 2012}],
        "startup_history": [{"name": "SideQuest Labs", "role": "Co-founder", "years": 2.5, "outcome": "acquired"}],
        "links": {"linkedin": "https://www.linkedin.com/in/demo-founder"},
    }


def seed_profiles(ctx: seed.SeedContext) -> None:
    for handle in ACTIVE:
        user = ctx.ref(f"platform.users.{handle}")
        user.country = "US"
        user.save(update_fields=["country", "updated_at"])
        _, created = PersonalDetails.objects.update_or_create(user=user, defaults=BASICS)
        ctx.counted(created)
        if user.role == Role.FOUNDER:
            model: Any = FounderProfile
            values: dict[str, Any] = _founder(user)
        elif user.role == Role.INVESTOR:
            model, values = (
                InvestorProfile,
                {
                    "background": "Former operator; angel investing since 2016.",
                    "investor_type": "angel",
                    "industries": ["fintech", "saas"],
                    "stages": ["mvp", "early_revenue"],
                    "ticket_min_minor": 2_500_000,
                    "ticket_max_minor": 25_000_000,
                    "currency": "USD",
                    "risk_appetite": "medium",
                    "portfolio_history": [{"company": "Example Payments", "year": 2020}],
                },
            )
        else:
            model, values = (
                EngineerProfile,
                {
                    "headline": "Backend engineer",
                    "background": "Eight years building APIs and data pipelines.",
                    "skills": ["python", "postgres", "aws"],
                    "links": {"github": "https://github.com/demo-engineer"},
                },
            )
        row, created = model.objects.get_or_create(user=user)
        ctx.counted(created)
        for name, value in values.items():
            setattr(row, name, value)
        flat = {
            "full_name": user.full_name,
            "country": user.country,
            **BASICS,
            **{k: getattr(row, k) for k in values},
        }
        row.completeness_pct, _ = completeness.compute(str(user.role), flat)
        row.completed_at = row.completed_at or timezone.now()
        row.save()
    pending = ctx.ref("platform.users.pending")
    pending.country = "US"
    pending.save(update_fields=["country", "updated_at"])
    _, created = PersonalDetails.objects.update_or_create(user=pending, defaults=BASICS)
    ctx.counted(created)
    InvestorProfile.objects.get_or_create(user=pending)


def seed_state(ctx: seed.SeedContext) -> None:
    now = timezone.now().isoformat()
    for handle in ACTIVE:
        user = ctx.ref(f"platform.users.{handle}")
        done = [{"key": k, "status": "completed", "updated_at": now} for k in wizard.steps_for(str(user.role))]
        _, created = OnboardingState.objects.update_or_create(
            user=user, defaults={"role": user.role, "steps": done, "current_step": "", "completed_at": timezone.now()}
        )
        ctx.counted(created)
    pending = ctx.ref("platform.users.pending")
    steps: list[dict[str, Any]] = [
        {"key": k, "status": "pending", "updated_at": None} for k in wizard.steps_for(str(pending.role))
    ]
    steps[0] = {"key": "basics", "status": "completed", "updated_at": now}
    row, created = OnboardingState.objects.get_or_create(
        user=pending, defaults={"role": pending.role, "steps": steps, "current_step": str(steps[1]["key"])}
    )
    ctx.counted(created)


seed.register("onboarding.profiles", seed_profiles, depends=["platform.users"], profiles={"demo", "test"})
seed.register("onboarding.state", seed_state, depends=["onboarding.profiles"], profiles={"demo", "test"})


def seed_verifications(ctx: seed.SeedContext) -> None:
    """One approved case per active demo user. Demo cases have no images (`documents` stays empty)."""
    from crowdraise.onboarding.models import VerificationCase

    now = timezone.now()
    for handle in ACTIVE:
        user = ctx.ref(f"platform.users.{handle}")
        _, created = VerificationCase.objects.get_or_create(
            user=user,
            attempt=1,
            defaults={
                "status": "approved",
                "id_document_type": "drivers_licence",
                "check_mode": "non_ai",
                "decided_at": now,
                "queued_at": now,
            },
        )
        ctx.counted(created)


seed.register("onboarding.verifications", seed_verifications, depends=["onboarding.state"], profiles={"demo", "test"})


def seed_accreditation(ctx: seed.SeedContext) -> None:
    """investor1 is verified for 60 more days; investor2 has an expired check (to try the renewal banners)."""
    from datetime import timedelta

    from crowdraise.onboarding.models import AccreditationCheck

    now = timezone.now()
    for handle, status, expires in (
        ("investor1", "verified", now + timedelta(days=60)),
        ("investor2", "expired", now - timedelta(days=5)),
    ):
        _, created = AccreditationCheck.objects.get_or_create(
            provider="fake",
            provider_ref=f"fake_seed_{handle}",
            defaults={
                "investor": ctx.ref(f"platform.users.{handle}"),
                "method": "income",
                "status": status,
                "started_at": now - timedelta(days=30),
                "verified_at": now - timedelta(days=30),
                "expires_at": expires,
            },
        )
        ctx.counted(created)


seed.register(
    "onboarding.accreditation", seed_accreditation, depends=["onboarding.profiles"], profiles={"demo", "test"}
)
