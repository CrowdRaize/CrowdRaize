from typing import Any

import pytest

from crowdraise.funding.tests.support import admin, dcc, fund_env, stranger  # noqa: F401 - fixtures


@pytest.fixture(autouse=True)
def _fund(fund_env: Any) -> None:  # noqa: F811 - the imported fixture
    """Every FUND test runs with eager tasks and the fake processor, and ends balanced (README §1)."""
