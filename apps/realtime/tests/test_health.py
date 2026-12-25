from fastapi.testclient import TestClient

from tests.conftest import make_app


def test_plat_f03_health_live() -> None:
    """PLAT-F03: the app answers /health/live, which the image HEALTHCHECK and smoke test call."""
    response = TestClient(make_app()[0]).get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
