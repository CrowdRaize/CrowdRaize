"""The `malware_scan` provider: ClamAV over TCP (real) and an EICAR-detecting fake."""

import socket
import struct
from dataclasses import dataclass
from typing import Any, Literal

from django.conf import settings

from crowdraise.platform import providers
from crowdraise.platform.providers import ProviderError

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
CHUNK = 1_048_576
SCAN_TIMEOUT_S = 60.0


@dataclass(frozen=True)
class ScanResult:
    status: Literal["clean", "infected"]
    signature: str | None = None


class MalwareScanner:
    """Interface: `scan(stream)` reads `stream.read(n)` until it returns b"" and reports the verdict."""

    def scan(self, stream: Any) -> ScanResult:
        raise NotImplementedError


class FakeScanner(MalwareScanner):
    """Deterministic: content that contains the EICAR test string is infected, everything else is clean."""

    SIGNATURE = "Eicar-Test-Signature"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def scan(self, stream: Any) -> ScanResult:
        tail = b""
        total = 0
        found = False
        while chunk := stream.read(CHUNK):
            total += len(chunk)
            window = tail + chunk
            if EICAR in window:
                found = True
            tail = window[-(len(EICAR) - 1) :]
        self.calls.append(("scan", {"bytes": total}))
        return ScanResult("infected", self.SIGNATURE) if found else ScanResult("clean")


class ClamAVScanner(MalwareScanner):
    """clamd `zINSTREAM` over TCP: length-prefixed chunks, a zero-length chunk, then one reply line."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def scan(self, stream: Any) -> ScanResult:
        host, port = str(settings.CLAMAV_HOST), int(settings.CLAMAV_PORT)
        try:
            with socket.create_connection((host, port), timeout=providers.context("malware_scan").timeout_s) as sock:
                sock.settimeout(providers.context("malware_scan").timeout_s)
                sock.sendall(b"zINSTREAM\0")
                total = 0
                while chunk := stream.read(CHUNK):
                    total += len(chunk)
                    sock.sendall(struct.pack("!I", len(chunk)) + chunk)
                sock.sendall(struct.pack("!I", 0))
                reply = b""
                while not reply.endswith(b"\0"):
                    part = sock.recv(4096)
                    if not part:
                        break
                    reply += part
        except (OSError, TimeoutError) as exc:
            raise ProviderError("ClamAV is unreachable") from exc
        self.calls.append(("scan", {"bytes": total}))
        return self._parse(reply)

    @staticmethod
    def _parse(reply: bytes) -> ScanResult:
        text = reply.rstrip(b"\0\n").decode("utf-8", "replace")
        if text.endswith("OK"):
            return ScanResult("clean")
        if text.endswith("FOUND"):
            signature = text.removeprefix("stream:").removesuffix("FOUND").strip()
            return ScanResult("infected", signature or None)
        raise ProviderError(f"ClamAV scan failed: {text[:120]}")


def register_provider() -> None:
    providers.register(
        "malware_scan",
        interface=MalwareScanner,
        real=ClamAVScanner,
        fake=FakeScanner,
        timeout_s=SCAN_TIMEOUT_S,
    )
