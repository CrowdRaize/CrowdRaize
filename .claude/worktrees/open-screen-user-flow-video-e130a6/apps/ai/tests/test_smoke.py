import importlib


def test_plat_f01_t03_package_imports() -> None:
    """PLAT-F01 T03: the app package imports, proving the toolchain works."""
    module = importlib.import_module("app")
    assert module.__name__ == "app"
