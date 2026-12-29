# mypy: ignore-errors
# ruff: noqa: S101
"""Shared helpers of the LEGAL tests (docs/11-legal/tests/README.md section 1)."""

import itertools
import json
from collections.abc import Callable
from typing import Any

from crowdraise.contracts.tests.helpers import client_for
from crowdraise.deals.models import Deal, Term, TermState
from crowdraise.legal.constants import LEGAL_DISCLAIMER
from crowdraise.platform import providers
from crowdraise.startups.models import Startup

API = "/api/v1"
TERMS = {
    "instrument": "equity",
    "investment_amount": 25_000_000,
    "equity_pct": "12.50",
    "liquidation_preference": "1.00",
}
RISKS = {
    "summary": "One term needs attention.",
    "risks": [
        {
            "term_key": "liquidation_preference",
            "clause_ref": None,
            "severity": "high",
            "explanation": "This decides who is paid first if the company is sold.",
            "guidance": "Ask what you would receive in a low sale.",
        }
    ],
}
_numbers = itertools.count(1)


class Worker:
    def __init__(self, drain: Callable[[], int], run: Callable[..., Any]) -> None:
        self.queue: list[str] = []
        self._drain, self._run = drain, run

    def run(self) -> None:
        for _ in range(100):
            self._drain()
            if not self.queue:
                return
            self._run(self.queue.pop(0), retries_so_far=2, max_retries=2)
        raise AssertionError("jobs keep queueing jobs")


class Script:
    """Answers per AI task, used in order (the last one repeats). `prompts(task)` gives the recorded requests."""

    def __init__(self, monkeypatch: Any) -> None:
        self.answers: dict[str, list[Any]] = {}
        self.requests: list[dict[str, Any]] = []
        client = providers.get("llm").__wrapped__
        monkeypatch.setattr(client, "post", lambda path, json, **_: self._answer(json))

    def on(self, task: str, *outputs: Any) -> "Script":
        self.answers[task] = list(outputs)
        return self

    def prompts(self, task: str) -> list[dict[str, Any]]:
        return [request for request in self.requests if request["task"] == task]

    def _answer(self, body: dict[str, Any]) -> Any:
        self.requests.append(json.loads(json.dumps(body)))
        waiting = self.answers[body["task"]]
        output = waiting.pop(0) if len(waiting) > 1 else waiting[0]
        if isinstance(output, Exception):
            raise output
        return {
            "output": json.loads(json.dumps(output)),
            "model": "fake-model",
            "prompt_id": body["prompt_id"],
            "prompt_version": body["prompt_version"],
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "ai_generated": True,
            "advisory_scope": "information_only",
        }


def blocks(request: dict[str, Any]) -> dict[str, str]:
    return {block["source"]: block["content"] for block in request["data_blocks"]}


def open_deal(founder: Any, investor: Any, terms: dict[str, Any] | None = None) -> Deal:
    number = next(_numbers)
    startup = Startup.objects.create(
        owner=founder, name="Acme", slug=f"legal-{number}-{founder.pk.hex[:8]}", industry="saas", stage="seed"
    )
    deal = Deal.objects.create(startup=startup, founder=founder, investor=investor)
    for key, value in (terms or TERMS).items():
        Term.objects.create(deal=deal, key=key, value=value, state=TermState.PENDING, proposed_by="founder")
    return deal


def api(user: Any) -> Any:
    return client_for(user)


def assert_error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert (response.status_code, response.json()["error"]["code"]) == (status, code), response.content
    return response.json()["error"].get("details") or {}


def assert_labelled(body: dict[str, Any]) -> None:
    assert body["ai_generated"] is True and body["legal_disclaimer"] is True
    assert body["advisory_scope"] == "information_only"
    assert body["disclaimer"] == LEGAL_DISCLAIMER


# --- contracts --------------------------------------------------------------------------------------------------------

CLEAN = {"summary": "The contract matches the terms.", "issues": []}
BRIEFING = {
    "protections": ["You get regular updates."],
    "obligations": ["You must pay on time."],
    "risks": ["The company may fail."],
    "deadlines": [],
    "scenarios": [{"if": "You do not pay", "then": "The contract can end."}],
    "plain_text": "This deal is about money for part of a company. You both agree to the terms. Read it with care.",
}


def issues(*severities: str) -> dict[str, Any]:
    return {
        "summary": "Problems found.",
        "issues": [
            {"clause_id": None, "severity": severity, "category": "legal_risk", "explanation": f"ISSUE-TEXT-{severity}"}
            for severity in severities
        ],
    }


def fake_storage(monkeypatch: Any) -> dict[Any, bytes]:
    """Files live in a dict, already scanned."""
    from crowdraise.files import storage
    from crowdraise.files.models import Document
    from crowdraise.legal.documents import digest

    stored: dict[Any, bytes] = {}

    def put(owner: Any, kind: str, filename: str, data: bytes, mime: str) -> Document:
        row = Document.objects.create(
            owner=owner,
            kind=kind,
            filename=filename,
            s3_key=f"tests/{next(_numbers)}/{filename}",
            mime=mime,
            size=len(data),
            sha256=digest(data),
            upload_status=Document.UploadStatus.UPLOADED,
            scan_status=Document.ScanStatus.CLEAN,
        )
        stored[row.pk] = data
        return row

    monkeypatch.setattr(storage, "put_bytes", put)
    monkeypatch.setattr(storage, "read_bytes", lambda document: stored[document.pk])
    monkeypatch.setattr(storage, "presign_download", lambda document, user: (f"https://files/{document.pk}", "later"))
    return stored


def structured_clauses(**bodies: str) -> list[dict[str, Any]]:
    """FIXTURE ONLY, not approved by counsel. One clause of every required kind; `bodies` replaces some by kind."""
    text = {
        "parties": "This agreement is between {{startup_name}}, {{founder_name}} and {{investor_name}}.",
        "recitals": "{{free_business_description}}",
        "investment_terms": (
            "The investor invests {{investment_amount}} by {{instrument}}, paid as {{funding_mode}}, "
            "for {{ equity_pct }} at a value of {{pre_money_valuation}}."
        ),
        "funding_schedule": "{{schedule.funding}}",
        "milestones_schedule": "{{schedule.milestones}}",
        "confidentiality": "Both parties keep this agreement private.",
        "termination": "The parties may stop within {{cooling_off_days}} days after funding.",
        "dispute_handling": "Disputes go to mediation first.",
        "governing_law": "The law of {{governing_law}} applies.",
        "notices": "Notices are sent on the platform.",
        "signatures": "Signed by {{founder_name}} and {{investor_name}}.",
    } | bodies
    rows = []
    for number, (kind, body) in enumerate(text.items(), start=1):
        row = {"number": str(number), "heading": kind.replace("_", " ").title(), "kind": kind, "body": body}
        if "{{free_business_description}}" in body:
            row["free_text_keys"] = ["free_business_description"]
            row["free_text_hints"] = {"free_business_description": "What the company does."}
        rows.append(row)
    return rows
