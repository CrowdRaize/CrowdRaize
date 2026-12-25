"""Identity checks on a US photo ID and a selfie (ONBD-F06). Provider interface, fake and the non-AI fallback."""

import hashlib
from dataclasses import dataclass, field
from datetime import date
from typing import Literal, Protocol

CHECK_NAMES = ("doc_type", "legibility", "name_match", "dob_match", "face_match")
Result = Literal["pass", "fail", "uncertain"]


@dataclass(frozen=True)
class CheckOutcome:
    result: Result
    score: float | None = None


@dataclass
class CheckResult:
    checks: dict[str, CheckOutcome] = field(default_factory=dict)  # keys: CHECK_NAMES


class IdentityCheckProvider(Protocol):
    sends_images_to_ai: bool  # True if the images leave CrowdRaise for an AI or vision model

    def check(
        self,
        *,
        id_front: bytes,
        id_back: bytes,
        selfie: bytes,
        document_type: str,
        full_name: str,
        date_of_birth: date,
    ) -> CheckResult: ...


class FakeIdentityCheck:
    """Every check passes with score 0.95 unless a result or an exception was scripted. Records call metadata only
    (image lengths and hashes, never the bytes)."""

    sends_images_to_ai = True  # so the zero-retention guard is exercised

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []
        self._scripted: list[CheckResult | Exception] = []

    def script(self, *results: CheckResult | Exception) -> None:
        """Answers for the next calls, one per call; once used up the default applies."""
        self._scripted = list(results)

    def check(
        self,
        *,
        id_front: bytes,
        id_back: bytes,
        selfie: bytes,
        document_type: str,
        full_name: str,
        date_of_birth: date,
    ) -> CheckResult:
        self.calls.append(
            {
                "document_type": document_type,
                "images": {
                    name: {"length": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                    for name, data in (("id_front", id_front), ("id_back", id_back), ("selfie", selfie))
                },
            }
        )
        if self._scripted:
            scripted = self._scripted.pop(0)
            if isinstance(scripted, Exception):
                raise scripted
            return scripted
        return CheckResult({name: CheckOutcome("pass", 0.95) for name in CHECK_NAMES})
