"""A local stand-in for BoldSign (`BOLDSIGN_ENVIRONMENT=fake`), so both parties can sign without an account.

It exists only in development with fake payments: `signing.configured` refuses it everywhere else. Its page sends the
same events as the BoldSign webhook, so the contract moves through the same code as with the real provider."""

import io
from html import escape
from typing import Any
from uuid import uuid4

from django.conf import settings
from django.core import signing as tokens
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from crowdraise.legal.boldsign import WebhookEvent
from crowdraise.legal.models import ESignEnvelope
from crowdraise.platform.providers.errors import ProviderError

SALT = "fake-esign"
TOKEN_SECONDS = 600
STATUS = ESignEnvelope.Status
REMOTE_STATUS = {STATUS.SENT: "InProgress", STATUS.FINALIZING: "Completed", STATUS.COMPLETED: "Completed"}


def enabled() -> bool:
    return bool(
        settings.BOLDSIGN_ENVIRONMENT == "fake"
        and settings.DEBUG
        and settings.ENV != "production"
        and settings.PAYMENTS_PROVIDER_MODE == "fake"
    )


class _AppRedirect(HttpResponseRedirect):
    allowed_schemes = ["http", "https", "crowdraise"]


class FakeESign:
    """The calls `signing` and `tasks` make on `BoldSign`. The envelope row is its only state."""

    def send(self, reference: str, title: str, pdf: bytes, signers: list[tuple[str, str]]) -> str:
        return f"FAKE-ENV-{uuid4()}"

    def link(self, document_id: str, email: str, return_url: str) -> str:
        token = tokens.dumps({"document": document_id, "email": email, "return_url": return_url}, salt=SALT)
        return f"{settings.API_BASE_URL.rstrip('/')}/dev/fake-esign/{token}"

    def properties(self, document_id: str) -> dict[str, Any]:
        envelope = ESignEnvelope.objects.get(document_id=document_id)
        return {"status": REMOTE_STATUS.get(STATUS(envelope.status), "Declined")}

    def revoke(self, document_id: str) -> None:
        return None

    def download(self, document_id: str) -> bytes:
        """The approved PDF with a page that says the signatures are not real."""
        from crowdraise.files import storage

        envelope = ESignEnvelope.objects.select_related("version__pdf_document").get(document_id=document_id)
        if envelope.status not in (STATUS.FINALIZING, STATUS.COMPLETED):
            raise ProviderError("The document is not signed yet.")
        page = io.BytesIO()
        canvas = Canvas(page, pagesize=letter, invariant=1)
        lines = ["FAKE E-SIGNATURE CERTIFICATE", "Made in a test environment. It has no legal effect.", document_id]
        lines += [f"{row.party}: signed {row.signed_at:%Y-%m-%d %H:%M} UTC" for row in envelope.signatures.all()]
        for index, line in enumerate(lines):
            canvas.drawString(72, 700 - 24 * index, line)
        canvas.save()
        writer = PdfWriter()
        for data in (storage.read_bytes(envelope.version.pdf_document), page.getvalue()):
            writer.append(PdfReader(io.BytesIO(data)))
        merged = io.BytesIO()
        writer.write(merged)
        return merged.getvalue()


def _send_event(document_id: str, kind: str, email: str = "", signer_id: str = "") -> str:
    from crowdraise.legal import signing

    return signing.apply_event(
        WebhookEvent(
            id=str(uuid4()),
            document_id=document_id,
            kind=kind,
            environment="Fake",
            occurred_at=timezone.now(),
            signer_id=signer_id,
            signer_email=email,
        )
    )


_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Test signing page</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:34rem;margin:4rem auto;padding:0 1rem}}
button{{font:inherit;padding:.6rem 1.2rem;margin-right:.75rem}}</style>
<h1>Test signing page</h1>
<p>This page stands in for BoldSign during development. Signatures made here have no legal effect.</p>
<p><strong>{title}</strong><br>Signing as the {party}.</p>
<form method="post"><button name="action" value="sign">Sign</button>
<button name="action" value="decline">Decline</button></form></html>"""


@csrf_exempt  # the signed token in the address is the credential; there is no session here
@require_http_methods(["GET", "POST"])
def signing_page(request: HttpRequest, token: str) -> HttpResponse:
    if not enabled():
        raise Http404
    try:
        data = tokens.loads(token, salt=SALT, max_age=TOKEN_SECONDS)
    except tokens.BadSignature:
        return HttpResponse("This signing link has expired. Go back and open it again.", status=410)
    envelope = ESignEnvelope.objects.select_related("contract").filter(document_id=data["document"]).first()
    signers = list(envelope.signatures.order_by("party")) if envelope else []
    signer = next((row for row in signers if row.signer_email == data["email"]), None)
    if envelope is None or signer is None:
        raise Http404
    signer_id = "1" if signer.party == "founder" else "2"
    if request.method == "GET":
        _send_event(data["document"], "Viewed", data["email"], signer_id)
        page = _PAGE.format(title=escape(envelope.contract.title), party=escape(signer.party))
        response = HttpResponse(page)
        response["Cache-Control"] = "no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response
    if request.POST.get("action") == "sign":
        _send_event(data["document"], "Signed", data["email"], signer_id)
        if not envelope.signatures.exclude(status="signed").exists():
            _send_event(data["document"], "Completed")
    elif request.POST.get("action") == "decline":
        _send_event(data["document"], "Declined", data["email"], signer_id)
    else:
        return HttpResponse("Choose Sign or Decline.", status=400)
    return _AppRedirect(data["return_url"])
