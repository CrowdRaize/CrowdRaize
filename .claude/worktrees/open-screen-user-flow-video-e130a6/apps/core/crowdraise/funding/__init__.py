"""Contract funding (FUND-F03..F09): `from crowdraise.funding import held; held.require(contract)`.

Import-safe before apps are ready.
"""

import importlib
from typing import Any

__all__ = ["held"]


def __getattr__(name: str) -> Any:
    if name == "held":
        # import_module, not `from crowdraise.funding import held`: that form calls this hook again first.
        return importlib.import_module("crowdraise.funding.held")
    raise AttributeError(name)
