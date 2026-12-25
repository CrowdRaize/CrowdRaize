"""Build and exercise Core/worker/realtime in a disposable Compose project, with no live providers.

Run: uv run --project apps/core python infra/scripts/smoke_core_docker.py
The generated configuration derives from the real Compose file. Never reads infra/.env; creates and removes
only its own containers, network and volumes. Existing images, application data and credentials are untouched.
"""

import base64
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[2]


def run(args: list[str], *, env: dict[str, str], stdin: str | None = None) -> str:
    # Arguments are built here, not shell commands or input supplied by HTTP clients.
    result = subprocess.run(  # noqa: S603
        args, cwd=ROOT, env=env, input=stdin, capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise RuntimeError(f"{args[0]} exited {result.returncode}:\n{result.stdout[-3000:]}\n{result.stderr[-3000:]}")
    return result.stdout


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        self.token = ""

    def request(self, path: str, body: Any = None, *, method: str = "GET", expected: tuple[int, ...] = (200,)) -> Any:
        headers = {"Content-Type": "application/json", "X-Client": "web"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = Request(  # noqa: S310 - loopback URL from Docker port inspection
            self.base + "/api/v1" + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        try:
            with urlopen(req, timeout=20) as response:  # noqa: S310 - loopback URL from Docker port inspection
                status, content = response.status, response.read()
        except HTTPError as exc:
            status, content = exc.code, exc.read()
        if status not in expected:
            # Do not include response bodies: login responses can contain tokens.
            raise RuntimeError(f"{method} {path}: expected {expected}, received {status}")
        return json.loads(content) if content else None

    def login(self, email: str, password: str) -> None:
        body = self.request("/auth/login", {"email": email, "password": password}, method="POST")
        self.token = body["access_token"]


def exercise(core: str, gateway: str, password: str, compose: list[str], env: dict[str, str]) -> None:
    founder, investor, outsider = Client(core), Client(core), Client(core)
    for client, account in ((founder, "founder1"), (investor, "investor1"), (outsider, "founder2")):
        client.login(f"{account}@demo.crowdraise.app", password)
    modes = founder.request("/config")["provider_modes"]
    require(all(mode == "fake" for mode in modes.values()), "Smoke project must use only fake providers")

    site = founder.request(
        "/startups",
        {"name": "Container smoke pitch", "industry": "fintech", "stage": "mvp"},
        method="POST",
        expected=(201,),
    )
    sid = site["id"]
    for _ in range(9):
        founder.request(f"/startups/{sid}/pitch", {"message": "Synthetic local demo answer."}, method="POST")
    pitch = founder.request(f"/startups/{sid}/pitch")
    require(pitch["progress_pct"] == 100 and bool(pitch["completed_at"]), "Nine-step pitch did not complete")
    print("PASS: new startup and all nine pitch steps through the Docker API", flush=True)

    # This is a separate published fixture, not a bypass of the pitch/document publication workflow under test.
    fixture = """
from django.utils import timezone
from crowdraise.accounts.models import User
from crowdraise.startups.models import Startup
site = Startup.objects.create(owner=User.objects.get(email='founder1@demo.crowdraise.app'),
    name='Published negotiation fixture', slug='container-negotiation-fixture', industry='fintech', stage='mvp',
    status='published', published_at=timezone.now())
print('SMOKE_STARTUP=' + str(site.pk))
"""
    output = run([*compose, "exec", "-T", "core", "python", "manage.py", "shell"], env=env, stdin=fixture)
    published_id = next(
        line.removeprefix("SMOKE_STARTUP=") for line in output.splitlines() if line.startswith("SMOKE_STARTUP=")
    )
    deal = investor.request("/deals", {"startup_id": published_id}, method="POST", expected=(201,))
    did = deal["id"]
    socket_url = gateway.replace("http://", "ws://") + "/ws/room:" + did
    with connect(socket_url, subprotocols=["bearer", founder.token], origin="http://localhost:5173") as socket:
        initial = json.loads(socket.recv(timeout=10))
        require(initial["type"] == "sync.required", "Gateway did not authorize/sync the deal participant")
        marker = secrets.token_hex(8)
        investor.request(
            f"/deals/{did}/messages",
            {"body": marker, "client_id": secrets.token_hex(16)},
            method="POST",
            expected=(201,),
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            event = json.loads(socket.recv(timeout=max(0.1, deadline - time.monotonic())))
            if event.get("type") == "ping":
                socket.send(json.dumps({"type": "pong"}))
            if marker in json.dumps(event):
                break
        else:
            raise RuntimeError("Investor message did not reach the founder WebSocket")
    with connect(socket_url, subprotocols=["bearer", outsider.token], origin="http://localhost:5173") as socket:
        try:
            socket.recv(timeout=10)
        except ConnectionClosed as exc:
            require(exc.rcvd is not None and exc.rcvd.code == 4403, "Outsider was not rejected as forbidden")
        else:
            raise RuntimeError("Outsider received a room event")
    print("PASS: cross-party WebSocket delivery; unrelated user rejected", flush=True)

    terms = {
        "instrument": "equity",
        "investment_amount": 1_000_000,
        "currency": "USD",
        "funding_mode": "lump_sum",
        "milestones": [{"seq": 1, "title": "Demo milestone", "release_amount": 1_000_000, "due_date": "2099-01-01"}],
        "cooling_off_days": 14,
        "governing_law": "DE",
        "pre_money_valuation": 9_000_000,
        "equity_pct": 10,
    }
    for key, value in terms.items():
        term = founder.request(f"/deals/{did}/terms", {"key": key, "value": value}, method="POST", expected=(201,))
        for party in (founder, investor):
            party.request(f"/deals/{did}/terms/{key}/agree", {"version": term["version"]}, method="POST")
    summary = founder.request(f"/deals/{did}/summary", {}, method="POST", expected=(201,))
    deadline = time.monotonic() + 30
    while summary["review_status"] == "pending" and time.monotonic() < deadline:
        time.sleep(0.25)
        summary = founder.request(f"/deals/{did}/summary")
    require(summary["review_status"] in ("complete", "llm_unavailable"), "Worker left the review pending")
    require(
        not any(item["blocking"] for item in summary["review_findings"]), "Fixture has blocking deterministic findings"
    )
    for party in (founder, investor):
        party.request(f"/deals/{did}/summary/{summary['version']}/confirm", {}, method="POST")
    require(founder.request(f"/deals/{did}")["status"] == "agreed", "Both confirmations did not agree the deal")
    print("PASS: Celery review finished and both parties confirmed the deal", flush=True)


def main() -> None:
    project = "crowdraise-smoke-" + secrets.token_hex(4)
    template = (ROOT / "infra/.env.example").read_text()
    # Remove shell overrides for all documented configuration; in particular, no live vendor key is inherited.
    documented = set(re.findall(r"^([A-Z_][A-Z0-9_]*)=", template, re.MULTILINE))
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in documented and not key.startswith(("COMPOSE_", "PROVIDER_"))
    }
    key = base64.b64encode(secrets.token_bytes(32)).decode()
    password = secrets.token_urlsafe(24)
    overrides = {
        "POSTGRES_PASSWORD": secrets.token_hex(20),
        "S3_SECRET_KEY": secrets.token_hex(20),
        "DJANGO_SECRET_KEY": secrets.token_hex(32),
        "AUDIT_HMAC_KEY": key,
        "ENCRYPTION_KEYS": json.dumps({"smoke1": key}),
        "ENCRYPTION_ACTIVE_KID": "smoke1",
        "SERVICE_JWT_KEYS": json.dumps({"smoke1": key}),
        "SERVICE_JWT_ACTIVE_KID": "smoke1",
        "JWT_SIGNING_KEY": secrets.token_hex(32),
        "POC_PREVIEW_SIGNING_KEY": key,
        "PROVIDER_MODE": "fake",
        "PROVIDER_LLM": "fake",
        "PITCH_DEMO_FAKE_COMPLETE": "true",
        "EMAIL_FAKE_SMTP": "false",
        "PROVIDER_OAUTH_GOOGLE": "fake",
        "PROVIDER_OAUTH_LINKEDIN": "fake",
    }
    with tempfile.TemporaryDirectory(prefix="crowdraise-smoke-") as directory:
        folder = Path(directory)
        env_file, config_file = folder / ".env", folder / "compose.json"
        env_file.write_text(template + "\n" + "\n".join(f"{key}='{value}'" for key, value in overrides.items()) + "\n")
        env_file.chmod(0o600)
        config = json.loads(
            run(
                [
                    "docker",
                    "compose",
                    "-f",
                    str(ROOT / "infra/docker-compose.yml"),
                    "--env-file",
                    str(env_file),
                    "--profile",
                    "app",
                    "config",
                    "--format",
                    "json",
                ],
                env=env,
            )
        )
        selected = {"postgres", "redis", "minio", "minio-init", "core", "worker", "beat", "realtime"}
        config["name"] = project
        config["services"] = {key: value for key, value in config["services"].items() if key in selected}
        for name, service in config["services"].items():
            service.pop("ports", None)
            if name in ("core", "realtime"):
                service["ports"] = ["127.0.0.1::8000"]
            if name in ("core", "worker", "beat"):
                service["image"] = project + "-core"
                service["environment"].update(
                    {
                        "ALLOW_SEED": "true",
                        "SEED_PASSWORD": password,
                        "WEB_CONCURRENCY": "1",
                        "THROTTLE_AUTH_IP": "1000/min",
                    }
                )
            if name == "worker":
                service["command"] += ["--concurrency=2"]
            if name == "realtime":
                service["image"] = project + "-realtime"
        # Canonical Compose output expands names to the original project. Remove them to prevent sharing data.
        for resources in (config.get("volumes", {}), config.get("networks", {})):
            for definition in resources.values():
                definition.pop("name", None)
        config_file.write_text(json.dumps(config))
        config_file.chmod(0o600)
        compose = [
            "docker",
            "compose",
            "-f",
            str(config_file),
            "--env-file",
            str(env_file),
            "-p",
            project,
            "--profile",
            "app",
        ]
        try:
            print("Building isolated Docker stack and initializing a fresh database...", flush=True)
            run(
                [
                    "make",
                    "up-app",
                    f"COMPOSE_FILE={config_file}",
                    f"ENV_FILE={env_file}",
                    "SERVICES=postgres redis minio",
                    "APP_SERVICES=core worker beat realtime",
                ],
                env=env,
            )
            print("PASS: clean database migrations and container startup", flush=True)
            output = run(
                [*compose, "exec", "-T", "core", "python", "manage.py", "shell"],
                env=env,
                stdin=(ROOT / "infra/scripts/check_core_runtime.py").read_text(),
            )
            print(output.strip(), flush=True)
            run([*compose, "exec", "-T", "core", "python", "manage.py", "seed", "--profile", "demo"], env=env)
            core = "http://" + run([*compose, "port", "core", "8000"], env=env).strip()
            gateway = "http://" + run([*compose, "port", "realtime", "8000"], env=env).strip()
            exercise(core, gateway, password, compose, env)
        finally:
            print("Removing only the disposable smoke project and its volumes...", flush=True)
            run([*compose, "down", "--volumes", "--remove-orphans"], env=env)


if __name__ == "__main__":
    main()
