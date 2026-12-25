# mypy: ignore-errors
import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _pitch_clean(settings) -> None:  # type: ignore[misc,no-untyped-def]
    settings.PITCH_DEMO_FAKE_COMPLETE = False
    cache.clear()  # turn locks and throttles
