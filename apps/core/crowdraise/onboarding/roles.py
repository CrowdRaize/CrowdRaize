"""Choosing a role (ONBD-F02): people sign up with no role and answer this first onboarding question instead.

The role decides the wizard steps and which profile they fill in. It is chosen once; changing it later is an admin
matter, because a role carries different permissions and different verification duties."""

from typing import Any

from django.db import transaction

from crowdraise import events
from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.audit import services as audit
from crowdraise.onboarding import wizard
from crowdraise.onboarding.models import OnboardingState
from crowdraise.platform.errors import DomainError

CHOOSABLE = (Role.FOUNDER.value, Role.INVESTOR.value, Role.ENGINEER.value)

QUESTIONS: list[dict[str, Any]] = [
    {
        "key": "intent",
        "question": "What brings you to CrowdRaise?",
        "options": [
            {
                "value": "founder",
                "label": "I'm raising money for my startup",
                "description": "Pitch your startup, get investor-ready documents and receive funding in milestones.",
            },
            {
                "value": "investor",
                "label": "I want to invest in startups",
                "description": "Browse vetted startups, talk to the AI advisor and fund milestone by milestone.",
            },
            {
                "value": "engineer",
                "label": "I build software and want to earn from it",
                "description": "Publish agents and tools on the marketplace and get paid when others use them.",
            },
        ],
    }
]


def options(user: User) -> dict[str, Any]:
    chosen = user.role in CHOOSABLE
    return {"chosen": chosen, "role": user.role if chosen else None, "questions": QUESTIONS}


def choose_role(user: User, role: str) -> wizard.WizardState:
    """Set the account's role once, then start the role's wizard. `409 role_already_chosen` afterwards."""
    if role not in CHOOSABLE:
        raise DomainError(
            "validation_error", "Invalid input.", 400, {"fields": {"role": [f"Choose one of: {', '.join(CHOOSABLE)}."]}}
        )
    if user.role == Role.ADMIN:
        raise DomainError("forbidden_role", "Your account type can't do this.", 403)
    with transaction.atomic():
        locked = User.objects.select_for_update(no_key=True).get(pk=user.pk)
        if locked.role != Role.UNASSIGNED:
            raise DomainError("role_already_chosen", "You have already chosen how you will use CrowdRaise.", 409)
        if locked.status != UserStatus.PENDING_ONBOARDING:
            raise DomainError(
                "onboarding_not_open", "Finish verifying your email first.", 409, {"status": locked.status}
            )
        locked.role = role
        locked.save(update_fields=["role", "updated_at"])
        OnboardingState.objects.update_or_create(
            user=locked,
            defaults={
                "role": role,
                "steps": wizard.fresh_steps(role),
                "current_step": wizard.steps_for(role)[0],
                "completed_at": None,
            },
        )
        audit.record(
            actor=locked, action="onboarding.role_chosen", target_type="user", target_id=locked.pk, data={"role": role}
        )
        events.emit(
            "user.role_chosen",
            {"user_id": str(locked.pk), "role": role},
            dedupe_key=f"user.role_chosen:{locked.pk}",
        )
    user.role = role
    return wizard.state(user)
