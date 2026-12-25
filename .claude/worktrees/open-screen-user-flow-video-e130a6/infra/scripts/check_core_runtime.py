"""Run through `manage.py shell` in a built Core image to exercise its packaged assets."""

import json
from pathlib import Path

import jsonschema
from django.conf import settings

from crowdraise.startups import pitch_steps
from crowdraise.startups.artifacts import templates

for step in pitch_steps.KEYS:
    errors = pitch_steps.validate(step, pitch_steps.example(step))
    if errors:
        raise RuntimeError(f"Invalid packaged pitch example: {step}: {errors}")

schema = json.loads((Path(settings.SCHEMAS_DIR) / "ai/deal_review_findings.v1.json").read_text())
jsonschema.validate({"findings": []}, schema)
templates.validate_all()
print("Packaged runtime assets: all nine pitch steps, deal-review schema and document templates validated.")
