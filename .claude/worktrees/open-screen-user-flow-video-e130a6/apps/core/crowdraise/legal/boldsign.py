"""BoldSign's regional document API and signed webhook protocol."""

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import urlsplit

import httpx

from crowdraise.platform.providers.errors import ProviderError, ProviderNotConfigured, ProviderUnavailable

HOSTS = {
    "us": "https://api.boldsign.com",
    "eu": "https://api-eu.boldsign.com",
    "ca": "https://api-ca.boldsign.com",
    "au": "https://api-au.boldsign.com",
}
MAX_PDF = 25 * 1024 * 1024
LINK_LIFETIME = timedelta(minutes=5)


class BoldSignRejected(ProviderError):
    """The provider explicitly rejected the request."""


class BoldSignPending(ProviderError):
    """BoldSign has accepted the upload and is still processing it."""


class InvalidSignature(ValueError):
    pass


@dataclass(frozen=True)
class WebhookEvent:
    id: str
    document_id: str
    kind: str
    environment: str
    occurred_at: datetime
    signer_id: str = ""
    signer_email: str = ""
    submission_reference: str = ""


def parse_webhook(signature: str, body: bytes, secrets: tuple[str, ...], now: datetime) -> WebhookEvent:
    fields = dict(part.strip().split("=", 1) for part in signature.split(",") if "=" in part)
    timestamp = fields.get("t", "")
    if not re.fullmatch(r"[0-9]{1,12}", timestamp):
        raise InvalidSignature("Invalid signature timestamp.")
    signatures = [
        value for name, value in fields.items() if name in ("s0", "s1") and re.fullmatch(r"[a-f0-9]{64}", value)
    ]
    if not any(
        hmac.compare_digest(digest, supplied)
        for secret in secrets
        if secret
        for digest in [hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()]
        for supplied in signatures
    ):
        raise InvalidSignature("Invalid signature.")
    if not -60 <= now.timestamp() - int(timestamp) <= 300:
        raise ValueError("stale")
    try:
        payload = json.loads(body)
        event, data = payload["event"], payload["data"]
        document_id = data["documentId"]
        event_id, kind, environment = event["id"], event["eventType"], event["environment"]
        if not all(
            isinstance(value, str) and 0 < len(value) <= 100 for value in (document_id, event_id, kind, environment)
        ):
            raise ValueError("Invalid webhook fields.")
        actor = payload.get("context", {}).get("actor", {})
        signer_id = actor.get("id", "") if actor.get("userType") == "Signer" else ""
        matches = [row for row in data.get("signerDetails", []) if signer_id and row.get("id") == signer_id]
        signer_email = matches[0].get("signerEmail", "") if len(matches) == 1 else ""
        metadata = data.get("metaData") or {}
        reference = metadata.get("CrowdRaiseContract", "")
        occurred_at = datetime.fromtimestamp(int(event["created"]), UTC)
    except (KeyError, TypeError, AttributeError, OverflowError, OSError) as exc:
        raise ValueError("Invalid webhook payload.") from exc
    return WebhookEvent(event_id, document_id, kind, environment, occurred_at, signer_id, signer_email, reference)


def _document_pending(response: httpx.Response) -> bool:
    if response.status_code == 404:
        return True
    if response.status_code not in (400, 403):
        return False
    body = next(response.iter_bytes(chunk_size=4097), b"")
    if len(body) > 4096:
        return False
    try:
        error = json.loads(body)
    except ValueError:
        return False
    return isinstance(error, dict) and error.get("error") == "Invalid Document ID"


class BoldSign:
    def __init__(self, api_key: str, region: str, *, client: httpx.Client | None = None) -> None:
        if not api_key or region not in HOSTS:
            raise ProviderNotConfigured("esign")
        self._api_key = api_key
        self._base = HOSTS[region]
        self._client = client

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        waiting: bool = False,
        pdf: bool = False,
    ) -> bytes:
        if self._client is None:
            with httpx.Client(timeout=15, trust_env=False) as client:
                return self._stream(client, method, endpoint, params, payload, waiting=waiting, pdf=pdf)
        return self._stream(self._client, method, endpoint, params, payload, waiting=waiting, pdf=pdf)

    def _stream(
        self,
        client: httpx.Client,
        method: str,
        endpoint: str,
        params: dict[str, str] | None,
        payload: dict[str, Any] | None,
        *,
        waiting: bool,
        pdf: bool,
    ) -> bytes:
        try:
            with client.stream(
                method,
                self._base + "/v1/" + endpoint,
                params=params,
                json=payload,
                headers={"X-API-KEY": self._api_key, "User-Agent": "CrowdRaise/1.0"},
                follow_redirects=False,
            ) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    raise ProviderUnavailable("esign")
                if waiting and _document_pending(response):
                    raise BoldSignPending("Document is still processing.")
                if response.is_client_error:
                    raise BoldSignRejected(f"BoldSign rejected {endpoint} (HTTP {response.status_code}).")
                if not response.is_success:
                    raise ProviderError("Unexpected redirect from BoldSign.")
                limit = MAX_PDF if pdf else 1024 * 1024
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ProviderError(f"BoldSign response exceeded the size limit for {endpoint}.")
                return bytes(data)
        except httpx.RequestError:
            raise ProviderUnavailable("esign") from None

    def _object(self, method: str, endpoint: str, **kwargs: Any) -> dict[str, Any]:
        try:
            value = json.loads(self._request(method, endpoint, **kwargs))
        except (ValueError, UnicodeError):
            raise ProviderError(f"BoldSign returned invalid JSON for {endpoint}.") from None
        if not isinstance(value, dict):
            raise ProviderError(f"BoldSign returned an unexpected response for {endpoint}.")
        return cast("dict[str, Any]", value)

    def check_credentials(self) -> None:
        self._object("GET", "brand/list")

    def send(self, reference: str, title: str, pdf: bytes, signers: list[tuple[str, str]]) -> str:
        result = self._object(
            "POST",
            "document/send",
            payload={
                "Title": title,
                "Files": [
                    {
                        "base64": "data:application/pdf;base64," + base64.b64encode(pdf).decode(),
                        "fileName": "agreement.pdf",
                    }
                ],
                "Signers": [{"Name": name, "EmailAddress": email, "SignerType": "Signer"} for name, email in signers],
                "UseTextTags": True,
                "EnableEmbeddedSigning": True,
                "EnableSigningOrder": False,
                "EnableReassign": False,
                "DisableEmails": True,
                "DisableSMS": True,
                "DisableExpiryAlert": True,
                "ReminderSettings": {"EnableAutoReminder": False},
                "ExpiryDateType": "Days",
                "ExpiryValue": 14,
                "MetaData": {"CrowdRaiseContract": reference},
            },
        )
        document_id = result.get("documentId")
        if not isinstance(document_id, str) or not 0 < len(document_id) <= 100:
            raise ProviderError("BoldSign did not return a document ID.")
        return document_id

    def properties(self, document_id: str) -> dict[str, Any]:
        return self._object("GET", "document/properties", params={"documentId": document_id}, waiting=True)

    def link(self, document_id: str, email: str, return_url: str) -> str:
        expires = datetime.now(UTC) + LINK_LIFETIME
        result = self._object(
            "GET",
            "document/getEmbeddedSignLink",
            params={
                "documentId": document_id,
                "signerEmail": email,
                "redirectUrl": return_url,
                "signLinkValidTill": expires.isoformat(timespec="seconds").replace("+00:00", "Z"),
            },
            waiting=True,
        )
        link = result.get("signLink")
        if not isinstance(link, str):
            raise ProviderError("BoldSign did not return a signing link.")
        url = urlsplit(link)
        if (
            url.scheme != "https"
            or url.hostname not in {host.replace("https://api", "app") for host in HOSTS.values()}
            or url.username
            or url.password
        ):
            raise ProviderError("BoldSign returned an invalid signing destination.")
        return link

    def revoke(self, document_id: str) -> None:
        self._request(
            "POST",
            "document/revoke",
            params={"documentId": document_id},
            payload={"Message": "CrowdRaise signing request cancelled."},
        )

    def download(self, document_id: str) -> bytes:
        content = self._request("GET", "document/download", params={"documentId": document_id}, pdf=True, waiting=True)
        if not content.startswith(b"%PDF-"):
            raise ProviderError("BoldSign did not return a PDF.")
        return content
