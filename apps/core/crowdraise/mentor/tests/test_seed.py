# mypy: ignore-errors
# ruff: noqa: S101
"""The curated knowledge base (MENT-T23..T27)."""

import io
import shutil
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command

from crowdraise.advisory import rag
from crowdraise.mentor import kb
from crowdraise.mentor.models import KnowledgeDoc
from crowdraise.platform.providers import ProviderError

from .helpers import KB

pytestmark = pytest.mark.django_db
SEEDS = Path(django_settings.KB_SEED_DIR)
END = "General information for founders, not legal, tax or investment advice."


@pytest.fixture(autouse=True)
def _worker_runs_while_the_command_waits(worker, monkeypatch):
    monkeypatch.setattr(kb.time, "sleep", lambda seconds: worker.run())


def seed(**options):
    out = io.StringIO()
    call_command("seed_kb", stdout=out, **options)
    return out.getvalue().strip().splitlines()


def test_ment_t23_seed_kb(ai):
    lines = seed()
    assert lines[-1] == "13 created" and len(lines) == 14
    rows = list(KnowledgeDoc.objects.all())
    assert len(rows) == 13 and len(ai.chunks) == 13
    for row in rows:
        assert row.status == "indexed" and row.curated and row.chunk_count > 0
        assert row.document is None and row.created_by is None


def test_ment_t24_seed_file_rules():
    seeds = kb.read_seeds(SEEDS)  # checks the front matter, the topic and the minimum length
    assert len(seeds) == 13
    assert {s.topic for s in seeds} == {"fundraising", "pmf", "gtm", "legal_us", "financial_modelling"}
    for one in seeds:
        assert len(one.body) >= 1500 and one.body.endswith(END), one.key
        assert 350 <= len(one.body.split()) <= 600, one.key
    legal = " ".join(s.body for s in seeds if s.topic == "legal_us")
    for word in ("Delaware", "SAFE", "Regulation D", "Form D", "83(b)"):
        assert word in legal


def test_ment_t25_reseeding(ai, tmp_path, admin_client):
    shutil.copytree(SEEDS, tmp_path / "kb")
    folder = tmp_path / "kb"
    seed(dir=str(folder))
    assert seed(dir=str(folder))[-1] == "13 unchanged"

    changed = folder / "01-fundraising-stages-and-process.md"
    changed.write_text(changed.read_text(encoding="utf-8").replace("Closing", "Finishing"), encoding="utf-8")
    assert seed(dir=str(folder))[-1] == "1 updated, 12 unchanged"
    row = KnowledgeDoc.objects.get(seed_key=changed.name)
    assert "Finishing" in ai.chunks[("kb_global", f"kb_doc:{row.pk}")] and len(ai.chunks) == 13

    gone = admin_client.delete(f"{KB}/{row.pk}", {"reason": "Not needed"}, format="json")
    assert gone.status_code == 204 and len(ai.chunks) == 12
    lines = seed(dir=str(folder))
    assert lines[0] == f"{changed.name}: skipped (removed)" and len(ai.chunks) == 12
    seed(dir=str(folder), restore=True)
    row.refresh_from_db()
    assert row.deleted_at is None and row.status == "indexed" and len(ai.chunks) == 13

    calls = len(ai.payloads("/v1/rag/index"))
    assert seed(dir=str(folder), force=True)[-1] == "13 updated"
    assert len(ai.payloads("/v1/rag/index")) == calls + 13 and KnowledgeDoc.objects.count() == 13


def test_ment_t26_bad_files_create_nothing(tmp_path):
    long = "word " * 400
    (tmp_path / "a.md").write_text(f"---\ntitle: One\nsource: s\n---\n{long}", encoding="utf-8")
    (tmp_path / "b.md").write_text(f"---\ntitle: Two\ntopic: pmf\nsource: s\n---\n{'x' * 100}", encoding="utf-8")
    (tmp_path / "c.md").write_text(f"---\ntitle: Three\ntopic: pmf\nsource: s\n---\n{long}", encoding="utf-8")
    with pytest.raises(CommandError) as error:
        seed(dir=str(tmp_path))
    assert "a.md" in str(error.value) and "b.md" in str(error.value) and "c.md" not in str(error.value)
    assert not KnowledgeDoc.objects.exists()
    with pytest.raises(CommandError):
        seed(dir=str(tmp_path / "missing"))


def test_ment_t26_a_failed_document_fails_the_command(ai):
    ai.client.script("/v1/rag/delete", ProviderError("down"))
    KnowledgeDoc.objects.create(title="old", source="s", topic="pmf", seed_key="05-customer-discovery-interviews.md")
    with pytest.raises(CommandError, match="1 documents could not be indexed"):
        seed()


def test_ment_t27_platform_seeder(worker, settings):
    settings.ALLOW_SEED = True
    for _ in range(2):
        call_command("seed", profile="test", only="mentor.kb", stdout=io.StringIO())
        worker.run()
        assert KnowledgeDoc.objects.filter(status="indexed").count() == 13
    assert KnowledgeDoc.objects.count() == 13


def test_ment_t27_reindex_lister(worker):
    seed()
    sources = rag.kb_sources()
    assert len(sources) == 13 and all(s["source_type"] == "kb_doc" and s["startup"] is None for s in sources)
