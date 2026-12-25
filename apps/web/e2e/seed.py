"""Read on stdin by manage.py shell in the local development container only."""
import json
import secrets
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from crowdraise.accounts.models import Role, User, UserStatus
from crowdraise.onboarding.models import FounderProfile, InvestorProfile

run = uuid4().hex[:8]
password = secrets.token_urlsafe(24)
with transaction.atomic():
    actors = {}
    for role, name in [(Role.FOUNDER, "Ada Lane"), (Role.INVESTOR, "Eli Reed")]:
        user = User.objects.create(email=f"{role}.{run}@example.test", role=role, full_name=name,
                                   country="US", status=UserStatus.ACTIVE, email_verified_at=timezone.now())
        user.set_password(password)
        user.save(update_fields=["password"])
        actors[role] = user
    founder = actors[Role.FOUNDER]
    FounderProfile.objects.create(user=founder, headline="Clean energy finance", skills=["Treasury"])
    InvestorProfile.objects.create(user=actors[Role.INVESTOR], industries=["fintech"], stages=["mvp"])
print(json.dumps(dict(name=f"SolarLedger {run}", password=password,
                      founder=founder.email, investor=actors[Role.INVESTOR].email)))
