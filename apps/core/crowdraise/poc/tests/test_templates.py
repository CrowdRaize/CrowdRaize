# mypy: ignore-errors
# ruff: noqa: E501, S101
"""POC-F02 templates and gold/candidate examples tests (POC-T10 through POC-T13)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from crowdraise.poc import examples, templates
from crowdraise.poc.models import PocTemplate, TemplateKey
from crowdraise.poc.spec import validate


@pytest.mark.django_db
def test_poc_t10_seed_templates_idempotent_and_version_bump(tmp_path: Path) -> None:
    created, changed = templates.seed_templates()
    assert created == 10
    assert changed == 0
    assert PocTemplate.objects.filter(active=True).count() == 10

    # Second run creates/changes nothing
    created2, changed2 = templates.seed_templates()
    assert created2 == 0
    assert changed2 == 0

    # Bump version of one template in a temporary directory
    src_dir = Path(templates.__file__).resolve().parent / "templates"
    for f in src_dir.glob("*.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        if data["key"] == "booking":
            data["version"] = 2
        (tmp_path / f.name).write_text(json.dumps(data), encoding="utf-8")

    c_bump, ch_bump = templates.seed_templates(tmp_path)
    assert c_bump == 1
    assert ch_bump == 1
    assert PocTemplate.objects.get(key="booking", version=1).active is False
    assert PocTemplate.objects.get(key="booking", version=2).active is True
    assert templates.get("booking").version == 2


@pytest.mark.django_db
def test_poc_t11_all_default_specs_and_25_examples_valid_and_complete(seeded_templates: int) -> None:
    assert seeded_templates == 10
    all_templates = list(PocTemplate.objects.filter(active=True))
    assert len(all_templates) == 10

    total_examples = 0
    for tpl in all_templates:
        spec = tpl.default_spec
        assert validate(spec) == [], f"Template {tpl.key} default_spec invalid"
        assert len(spec["pages"]) >= 3
        assert len(spec["entities"]) >= 1
        assert any(len(spec["sample_data"].get(e["key"], [])) >= 1 for e in spec["entities"])
        assert len(spec["flows"]) >= 1

        cands = examples.load(tpl.key, status="candidate")
        total_examples += len(cands)
        for idx, ex in enumerate(cands):
            assert validate(ex) == [], f"Example {tpl.key}[{idx}] invalid"
            for ent_key, min_count in tpl.min_records.items():
                assert len(ex["sample_data"].get(ent_key, [])) >= min_count

    assert total_examples == 25


def test_poc_t12_templates_pick_keyword_table_and_fallback() -> None:
    assert templates.pick({"identity": {"industry": "Fintech"}}) == TemplateKey.FINTECH_WALLET
    assert templates.pick({"identity": {"industry": "Online appointment booking"}}) == TemplateKey.BOOKING
    assert (
        templates.pick({"identity": {"industry": "Healthcare clinic telemedicine"}})
        == TemplateKey.HEALTHTECH_APPOINTMENT
    )
    assert templates.pick({"identity": {"industry": "EdTech online course platform"}}) == TemplateKey.EDTECH_COURSE
    assert (
        templates.pick({"identity": {"industry": "Supply chain logistics freight tracking"}})
        == TemplateKey.LOGISTICS_TRACKING
    )
    assert (
        templates.pick({"identity": {"industry": "Retail storefront"}, "revenue_model": "ecommerce"})
        == TemplateKey.ECOMMERCE
    )
    assert templates.pick({"identity": {"industry": "Social network community forum"}}) == TemplateKey.COMMUNITY
    assert templates.pick({"identity": {"industry": "B2B SaaS analytics dashboard"}}) == TemplateKey.SAAS_DASHBOARD
    assert (
        templates.pick({"identity": {"industry": "Home services"}, "revenue_model": "commission on listings"})
        == TemplateKey.MARKETPLACE
    )
    assert templates.pick({"identity": {"industry": "Agriculture"}}) == TemplateKey.GENERIC
    # The industry word alone must not outvote a solution that is clearly an inventory SaaS.
    assert (
        templates.pick(
            {
                "identity": {"industry": "healthtech"},
                "solution": {"description": "Tracks expiry dates of pharmacy inventory and alerts staff."},
                "revenue_model": {"streams": [{"name": "SaaS subscription per store"}]},
            }
        )
        == TemplateKey.SAAS_DASHBOARD
    )
    assert templates.pick(None) == TemplateKey.GENERIC


def test_poc_t13_examples_load_gold_vs_candidate_and_counts(tmp_path: Path) -> None:
    expected_counts = {
        "marketplace": 3,
        "saas_dashboard": 3,
        "ecommerce": 3,
        "booking": 3,
        "fintech_wallet": 3,
        "community": 2,
        "edtech_course": 2,
        "healthtech_appointment": 2,
        "logistics_tracking": 2,
        "generic": 2,
    }
    for key, count in expected_counts.items():
        assert examples.load(key) == []  # none gold by default
        assert len(examples.load(key, status="candidate")) == count

    # Promote one entry to gold in a temp index
    entries = copy.deepcopy(examples.load_index())
    promoted = False
    for entry in entries:
        if entry["template"] == "booking":
            entry["status"] = "gold"
            promoted = True
            break
    assert promoted
    temp_index = tmp_path / "index.json"
    temp_index.write_text(json.dumps(entries), encoding="utf-8")

    gold_specs = examples.load("booking", status="gold", index_path=temp_index, examples_dir=examples.EXAMPLES_DIR)
    assert len(gold_specs) == 1
    assert validate(gold_specs[0]) == []
