import importlib


def test_plat_f01_t03_package_imports() -> None:
    """PLAT-F01 T03: the crowdraise package imports, proving the toolchain works."""
    module = importlib.import_module("crowdraise")
    assert module.__name__ == "crowdraise"
