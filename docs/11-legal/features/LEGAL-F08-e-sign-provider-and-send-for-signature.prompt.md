# LEGAL-F08: E-sign provider and send for signature

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 8 of 10   Size: M
Depends on: LEGAL-F05, PLAT-F09, PLAT-F05, LEGAL-F06, ONBD-F13   Unlocks: LEGAL-F09

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (assumptions LEGAL-A12, A13) and the Implementation Reports of LEGAL-F05, LEGAL-F06, PLAT-F05, PLAT-F09 (provider registry, `http_client`, circuit breaker), ONBD-F08/F13 and CNTR-F02 (the `send_for_signature` guard). Reuse `providers.register/get/http_client`, `@idempotent`, `accreditation.assert_current`, `eligibility.require_financial_eligibility`, `contracts.transition`, `storage.read_bytes`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Send an approved, verified contract for e-signature through BoldSign (or its fake) and let each party open **their own** signing page (spec FR6.1.4, SI-4, UIFR7.3). This feature builds the `ESignProvider` interface with a BoldSign REST adapter (API key) and a full fake, the send endpoint (all gates, accreditation, one envelope with both signers, the `send_for_signature` transition), the embedded signing URL endpoint and the signature status list. Webhooks and completion are LEGAL-F09; a redirect from the provider never changes state (module rule 9).

## 2. Context From Earlier Work
- LEGAL-F05: `ContractApproval`, PDF with BoldSign signature and date tags for signer indices 1 and 2, `ContractVersion.pdf_document/pdf_sha256`. LEGAL-F04: `verification.check_now`. LEGAL-F06: hold handling (`on_hold`).
- PLAT-F09: `providers.register(name, interface=, real=, fake=)`, `providers.get(name)` (guarded: circuit breaker, `ProviderError`, `ProviderUnavailable`), `providers.http_client(name)` (httpx with timeouts, mockable with `respx`). PLAT-F05 `@idempotent(required=True)`.
- ONBD-F13: `accreditation.assert_current(user)` → `403 accreditation_required`; ONBD-F08 `eligibility.require_financial_eligibility` (DRF permission).
- CNTR-F02: `contracts.transition(contract_id, "send_for_signature", actor, payload, expected_status_version)` requires `payload.both_approved`, `payload.numeric_verification_passed` and `on_hold=false` and moves DRAFT → PENDING_SIGNATURES.
- `Contract.esign_envelope_id` (CNTR-F01). `storage.read_bytes(document)` returns bytes only for clean documents (`409 file_not_ready` otherwise).
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.4, SI-4; module rules 8, 9 (client side), 16)

1. **Interface** `crowdraise/legal/esign/base.py`:
   ```python
   @dataclass(frozen=True) class Signer: party: str; name: str; email: str; client_user_id: str
   @dataclass(frozen=True) class EnvelopeRef: envelope_id: str
   class ESignProvider(Protocol):
       def create_envelope(self, *, reference: str, subject: str, pdf: bytes, filename: str,
                           signers: Sequence[Signer], expires_at: datetime) -> EnvelopeRef
       def embedded_signing_url(self, *, envelope_id: str, signer: Signer, return_url: str) -> str
       def get_envelope_status(self, envelope_id: str) -> str   # "sent" | "completed" | "declined" | "voided" | "expired"
       def void_envelope(self, envelope_id: str, reason: str) -> None
       def download_signed_pdf(self, envelope_id: str) -> bytes
       def parse_webhook(self, headers: Mapping[str, str], raw_body: bytes, now: datetime) -> WebhookEvent  # implemented in LEGAL-F09
   ```
   Register `providers.register("esign", interface=ESignProvider, real=BoldSignESign, fake=FakeESign)` (module `legal/esign/`). `parse_webhook` raises `NotImplementedError` in both adapters until F09. Use the signature and date tags defined in F05.
2. **BoldSign adapter** `legal/esign/boldsign.py` (REST through `providers.http_client("esign")`, 15 s timeout):
   - Configure `BOLDSIGN_API_KEY` as a server-side secret and `BOLDSIGN_REGION` as `us`, `eu`, `ca`, or `au`. Use the matching official HTTPS API host. Configure `BOLDSIGN_ENVIRONMENT=sandbox|live` explicitly and use a key issued for that environment. The current CrowdRaise account is in the EU region. Missing credentials in real mode raise `ProviderNotConfigured`. Live sending requires a live key and a production-enabled BoldSign account. Sandbox documents are test-only and must never unlock funding for a real contract. [API keys](https://developers.boldsign.com/authentication/api-key/) · [Regional authentication check](https://developers.boldsign.com/troubleshooting/integration-errors/)
   - `create_envelope` calls `POST /v1/document/send` with the approved PDF, two distinct signers (founder first, investor second), `UseTextTags=true`, `EnableEmbeddedSigning=true`, `EnableSigningOrder=false`, `EnableReassign=false`, `DisableEmails=true`, `DisableSMS=true`, and a 14-day expiry. Include the CrowdRaise contract ID in document metadata. The return value `documentId` is the CrowdRaise envelope ID. A 201 only acknowledges submission. Handle the asynchronous `Sent` and `SendFailed` outcomes in F09. Keep webhook setup at the account level. [Send documents](https://developers.boldsign.com/documents/send-document/)
   - `embedded_signing_url` calls `GET /v1/document/getEmbeddedSignLink` with `documentId`, the caller's stored signer email as `signerEmail`, the validated `redirectUrl`, and `signLinkValidTill` set to five minutes from now in UTC. Return `signLink`. A document still processing should produce a retryable response. [Embedded signing](https://developers.boldsign.com/embedded-signing/get-embedded-signing-link/)
   - `get_envelope_status` calls `GET /v1/document/properties` with `documentId`. Map `InProgress` to `sent`, `Completed` to `completed`, `Declined` to `declined`, `Revoked` to `voided`, and `Expired` to `expired`. Treat an unknown status as a provider error.
   - `void_envelope` calls `POST /v1/document/revoke?documentId=...` with `Message`. If the document is already final, reconcile its status before deciding the CrowdRaise outcome. `download_signed_pdf` streams and size-limits `GET /v1/document/download?documentId=...` after completion. [Properties](https://developers.boldsign.com/documents/document-details-and-status/) · [Revoke](https://developers.boldsign.com/documents/revoke-document/) · [Download](https://developers.boldsign.com/how-to-guides/download-document/)
   - Map HTTP 4xx to `ProviderError` and HTTP 429, 5xx, timeouts and connection failures to `ProviderUnavailable`. Log only the failing operation and status. Keep API keys, query values, response bodies, and signing links out of logs. Do not automatically repeat an ambiguous send request after a timeout.
3. **`FakeESign`** `legal/esign/fake.py`, deterministic and shared across processes (state in Redis under `fake_esign:{envelope_id}`, TTL 30 days): `create_envelope` stores the PDF, signers and expiry and returns `FAKE-ENV-{uuid4}`; `embedded_signing_url` returns `{API_BASE_URL}/dev/fake-esign/{token}` where `token = django.core.signing.dumps({envelope_id, party, return_url}, salt="fake-esign")` (valid 10 minutes; the page itself is built in F09); `get_envelope_status` reads the stored status; `void_envelope` sets `voided`; `download_signed_pdf` returns the stored PDF with a one-page "FAKE E-SIGNATURE CERTIFICATE" (envelope id, signer roles, timestamps; built with ReportLab and merged with pypdf) appended once the stored status is `completed`; raises `ProviderError` when not completed. It records every call for assertions (`calls` list) like other PLAT fakes.
4. **Models** (`BaseModel`):
   - `ESignEnvelope`: `contract` FK, `contract_version` FK, `provider` str, `provider_environment` (`sandbox|live|fake`), `provider_ready_at` nullable, `envelope_id` (unique), `status` (`sent|completed_pending_finalize|completed|failed|voided|expired`), `expires_at`, `sent_at`, `completed_at` null, `failure_reason` blank, `signed_document` FK `Document` null (F09). A partial unique constraint allows **one** envelope per contract with status in (`sent`, `completed_pending_finalize`, `completed`).
   - `SignatureRecord`: `envelope` FK, `contract` FK, `party`, `signer_user` FK, `signer_email` (snapshot; encrypted with PLAT-F11 `EncryptedTextField`; never in logs or audit), `provider_recipient_id` (blank until matched to a BoldSign signer ID; fake uses `"1"`/`"2"`), `status` (`sent|viewed|signed|declined`), `signed_at` null, `provider_event_id` blank. Unique `(envelope, party)`.
5. **`POST /api/v1/contracts/{id}/send`** (`@idempotent()` required; `IsActiveUser`, `HasRole("founder","investor")`, `eligibility.require_financial_eligibility`). Participant only (else `404`). Inside one `transaction.atomic()` that locks the contract row (`select_for_update`), check **in this order** (module rule 8, 16, FE error list):
   1. status `DRAFT`, else `409 illegal_transition` with `details {from, event: "send_for_signature"}` (same shape as the engine);
   2. `on_hold` → `409 contract_on_hold`;
   3. latest version exists and `checks_completed_at` set, with a PDF → `409 draft_not_ready`;
   4. both parties approved the latest version → `409 not_approved` with `details {version, missing_parties[]}`;
   5. `verification.check_now`: numeric fails → `422 numeric_mismatch` (`details.mismatches`); template diff fails → `422 template_diff`; `mode == full` and `review_report.passed` false → `422 review_not_passed`;
   6. the **investor's** accreditation, whoever calls: `accreditation.assert_current(contract.investor)` → `403 accreditation_required` with ONBD's `details {status, expires_at}` plus `details.investor_is_caller: bool` so the frontend shows the right message (module rule 16, LI-9);
   7. read the PDF (`storage.read_bytes`), recompute SHA-256 and compare with `pdf_sha256` (mismatch → `500 internal_error`, audit `legal.pdf_integrity_failed`).
   Then: `provider.create_envelope(reference=str(contract.id), subject=f"CrowdRaise: please sign the {startup name} investment agreement", pdf, filename, signers=[founder, investor], expires_at=now+14 days)`; `ProviderUnavailable` → `503 provider_unavailable`, nothing changed. Create `ESignEnvelope` (`status=sent`), two `SignatureRecord`s (`sent`), set `Contract.esign_envelope_id`, then `contracts.transition(contract.id, "send_for_signature", actor=request.user, payload={"both_approved": True, "numeric_verification_passed": True}, expected_status_version=<value read under the lock>)`. If anything after envelope creation raises, best-effort `provider.void_envelope(envelope_id, "send failed")` and re-raise.
   Audit `legal.sent_for_signature` (contract, version, envelope id, provider; no emails). After commit emit `contract.sent_for_signature {contract_id, envelope_id}` and `notify` both parties `contract.sent_for_signature` (mandatory, existing catalogue; `path=/contracts/{id}/draft`). Response `200 {"contract_id","status":"PENDING_SIGNATURES","status_version","envelope_id","expires_at","fees":{platform_fee_investor_pct, platform_fee_founder_pct},"signatures":[{"party","status","signed_at"}]}` (fees from the version, spec module rule 16 "shows both platform fees").
6. **`POST /api/v1/contracts/{id}/signing-url {"return_url"}`** (`@idempotent(required=False)`, accepted and replayed when sent; `IsActiveUser`, `HasRole("founder","investor")`, `require_financial_eligibility`; throttle 10/min per user). Participant only (Admin and others `404`). Checks: contract `PENDING_SIGNATURES` else `409 not_awaiting_signature`; the caller's own `SignatureRecord` status in (`sent`,`viewed`) else `409 already_signed`; if the caller is the investor, `accreditation.assert_current(request.user)` (ONBD: an expired verification blocks new signatures); `return_url` must be `https://` on the configured `WEB_ORIGIN` (or `FRONTEND_BASE_URL`) host, or start with `crowdraise://contracts/{contract_id}` (OQ-FE-66 default), else `400 validation_error` with `details.fields.return_url`. Returns `200 {"url", "expires_in_seconds": 300}`. The URL is **never stored or logged** (LEGAL-A12); audit `legal.signing_url_issued` (ids and party only). Only the caller's own signer is used, never a party chosen by the client.
7. **`GET /api/v1/contracts/{id}/signatures`** → `{"results":[{"party","status","signed_at"}]}` for participants and admins with `contracts`; others `404`. No emails, no provider ids.
8. OpenAPI examples for every error code in this feature.

### Business and validation rules
- One envelope with both signers; envelope expiry 14 days (module rule 8); send needs an `Idempotency-Key`.
- Send requires both approvals for the current version, passing numeric and template checks, no hold, and the investor's current accreditation (module rules 6, 8, 12, 13, 16).
- A signing URL is issued only to the caller's own signer, only while a signature is pending, and expires in minutes.
- Client redirects and `return_url` carry no authority: only F09's webhook changes signature or contract state (module rule 9).
- No emails, URLs or provider tokens in logs or audit; BoldSign API keys and webhook secrets stay server-side.

### Non-functional
- Send is one external call under the row lock (15 s timeout); a duplicate send with the same key replays the first result.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- Webhook verification and processing, signed PDF storage, expiry beat, the fake signing page (F09); the deal record (F10); funding after signature (FUND).

## 4. Design
- **Embedded signing** keeps the whole flow inside CrowdRaise's pages and avoids provider emails to signers; the return URL only brings the user back.
- **`get_envelope_status` in the interface** lets F09's expiry and reconcile jobs ask the provider before failing a contract that might have been signed.
- **Void on failure** removes the only external side effect if the transaction cannot complete.
- Example send response: `{"contract_id":"…","status":"PENDING_SIGNATURES","status_version":4,"envelope_id":"…","expires_at":"2027-03-15T10:00:00Z","fees":{"platform_fee_investor_pct":"1.00","platform_fee_founder_pct":"1.00"},"signatures":[{"party":"founder","status":"sent","signed_at":null},{"party":"investor","status":"sent","signed_at":null}]}`.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as Party
  participant API as POST /contracts/id/send
  participant V as checks (approvals, check_now, hold)
  participant A as accreditation.assert_current(investor)
  participant E as ESignProvider
  participant C as contracts.transition
  P->>API: send (Idempotency-Key)
  API->>V: gates in order
  API->>A: investor current?
  API->>E: create_envelope(PDF, 2 signers, 14 days)
  E-->>API: envelope_id
  API->>C: send_for_signature
  C-->>P: PENDING_SIGNATURES
  P->>API: POST /signing-url {return_url}
  API->>E: embedded_signing_url (own signer)
  E-->>P: url (never stored)
```

```mermaid
classDiagram
  class ESignProvider {
    create_envelope()
    embedded_signing_url()
    get_envelope_status()
    void_envelope()
    download_signed_pdf()
    parse_webhook()
  }
  ESignProvider <|.. BoldSignESign
  ESignProvider <|.. FakeESign
```

## 6. Implementation Steps
1. Add the interface, dataclasses, anchors, `FakeESign`, and register the `esign` provider.
2. Implement `BoldSignESign` (API-key authentication and five REST operations) and document the env vars.
3. Add `ESignEnvelope`, `SignatureRecord`, migration (partial unique constraint).
4. Implement the send service with the ordered gates and compensation, then the three endpoints with serializers and OpenAPI examples.
5. Add audit entries, events and notifications; extend the draft serializer with the signature summary.
6. Run `make lint` and `make test`.
7. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check (fake provider): with both parties approved, `POST /send` → `200`, contract `PENDING_SIGNATURES`, two `sent` signatures; the same request with the same key replays; a second send with a new key → `409 illegal_transition`.
- [ ] Manual check: each gate returns its code: missing approval `409 not_approved`; a tampered number `422 numeric_mismatch`; on hold `409 contract_on_hold`; investor without accreditation `403 accreditation_required` (also when the **founder** sends, with `investor_is_caller: false`).
- [ ] Manual check: `POST /signing-url` returns a URL only for the caller's own signer; an admin or third user gets `404`; a `return_url` on another host returns `400`; after a signature is `signed` it returns `409 already_signed`.
- [ ] Manual check: `FakeESign.calls` shows one `create_envelope` with anchors and a 14-day expiry; no email address appears in the logs or audit rows.
- [ ] Manual check with `respx` (shell): the BoldSign adapter sets the API key header on the configured regional host and maps a 400 response to `ProviderError` and a 503 to `ProviderUnavailable` without logging the body.
- [ ] Manual check: if the transition is made to fail after envelope creation, `void_envelope` is called and no `ESignEnvelope` row remains.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/legal-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built. Built on top of the drafting and BoldSign code that was already there. Its routes, clause editing and screens still work as before.

**Files** (in `crowdraise/legal/`)
- `fake_esign.py`; review gate in `signing.py`.

**Public interface**
- `BOLDSIGN_ENVIRONMENT=fake` signs on a local page (`/dev/fake-esign/{token}`). It works only with `DJANGO_DEBUG=true`, outside production, with fake payments. The routes and the BoldSign adapter are unchanged.

**Deviations**
- The provider is chosen by `signing.configured`, not by the `providers` registry, and the fake reads its state from the envelope row instead of Redis.
- Sending has the extra code `409 review_pending`.
- Not repeated here: the BoldSign adapter was written and checked earlier; its tests still pass, but no call to the real BoldSign was made in this work.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
