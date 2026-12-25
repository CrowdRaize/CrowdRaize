import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from crowdraise.legal.boldsign import BoldSign, BoldSignPending, BoldSignRejected, InvalidSignature, parse_webhook


def test_send_uses_two_embedded_signers_and_no_provider_messages() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api-eu.boldsign.com/v1/document/send"
        assert request.headers["X-API-KEY"] == "fixture-key"
        payload = json.loads(request.content)
        assert payload["DisableEmails"] and payload["DisableSMS"]
        assert payload["UseTextTags"] and payload["EnableEmbeddedSigning"]
        assert payload["EnableReassign"] is False
        assert payload["ExpiryValue"] == 14
        assert [item["EmailAddress"] for item in payload["Signers"]] == [
            "founder@boldsign.dev",
            "investor@boldsign.dev",
        ]
        return httpx.Response(201, json={"documentId": "provider-id"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        provider = BoldSign("fixture-key", "eu", client=client)
        assert (
            provider.send(
                "reference",
                "Test agreement",
                b"%PDF-fixture",
                [("Founder", "founder@boldsign.dev"), ("Investor", "investor@boldsign.dev")],
            )
            == "provider-id"
        )


def test_webhook_authenticates_the_original_body() -> None:
    now = datetime(2026, 12, 15, tzinfo=UTC)
    timestamp = str(int(now.timestamp()))
    body = json.dumps(
        {
            "event": {"id": "event-id", "created": int(timestamp), "eventType": "Completed", "environment": "Test"},
            "data": {"object": "document", "documentId": "document-id"},
        }
    ).encode()
    digest = hmac.new(b"fixture-secret", timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    signature = f"t={timestamp},s0={digest}"

    assert parse_webhook(signature, body, ("fixture-secret",), now).kind == "Completed"
    with pytest.raises(InvalidSignature):
        parse_webhook(signature, body + b" ", ("fixture-secret",), now)
    with pytest.raises(ValueError, match="stale"):
        parse_webhook(signature, body, ("fixture-secret",), now + timedelta(minutes=6))


@pytest.mark.parametrize(
    ("message", "error"),
    [("Invalid Document ID", BoldSignPending), ("Forbidden", BoldSignRejected)],
)
def test_document_read_distinguishes_processing_from_forbidden(message: str, error: type[Exception]) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(403, json={"error": message}))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(error):
            BoldSign("fixture-key", "eu", client=client).properties("fixture-document")
