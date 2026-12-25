from fastapi.testclient import TestClient


def test_plat_f03_health_live(client: TestClient) -> None:
    """PLAT-F03: the app answers /health/live, which the image HEALTHCHECK and smoke test call (no auth)."""
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
