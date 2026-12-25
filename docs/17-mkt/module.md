# Module 17 MKT: Agentic Marketplace

Build order: **17** of 19  ·  Code: `MKT`  ·  Features: 13  ·  Spec source: M12 (FE-1–FE-4; FR12.1.1–12.1.4; BO-9; UIFR9.1–9.4; D-12); FR12.1.1 and FR14.1.14 [ADM]; CHARGING_ENABLED, D-25 [ST]

Status: Phase 1 (decomposition, rebuilt from spec v1.5). Feature prompt files are written on `Generate module: MKT`. 2 feature(s) marked (FE) are built by the frontend engineer from the frontend spec and get no Implementer prompt file; the backend features provide every API they need.

## 1. Purpose

Let verified automation engineers list AI agents (hosted prompt-based agents or portable downloadable packages), have admins review them, let buyers browse, buy and use them for a startup (download or run on the platform with prepaid-credit per-run fees), review them, and pay sellers their earnings minus the platform fee.

## 2. Scope

- Seller listings with schemas, sample results, pricing, delivery type, hosted agent definition from a tool catalogue, portable package upload (FR12.1.1, UIFR9.4).
- Admin review and moderation: draft → pending_review → published; suspend.
- Browse, search, filter, listing detail (FR12.1.2–12.1.3, UIFR9.1–9.2).
- Purchase via `PaymentProvider` checkout attached to a startup; My agents (FR12.1.3, UIFR9.3).
- Portable delivery (signed expiring downloads) and hosted runs in a sandboxed prompt-based runner with daily caps (FR12.1.4).
- Prepaid credits and automatic per-run fees for successful runs only (D-12 default).
- Reviews by verified purchasers.
- Seller earnings and scheduled payouts (10% fee).
- Refunds within 14 days under the stated conditions.
- Web marketplace, my agents, run screen, seller console, admin review.
- Charging switch: with `CHARGING_ENABLED=false` (pilot) purchases and runs are free, credits are not sold, no seller earnings; quotas apply (§8 M12.9).
- Purchase disputes and review reporting hooks (FR14.1.14); `CreditSpender` registration for POC.

### Not in scope

- Executing uploaded arbitrary code (§8 M12.1 [A]).
- Real Stripe checkout (fake now).

## 3. Dependencies

| Module | What this module uses from it |
|---|---|
| 01 PLAT (Platform Foundation) | files, LLM gateway, jobs |
| 02 AUTH (Authentication & Authorization) | permissions |
| 03 ONBD (Profile Onboarding & User Verification) | verified engineers, eligibility |
| 04 PITCH (Startup Pitch & Documents) | startups for attachment |
| 12 FUND (Ledger, Held Payments & Contract Funding) | ledger, payment provider, webhooks |
| 13 MILE (Milestones, Releases & Founder Payouts) | payout accounts |
| 10 CNTR (Contract Core & State Machine) | dispute record and subject registry |
| 05 POC (PoC Runtime & Studio) | credit spender slot |

Used by: ADMN

## 4. User stories

- As an engineer, I create a listing with inputs/outputs schemas, samples, price and delivery type, submit it for review, edit it (re-review) and unpublish it.
- As a founder, I browse and filter agents, read reviews, buy one for my startup and find it under My agents.
- As a buyer, I download a portable agent through an expiring link, or run a hosted agent from a generated form and see run history.
- As a buyer, I top up credits; each successful run deducts the per-run fee; failed runs cost nothing.
- As a buyer, I leave one review per purchase.
- As a seller, I see earnings and receive payouts minus a 10% fee.
- As an admin, I approve, reject or suspend listings.

## 5. Features

Ordered so each feature depends only on earlier features (in this module or in earlier modules).

| # | ID | Feature | Size | Depends on | Spec |
|---|---|---|---|---|---|
| 1 | MKT-F01 | Seller listings and agent definitions | M | ONBD-F07, PLAT-F12, PLAT-F14 | FR12.1.1, UIFR9.4 |
| 2 | MKT-F02 | Admin listing review and moderation | S | MKT-F01 | §8 M12.1 |
| 3 | MKT-F03 | Browse, search, filter and detail | M | MKT-F02 | FR12.1.2–12.1.3, UIFR9.1–9.2 |
| 4 | MKT-F04 | Purchase and My agents | M | MKT-F03, FUND-F05, ONBD-F08 | FR12.1.3, UIFR9.3 |
| 5 | MKT-F05 | Portable delivery | S | MKT-F04 | FR12.1.4 |
| 6 | MKT-F06 | Prepaid credits | M | MKT-F04, POC-F11 | FR12.1.4, D-12 |
| 7 | MKT-F07 | Hosted agent runs and per-run fees | M | MKT-F06 | FR12.1.4 |
| 8 | MKT-F08 | Reviews | S | MKT-F07, MKT-F05 | §8 M12.6 |
| 9 | MKT-F09 | Seller earnings and payouts | M | MKT-F08, MILE-F04 | §8 M12.7 |
| 10 | MKT-F10 | Marketplace refunds | S | MKT-F09 | §8 M12.8 |
| 11 | MKT-F11 | Web marketplace and buyer screens (FE) | M | MKT-F10, PITCH-F09 | UIFR9.1–9.3 |
| 12 | MKT-F12 | Web seller console and admin review (FE) | M | MKT-F11 | UIFR9.4 |
| 13 | MKT-F13 | Purchase disputes and review moderation hooks | S | MKT-F10, CNTR-F05 | §8 M12.6, M12.8, FR14.1.14 |

### MKT-F01: Seller listings and agent definitions  (M)

- **Description:** Listing CRUD for engineers with schema validation, sample results, pricing, hosted agent definition (tool catalogue, model allow-list) or portable package upload; submit for review; versioning; unpublish.
- **Inputs:** Seller listing endpoints.
- **Outputs:** Listings with status.
- **Key rules:**
  - Rules per module rules; `inputs_schema` must be valid JSON Schema draft 2020-12 with only string/number/integer/boolean/enum properties.
- **Depends on:** ONBD-F07, PLAT-F12, PLAT-F14  ·  **Unlocks:** MKT-F02
- **Spec:** FR12.1.1, UIFR9.4
- **Prompt file (Phase 2):** `features/MKT-F01-seller-listings-and-agent-definitions.prompt.md`

### MKT-F02: Admin listing review and moderation  (S)

- **Description:** Admin queue and decisions (approve, reject with reason, suspend) with seller notifications.
- **Inputs:** `POST /admin/marketplace/listings/{id}/decision`.
- **Outputs:** Status changes; `marketplace.listing_decision`.
- **Key rules:**
  - Admin only; audited.
  - Admin decisions require permission `marketplace` (AUTH-F10).
- **Depends on:** MKT-F01  ·  **Unlocks:** MKT-F03
- **Spec:** §8 M12.1
- **Prompt file (Phase 2):** `features/MKT-F02-admin-listing-review-and-moderation.prompt.md`

### MKT-F03: Browse, search, filter and detail  (M)

- **Description:** Public (authenticated) listing search with filters and sort, and listing detail with schemas, samples, pricing, reviews, seller profile and run count.
- **Inputs:** Query params.
- **Outputs:** Cursor-paginated cards; detail.
- **Key rules:**
  - Only published listings; sort by rating, price, newest, popular (run_count).
- **Depends on:** MKT-F02  ·  **Unlocks:** MKT-F04
- **Spec:** FR12.1.2–12.1.3, UIFR9.1–9.2
- **Prompt file (Phase 2):** `features/MKT-F03-browse-search-filter-and-detail.prompt.md`

### MKT-F04: Purchase and My agents  (M)

- **Description:** Checkout through the payment provider, purchase webhook handling with ledger postings and fee, startup attachment, purchases list.
- **Inputs:** `POST /marketplace/listings/{id}/buy` (Idempotency-Key).
- **Outputs:** `{purchase_id, checkout_url}`; purchase `paid`; `purchase.completed`.
- **Key rules:**
  - Rules per module rules; startup must be owned by the buyer.
  - Honours the charging switch per module rules.
- **Depends on:** MKT-F03, FUND-F05, ONBD-F08  ·  **Unlocks:** MKT-F05, MKT-F06
- **Spec:** FR12.1.3, UIFR9.3
- **Prompt file (Phase 2):** `features/MKT-F04-purchase-and-my-agents.prompt.md`

### MKT-F05: Portable delivery  (S)

- **Description:** Signed expiring download link for purchased portable agents; first download marks delivered.
- **Inputs:** `GET /marketplace/purchases/{id}/download`.
- **Outputs:** `{url, expires_at}`.
- **Key rules:**
  - Buyer only; refunded purchases → 404.
- **Depends on:** MKT-F04  ·  **Unlocks:** MKT-F08
- **Spec:** FR12.1.4
- **Prompt file (Phase 2):** `features/MKT-F05-portable-delivery.prompt.md`

### MKT-F06: Prepaid credits  (M)

- **Description:** Credit balance per user and currency in the ledger, top-ups via payment links and webhooks.
- **Inputs:** `POST /marketplace/credits/top-up`.
- **Outputs:** `GET /marketplace/credits` → `{balances[{currency, amount_minor}]}`.
- **Key rules:**
  - Limits per module rules.
  - Honours the charging switch per module rules.
- **Depends on:** MKT-F04, POC-F11  ·  **Unlocks:** MKT-F07
- **Spec:** FR12.1.4, D-12
- **Prompt file (Phase 2):** `features/MKT-F06-prepaid-credits.prompt.md`

### MKT-F07: Hosted agent runs and per-run fees  (M)

- **Description:** Run form submission validated against inputs_schema, sandboxed prompt-based execution in the AI service with only catalogue tools, output validation, run history, daily caps, fee charging only on success.
- **Inputs:** `POST /marketplace/purchases/{id}/runs {inputs}`.
- **Outputs:** Run job; `run.completed` / `run.failed`.
- **Key rules:**
  - Rules per module rules; concurrent runs per purchase ≤2.
  - Honours the charging switch per module rules.
- **Depends on:** MKT-F06  ·  **Unlocks:** MKT-F08
- **Spec:** FR12.1.4
- **Prompt file (Phase 2):** `features/MKT-F07-hosted-agent-runs-and-per-run-fees.prompt.md`

### MKT-F08: Reviews  (S)

- **Description:** Create and edit one review per eligible purchase; rating aggregates.
- **Inputs:** Review endpoints.
- **Outputs:** Review; listing `rating_avg`, `rating_count`.
- **Key rules:**
  - Eligibility per module rules (`403 review_not_allowed`).
- **Depends on:** MKT-F07, MKT-F05  ·  **Unlocks:** MKT-F09, ADMN-F04
- **Spec:** §8 M12.6
- **Prompt file (Phase 2):** `features/MKT-F08-reviews.prompt.md`

### MKT-F09: Seller earnings and payouts  (M)

- **Description:** Earnings summary from postings and weekly payouts of the seller payable balance.
- **Inputs:** Beat task; `GET /marketplace/seller/earnings`.
- **Outputs:** `{gross, fees, net, paid_out, pending}`; `payout.sent`.
- **Key rules:**
  - Rules per module rules.
  - Honours the charging switch per module rules.
- **Depends on:** MKT-F08, MILE-F04  ·  **Unlocks:** MKT-F10
- **Spec:** §8 M12.7
- **Prompt file (Phase 2):** `features/MKT-F09-seller-earnings-and-payouts.prompt.md`

### MKT-F10: Marketplace refunds  (S)

- **Description:** Buyer refund requests under the 14-day conditions with reversing postings and access revocation.
- **Inputs:** `POST /marketplace/purchases/{id}/refund`.
- **Outputs:** Purchase `refunded`.
- **Key rules:**
  - If seller payable was already paid out, the reversal posts a negative seller balance recovered from future earnings.
- **Depends on:** MKT-F09  ·  **Unlocks:** MKT-F11, MKT-F13, ADMN-F13
- **Spec:** §8 M12.8
- **Prompt file (Phase 2):** `features/MKT-F10-marketplace-refunds.prompt.md`

### MKT-F11: Web marketplace and buyer screens (FE)  (M)

- **Description:** Agent marketplace with search/categories/filters, listing detail, purchase flow with startup picker, My agents, run form generated from inputs_schema, run history and outputs, credits page.
- **Inputs:** Marketplace APIs.
- **Outputs:** Routes `/agents`, `/agents/:id`, `/my-agents`, `/my-agents/:purchaseId`, `/credits`.
- **Key rules:**
  - Form generator supports the schema subset allowed in MKT-F01.
- **Depends on:** MKT-F10, PITCH-F09  ·  **Unlocks:** MKT-F12
- **Spec:** UIFR9.1–9.3
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### MKT-F12: Web seller console and admin review (FE)  (M)

- **Description:** Seller console: listing editor (schemas, samples, pricing, hosted definition or package upload), status, earnings; admin listing review queue.
- **Inputs:** Seller and admin APIs.
- **Outputs:** Routes `/seller`, `/seller/listings/:id`, `/admin/marketplace`.
- **Key rules:**
  - Schema editor validates JSON live.
- **Depends on:** MKT-F11  ·  **Unlocks:** —
- **Spec:** UIFR9.4
- **Owner:** frontend engineer (frontend spec). No Implementer prompt file.

### MKT-F13: Purchase disputes and review moderation hooks  (S)

- **Description:** Register the `purchase` dispute subject with its window and payable hold, and provide `hide_review` and `decide_purchase_dispute` services for ADMN.
- **Inputs:** `disputes.raise_` calls.
- **Outputs:** Held seller payable; service functions.
- **Key rules:**
  - Rules per module rules; decisions are idempotent by dispute id.
- **Depends on:** MKT-F10, CNTR-F05  ·  **Unlocks:** ADMN-F06
- **Spec:** §8 M12.6, M12.8, FR14.1.14
- **Prompt file (Phase 2):** `features/MKT-F13-purchase-disputes-and-review-moderation-hooks.prompt.md`

## 6. Data entities

| Entity | Fields | Notes |
|---|---|---|
| AgentListing | id, seller, title (5–80), category {social_media, outreach, customer_support, content_generation, other}, description (≤5000), inputs_schema (JSON Schema, ≤20 props), outputs_schema, sample_results[{text?, image_document?}] (≤5), delivery {portable, hosted}, price_minor, per_run_fee_minor, currency, status {draft, pending_review, published, rejected, suspended, unpublished}, review_reason, rating_avg, rating_count, run_count, version | §7 |
| HostedAgentDefinition | listing (1:1), system_prompt (≤8000), tools[] ⊆ catalogue {web_search, content_generation, social_post_draft, email_draft}, model (from allowed list), max_tokens_per_run (≤8000) | §8 M12.1 |
| AgentPackage | listing (1:1), document (kind agent_package, ≤50 MB, zip/json), sha256 | Portable. |
| Purchase | id, listing, listing_version, buyer, startup nullable, amount_minor, currency, status {pending, paid, delivered, refunded}, provider_ref, refundable_until | §7 |
| AgentRun | id, purchase, inputs, outputs, status {queued, running, succeeded, failed}, fee_minor, charge_status {not_charged, charged, refunded}, error, started_at, finished_at | §7 |
| CreditAccount | ledger account kind `user_credits` per user and currency; top-ups via payment links | D-12 |
| Review | id, listing, purchase (unique), buyer, rating 1–5, text (≤2000), edited_at | §7 |
| SellerPayout | uses MILE `Payout` with `source=marketplace` |  |

### Relationships

```mermaid
erDiagram
  USER ||--o{ AGENT_LISTING : "sells"
  AGENT_LISTING ||--o| HOSTED_AGENT_DEFINITION : "defines"
  AGENT_LISTING ||--o| AGENT_PACKAGE : "packages"
  AGENT_LISTING ||--o{ PURCHASE : "sold"
  PURCHASE ||--o{ AGENT_RUN : "runs"
  PURCHASE ||--o| REVIEW : "reviewed"
```

## 7. Business rules

1. Only active engineers create listings; status flow draft → pending_review → published | rejected; published edits create a new `version` and return to pending_review while the previous version stays purchasable; seller can unpublish; admin can suspend (hidden, runs blocked).
2. Hosted agents: tools only from the catalogue; system prompt and buyer inputs are wrapped as data inside a fixed platform system prompt; no network access except the catalogue tools; output validated against `outputs_schema` (1 retry).
3. Portable packages scanned; downloads via presigned URL ≤300 s, unlimited re-downloads for the buyer.
4. Purchase: buyer active, eligible country, cannot buy own listing; checkout via `PaymentProvider`; webhook `payment.succeeded` with `{purchase_id}` → post `provider_clearing −x / marketplace_payable(seller) +(x − fee) / platform_fees +fee` (fee = 10% round half-up) → `paid`/`delivered`.
5. Runs: purchase owner only, listing not suspended; daily cap `MKT_DAILY_RUN_CAP=50` per purchase; credit balance ≥ per_run_fee before queueing (`402 insufficient_credits`); fee is posted (`user_credits −fee / marketplace_payable +fee×0.9 / platform_fees +fee×0.1`) only when the run `succeeded`; failed runs post nothing.
6. Credits: top-up via payment link (min 5.00, max 1,000.00 in currency); balance derived from postings.
7. Reviews: one per purchase, buyer only, purchase `delivered` (portable downloaded at least once or hosted with ≥1 successful run); editable; rating_avg recomputed.
8. Seller payouts: weekly beat task pays `marketplace_payable` balance ≥ 10.00 to the seller's payout account (MILE-F04 onboarding, role engineer).
9. Refunds: within 14 days, only if portable never downloaded or hosted with no successful runs → provider refund, reverse postings, `refunded`, access revoked.
10. Non-buyers cannot run or download (404).
11. Charging off (pilot): checkout and per-run fees are skipped; a zero-amount purchase is recorded; prices show as "free during the pilot"; credit top-ups return `409 charging_disabled`; no seller earnings or payouts; daily run caps plus 100 hosted runs per user per month; hosted runs are AI budget class `reducible`. Turning charging on affects only new purchases and runs.
12. MKT-F06 registers `poc.register_credit_spender` so POC can spend credits when charging is on.
13. Purchase disputes: subject `purchase` (window 14 days from purchase) holds the seller's payable for that purchase; ADMN decides refund or release. Reviews can be reported (ADMN) and hidden through `marketplace.hide_review`.
14. Money retries (D-17): seller payouts and refunds retry once, then a `MoneyRetryRequest`.
15. Marketplace purchases may use cards or PayPal through the payment provider (investments may not, D-37); the 10% marketplace fee and per-run fees are kept (confirmed 2026-12-02).

## 8. Draft public interface

Routes are under `/api/v1` unless they start with `/health`, `/internal`, `/ws` or `/v1` (AI service). Conventions are in `02-implementer-instructions.md`.

- `GET /marketplace/listings?q=&category=&price_min=&price_max=&min_rating=&delivery=&sort=`, `GET /marketplace/listings/{id}`
- `GET/POST /marketplace/seller/listings`, `GET/PATCH/DELETE /marketplace/seller/listings/{id}`, `POST /marketplace/seller/listings/{id}/submit`, `POST /marketplace/seller/listings/{id}/unpublish`, `GET /marketplace/seller/earnings`
- `POST /marketplace/listings/{id}/buy {startup_id?}`, `GET /marketplace/purchases`, `POST /marketplace/purchases/{id}/refund`
- `GET /marketplace/purchases/{id}/download`, `POST /marketplace/purchases/{id}/runs {inputs}`, `GET /marketplace/purchases/{id}/runs`
- `GET /marketplace/credits`, `POST /marketplace/credits/top-up {amount_minor, currency}`
- `POST /marketplace/listings/{id}/reviews`, `PATCH /marketplace/reviews/{id}`
- `GET /admin/marketplace/listings?status=`, `POST /admin/marketplace/listings/{id}/decision {decision: approve|reject|suspend, reason}`
- Events: `marketplace.listing_decision`, `purchase.completed`, `run.completed`, `run.failed`, `payout.sent`
- Python: `marketplace.hide_review(...)`, `marketplace.decide_purchase_dispute(...)`

## 9. Acceptance criteria

- [ ] Full lifecycle: list → review → buy → run/download → review → payout/refund.
- [ ] Balances (credits, seller payable, fees) equal postings.
- [ ] A failed run is not charged.
- [ ] Non-buyers cannot run or download.
- [ ] With charging off a buyer can buy and run an agent with no payment, and the monthly run quota is enforced.

## 10. Assumptions that apply

See `00-overview.md` §3: A-09, A-10, A-23, A-25. Rules in this file marked "(A)" are module-level assumptions filling a gap in the spec.
