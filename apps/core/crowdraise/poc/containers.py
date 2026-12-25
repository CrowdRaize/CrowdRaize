"""Container provider interface and in-memory fake for the PoC upgrade tier (POC-F12)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError


@dataclass(frozen=True)
class BuildResult:
    image_ref: str


@dataclass(frozen=True)
class RunResult:
    container_ref: str
    upstream_url: str


@dataclass(frozen=True)
class ContainerStatus:
    state: str  # running | scaled_to_zero | stopped | missing
    last_request_at: datetime | None


@runtime_checkable
class PocContainerProvider(Protocol):
    def build(self, upgrade_id: str, files: dict[str, str], start_command: list[str]) -> BuildResult: ...

    def run(
        self,
        image_ref: str,
        *,
        cpu: float = 0.5,
        memory_mb: int = 512,
        env: dict[str, str] | None = None,
        network: str = "none",
    ) -> RunResult: ...

    def status(self, container_ref: str) -> ContainerStatus: ...

    def scale_to_zero(self, container_ref: str) -> None: ...

    def destroy(self, container_ref: str) -> None: ...


class FakePocContainers:
    """In-memory container provider for tests and local development (real adapter not built, A-03)."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._containers: dict[str, dict[str, Any]] = {}
        self._fail_next: dict[str, bool] = {}

    def reset(self) -> None:
        self.calls.clear()
        self._containers.clear()
        self._fail_next.clear()

    def fail_next(self, op: str) -> None:
        if op not in ("build", "run"):
            raise ValueError(f"Unsupported fail_next op: {op!r}")
        self._fail_next[op] = True

    def mark_request(self, container_ref: str, *, at: datetime | None = None) -> None:
        entry = self._containers.get(container_ref)
        if entry is None:
            return
        entry["last_request_at"] = at or datetime.now(UTC)
        if entry["state"] == "scaled_to_zero":
            entry["state"] = "running"

    def set_upstream_url(self, container_ref: str, url: str) -> None:
        entry = self._containers.get(container_ref)
        if entry is not None:
            entry["upstream_url"] = url

    def build(self, upgrade_id: str, files: dict[str, str], start_command: list[str]) -> BuildResult:
        self.calls.append(
            {
                "op": "build",
                "upgrade_id": upgrade_id,
                "file_count": len(files),
                "start_command": list(start_command),
            }
        )
        if self._fail_next.pop("build", False):
            raise ProviderError("Simulated build failure.")
        image_ref = f"fake-image/{upgrade_id}:{uuid.uuid4().hex[:8]}"
        return BuildResult(image_ref=image_ref)

    def run(
        self,
        image_ref: str,
        *,
        cpu: float = 0.5,
        memory_mb: int = 512,
        env: dict[str, str] | None = None,
        network: str = "none",
    ) -> RunResult:
        actual_env = dict(env or {})
        self.calls.append(
            {
                "op": "run",
                "image_ref": image_ref,
                "cpu": cpu,
                "memory_mb": memory_mb,
                "env": actual_env,
                "network": network,
            }
        )
        if self._fail_next.pop("run", False):
            raise ProviderError("Simulated run failure.")
        ref = f"ctr-{uuid.uuid4().hex[:12]}"
        upstream_url = f"http://fake-container.local/{ref}"
        self._containers[ref] = {
            "image_ref": image_ref,
            "state": "running",
            "upstream_url": upstream_url,
            "last_request_at": datetime.now(UTC),
            "cpu": cpu,
            "memory_mb": memory_mb,
            "env": actual_env,
            "network": network,
        }
        return RunResult(container_ref=ref, upstream_url=upstream_url)

    def status(self, container_ref: str) -> ContainerStatus:
        self.calls.append({"op": "status", "container_ref": container_ref})
        entry = self._containers.get(container_ref)
        if entry is None:
            return ContainerStatus(state="missing", last_request_at=None)
        return ContainerStatus(state=str(entry["state"]), last_request_at=entry["last_request_at"])

    def scale_to_zero(self, container_ref: str) -> None:
        self.calls.append({"op": "scale_to_zero", "container_ref": container_ref})
        entry = self._containers.get(container_ref)
        if entry is not None and entry["state"] == "running":
            entry["state"] = "scaled_to_zero"

    def destroy(self, container_ref: str) -> None:
        self.calls.append({"op": "destroy", "container_ref": container_ref})
        self._containers.pop(container_ref, None)


def register_provider() -> None:
    try:
        providers.register(
            "poc_containers",
            interface=PocContainerProvider,
            real=None,
            fake=FakePocContainers,
            timeout_s=30.0,
        )
    except ValueError:
        pass


def get_provider() -> Any:
    return providers.get("poc_containers")
