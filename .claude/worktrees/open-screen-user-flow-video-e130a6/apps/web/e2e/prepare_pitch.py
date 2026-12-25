import os
from django.db import transaction
from crowdraise.startups.models import Artifact, ProjectContext, PitchSession, Startup, StartupStatus

with transaction.atomic():
    startup = Startup.objects.get(pk=os.environ["DEMO_STARTUP"], owner__email=os.environ["DEMO_FOUNDER"])
    assert startup.owner.email.endswith("@example.test") and startup.name.startswith("SolarLedger ")
    startup.status = StartupStatus.READY
    startup.funding_ask_minor = 5000000
    startup.equity_offered_pct = "10"
    startup.legal_entity_name = "SolarLedger Inc."
    startup.entity_state = "DE"
    startup.ein = "12-3456789"
    startup.save()
    PitchSession.objects.update_or_create(startup=startup, defaults={"progress_pct": 100})
    ProjectContext.objects.create(startup=startup, version=1, content={"identity": {"name": startup.name}})
    for kind in ["feasibility", "deck", "proposal", "summary"]:
        Artifact.objects.create(startup=startup, kind=kind, version=1, context_version=1, status="ready",
                                format="pdf", content=({"overview": {"strengths": ["Focused customer segment"], "concerns": ["Early stage"]},
                                "computed": {"score": 72, "verdict": "viable"}} if kind == "feasibility" else {"text": startup.tagline}))
