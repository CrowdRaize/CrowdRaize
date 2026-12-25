import base64
import importlib.util
import json
from pathlib import Path
from typing import Any

import jwt
import pytest
import structlog
import time_machine
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app import service_jwt
from app.config import Settings
from app.logging import redact
from app.main import create_app
from tests.conftest import K1, K2, RID, bearer, make_settings

NOW = "2026-03-01 10:00:00+00:00"
SUB = "9c1e0000-0000-4000-8000-000000000001"


def hand_made(claims: dict[str, Any], key: str = K1, kid: str = "k1", alg: str = "HS256") -> str:
    return jwt.encode(claims, base64.b64decode(key), algorithm=alg, headers={"kid": kid})


def base_claims(**over: Any) -> dict[str, Any]:
    import time

    now = int(time.time())
    claims = {"iss": "core", "aud": "ai", "sub": SUB, "iat": now, "exp": now + 120, "jti": "j1", "rid": RID}
    claims.update(over)
    return {k: v for k, v in claims.items() if v is not None}


def test_plat_f13_t01_round_trip(client: TestClient) -> None:
    token = service_jwt.mint("core", "ai", SUB, RID, task="demo")
    claims = service_jwt.verify(token, "ai", {"core"})
    assert (claims.iss, claims.aud, claims.sub, claims.rid, claims.task, claims.kid) == (
        "core",
        "ai",
        SUB,
        RID,
        "demo",
        "k1",
    )
    assert claims.exp - claims.iat == 120 and len(claims.jti) == 36
    header = jwt.get_unverified_header(token)
    assert header == {"alg": "HS256", "typ": "JWT", "kid": "k1"}


def test_plat_f13_t02_wrong_audience(client: TestClient) -> None:
    token = service_jwt.mint("core", "core", SUB, RID)
    response = client.get("/v1/whoami", headers=bearer(token))
    assert response.status_code == 401 and response.json()["error"]["code"] == "unauthenticated"


def test_plat_f13_t03_wrong_issuer(client: TestClient) -> None:
    response = client.get("/v1/whoami", headers=bearer(service_jwt.mint("realtime", "ai", SUB, RID)))
    assert response.status_code == 401


def test_plat_f13_t04_expired(client: TestClient) -> None:
    with time_machine.travel(NOW, tick=False) as traveller:
        token = service_jwt.mint("core", "ai", SUB, RID, ttl=120)
        assert client.get("/v1/whoami", headers=bearer(token)).status_code == 200
        traveller.shift(129)  # 9 s past exp: still inside the 10 s leeway
        assert client.get("/v1/whoami", headers=bearer(token)).status_code == 200
        traveller.shift(5)
        assert client.get("/v1/whoami", headers=bearer(token)).status_code == 401


def test_plat_f13_t04b_issued_400s_ago(client: TestClient) -> None:
    import time

    token = hand_made(base_claims(iat=int(time.time()) - 400, exp=int(time.time()) - 280))
    assert client.get("/v1/whoami", headers=bearer(token)).status_code == 401


def test_plat_f13_t05_ttl_too_long(client: TestClient) -> None:
    import time

    now = int(time.time())
    assert client.get("/v1/whoami", headers=bearer(hand_made(base_claims(exp=now + 600)))).status_code == 401
    assert client.get("/v1/whoami", headers=bearer(hand_made(base_claims(exp=now + 300)))).status_code == 200
    with pytest.raises(ValueError):
        service_jwt.mint("core", "ai", SUB, RID, ttl=301)


def test_plat_f13_t06_unknown_kid(client: TestClient) -> None:
    assert client.get("/v1/whoami", headers=bearer(hand_made(base_claims(), kid="zz"))).status_code == 401


def test_plat_f13_t07_tampered_signature(client: TestClient, token: str) -> None:
    head, payload, sig = token.split(".")
    tampered = f"{head}.{payload}.{sig[:-2]}{'A' if sig[-2] != 'A' else 'B'}{sig[-1]}"
    assert client.get("/v1/whoami", headers=bearer(tampered)).status_code == 401
    forged = hand_made(base_claims(), key=K2)  # signed with a different secret under kid k1
    assert client.get("/v1/whoami", headers=bearer(forged)).status_code == 401


@pytest.mark.filterwarnings("ignore::jwt.warnings.InsecureKeyLengthWarning")
def test_plat_f13_t07b_none_and_wrong_algorithm(client: TestClient) -> None:
    unsigned = jwt.encode(base_claims(), None, algorithm="none", headers={"kid": "k1"})
    assert client.get("/v1/whoami", headers=bearer(unsigned)).status_code == 401
    hs512 = hand_made(base_claims(), alg="HS512")
    assert client.get("/v1/whoami", headers=bearer(hs512)).status_code == 401


@pytest.mark.parametrize("missing", ["iss", "aud", "sub", "iat", "exp", "jti", "rid"])
def test_plat_f13_t07c_missing_claims(client: TestClient, missing: str) -> None:
    claims = base_claims()
    del claims[missing]
    assert client.get("/v1/whoami", headers=bearer(hand_made(claims))).status_code == 401


def test_plat_f13_t08_key_rotation_overlap() -> None:
    service_jwt.configure(json.dumps({"k1": K1}), "k1")
    old = service_jwt.mint("core", "ai", SUB, RID)
    service_jwt.configure(json.dumps({"k1": K1, "k2": K2}), "k2")
    new = service_jwt.mint("core", "ai", SUB, RID)
    assert jwt.get_unverified_header(new)["kid"] == "k2"
    assert service_jwt.verify(old, "ai", {"core"}).kid == "k1"  # overlap: both verify
    assert service_jwt.verify(new, "ai", {"core"}).kid == "k2"
    service_jwt.configure(json.dumps({"k2": K2}), "k2")  # k1 removed
    with pytest.raises(service_jwt.InvalidServiceToken):
        service_jwt.verify(old, "ai", {"core"})


def test_plat_f13_t09_missing_token(client: TestClient) -> None:
    response = client.get("/v1/whoami")
    body = response.json()["error"]
    assert response.status_code == 401 and body["code"] == "unauthenticated"
    assert body["request_id"] and response.headers["X-Request-ID"] == body["request_id"]
    assert client.get("/v1/whoami", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/v1/whoami", headers=bearer("not.a.jwt")).status_code == 401


def test_plat_f13_t10_whoami(client: TestClient, token: str) -> None:
    response = client.get("/v1/whoami", headers=bearer(token))
    assert response.status_code == 200
    assert response.json() == {"iss": "core", "sub": SUB, "rid": RID, "task": "demo"}
    assert response.headers["X-Request-ID"] == RID  # no header sent: the rid claim is adopted
    own = client.get("/v1/whoami", headers={**bearer(token), "X-Request-ID": "caller-req-0001"})
    assert own.headers["X-Request-ID"] == "caller-req-0001"


def test_plat_f13_t10b_health(client: TestClient) -> None:
    assert client.get("/health/ready").json() == {"status": "ok", "checks": {"config": "ok", "embeddings": "fake"}}
    assert client.get("/health/live").json() == {"status": "ok"}


def test_plat_f13_t10c_request_context(token: str) -> None:
    client = TestClient(create_app(make_settings(budget=5000)))
    default = client.post("/v1/context", json={}, headers=bearer(token)).json()
    assert default == {"user_id": SUB, "request_id": RID, "task": "demo", "token_budget": 5000}
    custom = client.post("/v1/context", json={"token_budget": 123}, headers=bearer(token)).json()
    assert custom["token_budget"] == 123
    system = service_jwt.mint("core", "ai", "system", RID)
    assert client.post("/v1/context", json={"token_budget": "x"}, headers=bearer(system)).json()["user_id"] is None


def test_plat_f13_t11_validation_error() -> None:
    app = create_app(make_settings())

    class Body(BaseModel):
        amount: int

    @app.post("/test/validate")
    def validate(body: Body) -> dict[str, int]:
        return {"amount": body.amount}

    response = TestClient(app).post("/test/validate", json={"amount": "abc"})
    error = response.json()["error"]
    assert response.status_code == 400 and error["code"] == "validation_error"
    assert "amount" in error["details"]["fields"] and error["request_id"]


def test_plat_f13_t12_unhandled_error() -> None:
    app = create_app(make_settings())

    @app.get("/test/boom")
    def boom() -> None:
        raise RuntimeError("secret internal detail")

    response = TestClient(app, raise_server_exceptions=False).get("/test/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret internal detail" not in response.text and "Traceback" not in response.text
    assert response.headers["X-Request-ID"] == response.json()["error"]["request_id"]


def test_plat_f13_t12b_unknown_route(client: TestClient) -> None:
    response = client.get("/nope")
    assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


def test_plat_f13_t18_no_database_in_ai_service() -> None:
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text()
    assert not any(name in pyproject for name in ("psycopg", "django", "sqlalchemy", "asyncpg"))
    for name in ("psycopg", "psycopg2", "django"):
        assert importlib.util.find_spec(name) is None, f"{name} must not be installable in the AI env"
    assert not any(field.startswith(("database", "db_")) for field in Settings.model_fields)


def test_plat_f13_t19_redaction_in_logs(capsys: pytest.CaptureFixture[str]) -> None:
    create_app(make_settings())
    structlog.get_logger("test").info("x", token="x", nested={"Authorization": "Bearer y", "ok": 1})
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["token"] == "[REDACTED]" and line["nested"] == {"Authorization": "[REDACTED]", "ok": 1}
    assert line["service"] == "ai"
    assert redact({"password": "p", "list": [{"secret": 1}]}) == {
        "password": "[REDACTED]",
        "list": [{"secret": "[REDACTED]"}],
    }


@pytest.mark.parametrize(
    ("raw", "kid"),
    [
        ("not json", "k1"),
        ("[]", "k1"),
        ("{}", "k1"),
        (json.dumps({"K1!": K1}), "K1!"),
        (json.dumps({"k1": "###"}), "k1"),
        (json.dumps({"k1": base64.b64encode(b"short").decode()}), "k1"),
        (json.dumps({"k1": K1}), "zz"),
    ],
)
def test_plat_f13_t20_bad_key_config_stops_startup(raw: str, kid: str) -> None:
    with pytest.raises(service_jwt.ServiceJWTConfigError) as excinfo:
        create_app(Settings(service_jwt_keys=raw, service_jwt_active_kid=kid))
    assert K1 not in str(excinfo.value)


def test_plat_f13_t21_copies_are_identical() -> None:
    ai_copy = Path(service_jwt.__file__).read_text()
    core_copy = Path(__file__).resolve().parents[2] / "core" / "crowdraise" / "platform" / "service_jwt.py"
    assert core_copy.read_text() == ai_copy


def test_plat_f13_t22_fixed_vector() -> None:
    """The same vector is asserted in Core's tests: a token minted at a fixed time with a fixed key and jti."""
    from unittest.mock import patch

    service_jwt.configure(json.dumps({"k1": K1}), "k1")
    with time_machine.travel(NOW, tick=False), patch("uuid.uuid4", return_value="00000000-0000-4000-8000-000000000000"):
        token = service_jwt.mint("core", "ai", "system", "vector-rid-1", task="t", ttl=60)
    assert token == VECTOR


VECTOR = (
    "eyJhbGciOiJIUzI1NiIsImtpZCI6ImsxIiwidHlwIjoiSldUIn0.eyJpc3MiOiJjb3JlIiwiYXVkIjoiYWkiLCJzdWIiOiJzeXN0"
    "ZW0iLCJpYXQiOjE3NzIzNTkyMDAsImV4cCI6MTc3MjM1OTI2MCwianRpIjoiMDAwMDAwMDAtMDAwMC00MDAwLTgwMDAtMDAwMDAw"
    "MDAwMDAwIiwicmlkIjoidmVjdG9yLXJpZC0xIiwidGFzayI6InQifQ.9WWlMKaC8kFY_jObP8AwP_LSkeMoaGJwPoCkSwzlSDg"
)
