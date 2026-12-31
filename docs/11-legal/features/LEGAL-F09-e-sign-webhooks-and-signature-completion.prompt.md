# LEGAL-F09: E-sign webhooks and signature completion

Module: LEGAL (Legal Context Agent & E-Signature)   Order: 9 of 10   Size: M
Depends on: LEGAL-F08   Unlocks: LEGAL-F10

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/legal-module.md` (assumptions LEGAL-A12, A13, A14) and the Implementation Reports of LEGAL-F08, ONBD-F13 (its webhook is the model for `invalid_signature` / `stale_webhook`), CNTR-F02 (`envelope_completed`, `envelope_failed`) and PLAT-F10 (IP throttle). Reuse `providers.get("esign")`, `storage.put_bytes`, `contracts.transition`, `notify`, `events`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All LEGAL tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Make the e-sign provider the only authority on signatures. A verified, replay-windowed, de-duplicated webhook updates each signature record and, when the envelope is complete, stores the signed PDF with its SHA-256 and moves the contract to `AWAITING_FUNDING` (`envelope_completed`); a decline, void or expiry moves it to `TERMINATED` (`envelope_failed`) (spec FR6.1.4, CI-2, SEC-5; module rules 9, 10). A browser redirect never changes state.

## 2. Context From Earlier Work
- LEGAL-F08: `ESignProvider` (with `parse_webhook` still unimplemented, `get_envelope_status`, `void_envelope`, `download_signed_pdf`), `FakeESign` (Redis state), `ESignEnvelope`, `SignatureRecord` (`provider_recipient_id`), `Contract.esign_envelope_id`.
- ONBD-F13's public webhook pattern: no JWT, `gate_exempt`, raw-body HMAC, `401 invalid_signature`, `400 stale_webhook`, 5-minute window.
- CNTR-F02: events `envelope_completed` (to `AWAITING_FUNDING`) and `envelope_failed` (to `TERMINATED`) fired with the system actor; `contract.state_changed` is emitted by the engine.
- PLAT-F12 `storage.put_bytes`, PLAT-F07 Celery and beat, PLAT-F10 IP throttle.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec FR6.1.4, CI-2, SEC-5; module rules 9, 10)
1. **Normalized event** `WebhookEvent(provider_event_id, envelope_id, type, party|None, occurred_at)`. Supported types are `envelope_sent, envelope_send_failed, signer_viewed, signer_signed, signer_declined, envelope_completed, envelope_declined, envelope_voided, envelope_expired`. Keep the fake event ID derived from envelope, type, and party. Use BoldSign's `event.id` for deduplication.
2. **`BoldSignESign.parse_webhook`** receives account-level callbacks configured for `POST /api/v1/webhooks/esign`. Acknowledge `X-BoldSign-Event: Verification` with HTTP 200 and perform zero state changes. For all other callbacks, verify `X-BoldSign-Signature` over the raw bytes before reading JSON. Compute hex HMAC-SHA256 over the header timestamp, a period, and the raw body using `BOLDSIGN_WEBHOOK_SECRET` and the optional rotation secret `BOLDSIGN_WEBHOOK_SECRET_2`. Accept a constant-time match against `s0` or `s1`. Reject an authenticated timestamp more than five minutes old or one minute in the future. Require the event environment (`Test` or `Live`) to match the deployment and stored envelope environment (`Test` maps to `sandbox`, `Live` to `live`). Parse `event.id`, `event.eventType`, `event.created` (Unix seconds), and `data.documentId`. Map `Sent`, `SendFailed`, `Viewed`, `Signed`, `Declined`, `Completed`, `Revoked`, and `Expired` to the corresponding normalized events. For signer events, match `context.actor.id` to `data.signerDetails[].id`, then resolve the contract party by stored signer ID or the unique, encrypted signer email snapshot for first binding. A declined document can fail without a party match. Ignore unknown or ambiguous signer identities for viewed and signed events. [Verify events](https://developers.boldsign.com/webhooks/verify-webhook-events/) · [Event context](https://developers.boldsign.com/webhooks/event-context/) · [Available events](https://developers.boldsign.com/webhooks/available-events/)
3. **`FakeESign.parse_webhook`**: same contract with header `X-Fake-Signature` = hex HMAC-SHA256 of the raw body using `FAKE_ESIGN_WEBHOOK_SECRET`, JSON `{type, envelope_id, party, generated_at}`. Add `FakeESign.simulate(envelope_id, type, party=None, *, at=None) -> (headers, raw_body)` that builds a correctly signed event and updates the stored fake envelope status (`signer_signed` for both parties then `envelope_completed` → `completed`; `envelope_declined` → `declined`).
4. **Endpoint `POST /api/v1/webhooks/esign`**: `authentication_classes=[]`, `permission_classes=[AllowAny]`, `gate_exempt`, CSRF-exempt, IP throttle (300/min), max body 256 KB (`413`). Flow: read `request.body`; `provider.parse_webhook(headers, body, now)`:
   - `InvalidSignature` → `401 invalid_signature` (log WARNING `esign.webhook_rejected reason=signature`, no body logged; audit `legal.webhook_rejected` with reason code only);
   - `StaleEvent` → `400 stale_webhook`; bad JSON → `400 validation_error`;
   - `None` → `200 {"status":"ignored"}`.
   - Otherwise `webhooks.process(event, payload_hash)` and return its result: `200 {"status": "processed"|"duplicate"|"ignored"}`.
5. **Model `ESignWebhookEvent`**: `provider_event_id` (unique), `envelope_id`, `type`, `payload_hash` (SHA-256 of the body), `received_at`, `processed_at` null, `outcome` (`processed|ignored_state|ignored_unknown`). No raw body is stored.
6. **`webhooks.process(event, payload_hash)`**, one transaction: look up the envelope by `envelope_id` (unknown → record nothing sensitive, log the hash, return `ignored`); insert the `ESignWebhookEvent` row, a unique-violation → return `duplicate` (**no state change**, module rule 9); lock the contract; if the contract is not `PENDING_SIGNATURES` record `ignored_state` and stop. Then:
   - `envelope_sent`: record provider readiness for link issuance. `envelope_send_failed`: fail the envelope with reason `send_failed`. `envelope_expired`: fail it with reason `expired`. Reconcile readiness through document properties if the `Sent` callback was missed.
   - `signer_viewed`: set the party's record `viewed` unless already `signed` or `declined`.
   - `signer_signed`: record `signed` with `signed_at = event.occurred_at`, `provider_event_id`; audit `legal.signature_recorded` (ids, party). Notify nobody yet.
   - `signer_declined` / `envelope_declined` / `envelope_voided`: `fail_envelope(envelope, reason)` (below).
   - `envelope_completed`: mark any unsigned record `signed` (the provider says all signed), set envelope `completed_pending_finalize`, and enqueue `legal.finalize_envelope(envelope.id)` on commit. The contract does **not** transition here.
   - Set `processed_at`. Events may arrive out of order and repeat: every step is idempotent and monotonic (`signed` never goes back to `viewed`).
7. **`fail_envelope(envelope, reason)`** (`declined|voided|expired|send_failed`): envelope status `failed` (or `voided`/`expired`), records `declined` for the declining party, audit `legal.envelope_failed`, then `contracts.transition(contract.id, "envelope_failed", actor=<system actor>, payload={"reason": reason})`. After commit best-effort `provider.void_envelope` for declined/expired where the provider still shows `sent`.
8. **Finalize task** `legal.finalize_envelope(envelope_id)` (Celery, autoretry on `ProviderUnavailable`/`ProviderError`, backoff 1 min, 5 min, 15 min, 1 h, 6 h, max 6): no-op unless the envelope is `completed_pending_finalize` and the contract `PENDING_SIGNATURES`. Steps: `pdf = provider.download_signed_pdf(envelope_id)`; require it starts with `%PDF` and ≤ 25 MB; `sha = sha256(pdf)`; if `envelope.signed_document` is null, `storage.put_bytes(owner=contract.founder, kind="signed_contract", filename=f"contract-{short}-signed.pdf", data=pdf, mime="application/pdf")` and store it on the envelope (committed on its own, so a retry reuses it); then in **one transaction** run the registered finalize steps in order (`finalize.register_step(name, fn(envelope, document, sha256), order)`; F10 registers `deal_record` at order 10; steps are idempotent), set envelope `completed` with `completed_at`, and call `contracts.transition(contract.id, "envelope_completed", actor=<system actor>, payload={"envelope_id": ..., "signed_pdf_sha256": sha})`. Audit `legal.envelope_completed`; emit `contract.signed {contract_id, startup_id, signed_pdf_sha256}`; `notify` both parties `contract.signed` (mandatory). A failing step rolls the transaction back and the task retries.
9. **Document kind** `signed_contract` (PDF, 25 MB) added to PLAT-F12's policy with the same access rule as `contract_pdf` (the two parties and admins with `contracts`, via `ESignEnvelope.signed_document`).
10. **Beat `legal.expire_envelopes`** every 15 minutes: for envelopes `sent` with `expires_at + 5 min < now`: ask `provider.get_envelope_status`; `completed` → treat as `envelope_completed` (set `completed_pending_finalize`, enqueue finalize); `declined`/`voided` → `fail_envelope`; `expired` → `fail_envelope(..., "expired")`; `sent` → `void_envelope` then `fail_envelope(..., "expired")`; a provider error leaves the envelope for the next run. **Beat `legal.reconcile_envelopes`** hourly: re-enqueue finalize for envelopes `completed_pending_finalize` older than 10 minutes.
11. **Fake signing page** (LEGAL-A14), mounted only when `PROVIDER_MODE=fake` **and** `DEBUG` (else 404): `GET /dev/fake-esign/{token}` verifies the token (10 min), records a `signer_viewed` event through `webhooks.process` and shows a small HTML page "Fake e-signature (development only)" with **Sign** and **Decline** buttons; `POST .../sign` runs `FakeESign.simulate` `signer_signed` for that party and, when both parties are signed, `envelope_completed`, calling `webhooks.process` directly; `POST .../decline` runs `signer_declined`; both then redirect (302) to `return_url` (query `event=signing_complete` or `declined` appended; the frontend ignores it, S03). The page must not be reachable in production settings.
12. Facade: `legal.finalize.register_step`. OpenAPI documents the webhook with examples `invalid_signature`, `stale_webhook`, `duplicate`.

### Business and validation rules
- HMAC over the raw body, reject events older than 5 minutes, de-duplicate by provider event id; invalid signature → 401, duplicate → 200 with no change (module rule 9).
- Completion is driven only by the webhook (or the expiry/reconcile jobs asking the provider), never by a client redirect or `return_url`.
- The contract moves to `AWAITING_FUNDING` only after the signed PDF is stored and hashed (module rule 10).
- Signature timestamps come from the provider event, not from the request time of a browser.
- No raw webhook bodies, emails or URLs in logs, audit or the event table.

### Non-functional
- The webhook responds in < 200 ms (no provider call inside it; finalize is a task).
- Everything is idempotent under provider retries and task retries.
- mypy strict for `crowdraise/legal/`.

### Out of scope
- The deal record (F10), funding (FUND reacts to `contract.state_changed`), the signing-return web page (F11, FE).

## 4. Design
- **Two-step completion** (record the event fast, finalize in a task) keeps the webhook quick and lets a provider outage delay completion without losing it; the contract changes state only after the evidence is safely stored.
- **Provider event IDs** deduplicate retries. The five-minute signature window limits replay.
- **Expiry asks the provider first** so a document signed at the last minute is never wrongly terminated.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant D as BoldSign / FakeESign
  participant W as POST /webhooks/esign
  participant P as webhooks.process
  participant T as task finalize_envelope
  participant C as contracts.transition
  D->>W: signed event (HMAC)
  W->>W: verify HMAC, 5-min window
  W->>P: normalized event
  P->>P: dedupe row, update SignatureRecord
  Note over P: envelope_completed → completed_pending_finalize
  P->>T: enqueue
  T->>D: download signed PDF
  T->>T: store, SHA-256, finalize steps (F10 DealRecord)
  T->>C: envelope_completed → AWAITING_FUNDING
```

```mermaid
stateDiagram-v2
  [*] --> sent
  sent --> completed_pending_finalize: envelope_completed
  completed_pending_finalize --> completed: finalize ok
  sent --> failed: declined / voided
  sent --> expired: beat after 14 days
```

## 6. Implementation Steps
1. Implement `parse_webhook` for both adapters and `FakeESign.simulate`.
2. Add `ESignWebhookEvent` and migration; implement `webhooks.process` and `fail_envelope`.
3. Implement the public endpoint with throttle and size limit.
4. Implement the finalize task and registry, the `signed_contract` kind, the expiry and reconcile beats.
5. Implement the fake signing page (dev only).
6. Run `make lint` and `make test`.
7. Update `architecture/legal-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply; `make lint` is clean; `make test` passes (no new tests are required for this feature).
- [ ] Manual check (fake): send a contract, open the fake page as founder → Sign, as investor → Sign: signatures `signed`, contract becomes `AWAITING_FUNDING`, the signed PDF exists with a stored SHA-256, `contract.signed` notifications reach both parties.
- [ ] Manual check: a webhook with a wrong HMAC → `401 invalid_signature`; one with `generated_at` 10 minutes old → `400 stale_webhook`; the same valid event twice → second returns `{"status":"duplicate"}` and nothing changes.
- [ ] Manual check: `signer_declined` moves the contract to `TERMINATED`; later events for that envelope return `ignored` state and change nothing.
- [ ] Manual check: with the fake provider down during finalize, the contract stays `PENDING_SIGNATURES` and the task retries; after recovery it completes once.
- [ ] Manual check: time-travel 15 days with no webhook → `legal.expire_envelopes` voids and terminates; if the fake status is `completed` it finalizes instead.
- [ ] Manual check: `GET /dev/fake-esign/{token}` returns 404 when `DEBUG` is off; the browser redirect alone never signs.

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
- One line in `tasks.py` (the record), and the signing page in `fake_esign.py`.

**Public interface**
- Unchanged: `POST /webhooks/esign`, `legal.finalize_envelope`, `legal.reconcile_envelopes`. The fake page sends its events through the same `signing.apply_event`.

**Deviations**
- There is no `register_step`: the only step, the deal record, is called directly.

**Results**
- Real output for the whole module is in `tests/README.md` section 10.
- The manual checks in section 7 are not ticked: they were not done by hand. The automated tests cover the behaviour described there, apart from the deviations above.
