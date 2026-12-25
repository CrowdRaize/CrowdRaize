"""Shared factories for MATCH tests."""

from __future__ import annotations

import itertools
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.onboarding.models import InvestorProfile
from crowdraise.startups.models import ModerationState, Startup, StartupStatus

_seq = itertools.count(1)
_base_time = timezone.now()


def make_user(role: str = Role.INVESTOR, *, status: str = UserStatus.ACTIVE, email: str | None = None) -> User:
    n = next(_seq)
    return User.objects.create_user(
        email=email or f"match_{role}_{n}_{uuid.uuid4().hex[:6]}@example.com",
        password="test-password-123",
        role=role,
        status=status,
        full_name=f"Match {role.title()} {n}",
    )


def make_investor(prefs: dict[str, Any] | None = None, *, status: str = UserStatus.ACTIVE) -> User:
    user = make_user(Role.INVESTOR, status=status)
    if prefs is None:
        InvestorProfile.objects.get_or_create(user=user)
        return user
    defaults = {
        "industries": ["fintech", "saas"],
        "stages": ["mvp", "early_revenue"],
        "ticket_min_minor": 2_500_000,
        "ticket_max_minor": 25_000_000,
        "currency": "USD",
        "risk_appetite": "medium",
        "completeness_pct": 85,
    }
    defaults.update(prefs)
    InvestorProfile.objects.update_or_create(user=user, defaults=defaults)
    return user


def make_startup(owner: User | None = None, **kwargs: Any) -> Startup:
    n = next(_seq)
    if owner is None:
        owner = make_user(Role.FOUNDER)
    status = kwargs.pop("status", StartupStatus.PUBLISHED)
    published_at = kwargs.pop(
        "published_at",
        _base_time + timedelta(seconds=n) if status == StartupStatus.PUBLISHED else None,
    )
    defaults: dict[str, Any] = {
        "owner": owner,
        "name": kwargs.pop("name", f"Startup {n}"),
        "slug": kwargs.pop("slug", f"startup-{n}-{uuid.uuid4().hex[:6]}"),
        "tagline": kwargs.pop("tagline", "Modern software infrastructure"),
        "industry": kwargs.pop("industry", "fintech"),
        "stage": kwargs.pop("stage", "mvp"),
        "status": status,
        "funding_ask_minor": kwargs.pop("funding_ask_minor", 10_000_000),
        "currency": kwargs.pop("currency", "USD"),
        "equity_offered_pct": kwargs.pop("equity_offered_pct", Decimal("10.00")),
        "live_demo_url": kwargs.pop("live_demo_url", None),
        "moderation_state": kwargs.pop("moderation_state", ModerationState.VISIBLE),
        "published_at": published_at,
    }
    defaults.update(kwargs)
    return Startup.objects.create(**defaults)
