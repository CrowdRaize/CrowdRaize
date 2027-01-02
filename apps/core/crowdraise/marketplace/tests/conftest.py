from typing import Any

import pytest

from crowdraise.funding.tests.support import dcc, fund_env  # noqa: F401 - shared payment fixtures


@pytest.fixture
def charging(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Turn charging on; `charging(False)` switches it back during a test."""
    from crowdraise.platform import settings, settings_service

    real, state = settings_service.get, {"on": True}

    def get(key: str) -> Any:
        return state["on"] if key == "CHARGING_ENABLED" else real(key)

    for module in (settings, settings_service):  # modules read it through either one
        monkeypatch.setattr(module, "get", get)
    return lambda on: state.update(on=on)
