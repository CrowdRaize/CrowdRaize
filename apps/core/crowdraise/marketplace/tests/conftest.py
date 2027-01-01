from typing import Any

import pytest

from crowdraise.funding.tests.support import dcc, fund_env  # noqa: F401 - shared payment fixtures


@pytest.fixture
def charging(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Turn charging on; `charging(False)` switches it back during a test."""
    from crowdraise.platform import settings_service

    real, state = settings_service.get, {"on": True}
    monkeypatch.setattr(
        settings_service, "get", lambda key, *a, **k: state["on"] if key == "CHARGING_ENABLED" else real(key, *a, **k)
    )
    return lambda on: state.update(on=on)
