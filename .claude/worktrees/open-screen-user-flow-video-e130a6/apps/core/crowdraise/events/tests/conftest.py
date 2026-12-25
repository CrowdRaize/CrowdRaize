import copy
from collections.abc import Iterator

import pytest

from crowdraise.events import registry


@pytest.fixture(autouse=True)
def isolated_registry() -> Iterator[None]:
    """Handlers registered by a test disappear after it; handlers from real apps stay."""
    saved = copy.copy({k: list(v) for k, v in registry._handlers.items()})
    yield
    registry._handlers.clear()
    registry._handlers.update(saved)
