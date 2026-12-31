"""Opt-in integration check with a synthetic, watermarked PDF and two test addresses."""

import time
from typing import Any
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError

from crowdraise.legal.boldsign import BoldSign, BoldSignPending
from crowdraise.legal.documents import render_pdf
from crowdraise.legal.signing import configured
from crowdraise.platform.providers.errors import ProviderError, ProviderNotConfigured, ProviderUnavailable


class Command(BaseCommand):
    help = "Verify BoldSign credentials, submit one synthetic PDF, and verify both embedded links."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--submit", action="store_true", help="Submit one synthetic signing request.")
        parser.add_argument("--document-id", help="Inspect an existing sandbox document instead of sending.")
        parser.add_argument("--redirect-url", default="https://example.com/")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            provider = configured("sandbox")
            if not isinstance(provider, BoldSign):
                raise CommandError("This command needs the real BoldSign sandbox.")
            provider.check_credentials()
            self.stdout.write(self.style.SUCCESS("BoldSign sandbox authentication succeeded."))
            document_id = options["document_id"]
            signers = [
                ("Test Founder", "crowdraise-founder@boldsign.dev"),
                ("Test Investor", "crowdraise-investor@boldsign.dev"),
            ]
            if options["submit"] and document_id:
                raise CommandError("Choose either --submit or --document-id.")
            if options["submit"]:
                document_id = provider.send(
                    str(uuid4()),
                    "CrowdRaise sandbox signing check",
                    render_pdf(
                        "CrowdRaise sandbox signing check", "Synthetic QA fixture. No investment or obligations."
                    ),
                    signers,
                )
                self.stdout.write(f"Sandbox document submitted: {document_id}")
            if not document_id:
                return
            for attempt in range(8):
                try:
                    info = provider.properties(document_id)
                    break
                except BoldSignPending:
                    if attempt == 7:
                        raise
                    time.sleep(2)
            status = info.get("status")
            self.stdout.write(f"Document status: {status}")
            if status == "Completed":
                provider.download(document_id)
                self.stdout.write(self.style.SUCCESS("Signed PDF download succeeded."))
                return
            if status != "InProgress":
                raise CommandError("BoldSign has not opened the document for signing.")
            links = {provider.link(document_id, email, options["redirect_url"]) for _, email in signers}
            if len(links) != 2:
                raise CommandError("BoldSign did not create two distinct links.")
            self.stdout.write(self.style.SUCCESS("BoldSign issued two distinct embedded signing links."))
        except (ProviderError, ProviderUnavailable, ProviderNotConfigured) as error:
            raise CommandError(str(error)) from None
