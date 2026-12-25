# mypy: ignore-errors
"""Shared pytest fixtures for POC module tests (docs/05-poc/tests/README.md §1)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from django.core.cache import cache

from crowdraise.platform import providers
from crowdraise.poc import generation, reporting, templates
from poc_spec import clear_content_checks

API = "/api/v1"


@pytest.fixture(autouse=True)
def _poc_clean() -> Iterator[None]:
    """Reset cache, content checks, and POC hooks around every test."""
    cache.clear()
    clear_content_checks()
    generation.clear_checkers()
    generation.clear_fit_checkers()
    reporting.register_system_reporter(None)
    yield
    cache.clear()
    clear_content_checks()
    generation.clear_checkers()
    generation.clear_fit_checkers()
    reporting.register_system_reporter(None)


@pytest.fixture
def seeded_templates(db: Any) -> int:
    """Seed the 10 canonical PocTemplate rows."""
    created, _ = templates.seed_templates()
    return created


@pytest.fixture
def fake_llm() -> Any:
    """Return the active FakeAIClient for scripting and call inspection."""
    return providers.get("llm")
