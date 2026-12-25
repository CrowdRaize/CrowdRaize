"""The demo `echo` provider (PLAT-F09): registered only while the test app is installed."""

from typing import Any

from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError


class EchoProvider:
    def echo(self, text: str) -> dict[str, Any]:
        raise NotImplementedError


class FakeEchoProvider(EchoProvider):
    """Deterministic fake. `fail_times` / `error` make the next calls raise, to exercise the breaker."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_times = 0
        self.error: Exception = ProviderError("echo is down")

    def echo(self, text: str) -> dict[str, Any]:
        self.calls.append(("echo", {"text": text}))
        if self.fail_times > 0:
            self.fail_times -= 1
            raise self.error
        return {"echo": text, "provider": "fake"}


class RealEchoProvider(EchoProvider):
    def echo(self, text: str) -> dict[str, Any]:
        return {"echo": text, "provider": "real"}


providers.register("echo", interface=EchoProvider, real=RealEchoProvider, fake=FakeEchoProvider)
