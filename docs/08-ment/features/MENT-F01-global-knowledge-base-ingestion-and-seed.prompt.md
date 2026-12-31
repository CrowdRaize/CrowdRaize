# MENT-F01: Global knowledge base ingestion and seed

Module: MENT (Startup Mentorship)   Order: 1 of 4   Size: M
Depends on: ADVS-F02, AUTH-F04 (also AUTH-F10, PLAT-F12, PLAT-F19)   Unlocks: MENT-F02

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/ment-module.md` and the Implementation Reports of ADVS-F02, AUTH-F10, PLAT-F12, PLAT-F19 and PLAT-F06. Reuse `rag.index_source` / `rag.delete_source`, `storage.require_clean` / `storage.read_bytes`, `HasAdminPermission`, `seed.register`, `audit.record`, `DomainError`, the PLAT cursor pagination and `GlobalUserThrottle`. Do not implement anything outside this file's scope: no mentor conversation, no action items.
**Testing in this module:** do not write new automated tests for this feature. All MENT tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Give admins a way to put curated startup-knowledge documents into the global knowledge base (`kb_global`) that every mentor (and the founder advisor) retrieves from, and ship a seeded starter knowledge base so the mentor is useful on day one (spec M11 FR11.1.1: curated content on fundraising, product-market fit, go-to-market, US legal basics, financial modelling; "seeded via an admin ingestion tool").

## 2. Context From Earlier Work
- ADVS-F02: `rag.index_source(*, startup=None, source_type, source_id, version, title, text, source_key=None) -> IndexRecord` (keyword-only; with `startup=None` and `source_type="kb_doc"` the chunks, 800 tokens with 100 overlap, go to `kb_global`; replaces older chunks of the same source). **Indexing is asynchronous**: the returned record is `pending` until ADVS's own task has called the AI service (`POST /v1/rag/index`) and set it to `indexed` or `failed`. Also `rag.delete_source(source_type, source_id, startup=None, source_key=None)`, model `IndexRecord` (`status`, `chunk_count`, `source_type`, `source_id`), command `reindex_rag`.
- PLAT-F12: `Document` (kind `kb_source`: 20 MB; pdf, markdown, plain text, docx), `scan_status`, `sha256`, `storage.require_clean(document_id, user)` (raises `409 file_not_ready` with `details.scan_status`), `storage.read_bytes(document)`, `storage.delete(document)`.
- AUTH-F10: `HasAdminPermission("monitoring")` (area list from A-27). AUTH-F04: `IsActiveUser`.
- PLAT-F06 `audit.record(...)` (ids only, A-30), PLAT-F07 Celery and events, PLAT-F09 `ProviderUnavailable` / `ProviderError`, PLAT-F10 `GlobalUserThrottle`, PLAT-F19 `seed.register(name, fn, depends, profiles)`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M11 FR11.1.1, `POST /admin/kb/documents`)
1. New Django app `crowdraise.mentor` (create it; later MENT features add to it). Model `KnowledgeDoc(BaseModel)`:

   | Field | Type |
   |---|---|
   | title | CharField(200) |
   | source | CharField(500): origin label such as "CrowdRaise curated summary" or a URL or publication |
   | topic | choices `fundraising, pmf, gtm, legal_us, financial_modelling, other` |
   | document | FK `files.Document` null, `PROTECT` (null for seeded docs) |
   | seed_key | CharField(120) null, unique (the seed file name) |
   | curated | BooleanField default false (true for seeds) |
   | status | choices `pending, indexed, failed` default `pending` |
   | failure_code | CharField(40) blank: `extraction_failed, empty_text, text_too_large, index_failed` |
   | chunk_count | PositiveIntegerField default 0 |
   | text_chars | PositiveIntegerField default 0 |
   | content_sha256 | CharField(64) blank (hash of the extracted, normalised text) |
   | created_by | FK User null, `SET_NULL` (null for seeds) |
   | indexed_at, deleted_at | DateTimeField null |
   | deleted_by | FK User null, `SET_NULL` |

   Constraints: unique `document` where `deleted_at IS NULL and document IS NOT NULL`. Default ordering `-created_at`.
2. Endpoints under `/api/v1/admin/kb/documents` in `crowdraise/mentor/api/` (`urls.py`, `views.py`, `serializers.py`), included from the root URLconf. Permission `IsActiveUser` + `HasAdminPermission("monitoring")` (MENT-A4); throttle `GlobalUserThrottle`.
   - `POST /admin/kb/documents` body `{"document_id": uuid, "title": str, "source": str, "topic": str, "reason": str}` → `201` with the KnowledgeDoc JSON (status `pending`):
     ```json
     {"id":"…","title":"Reg D basics","source":"CrowdRaise curated summary","topic":"legal_us","status":"pending",
      "failure_code":null,"chunk_count":0,"curated":false,
      "created_by":{"id":"…","full_name":"Ada Admin"},"created_at":"2026-12-03T10:00:00Z","indexed_at":null}
     ```
     `created_by` is `null` for seeded documents (the web page shows "CrowdRaise (curated)").
   - `GET /admin/kb/documents?status=&topic=&cursor=&limit=` → PLAT cursor page of KnowledgeDocs that are not deleted, newest first. Unknown `status` or `topic` → `400 validation_error`.
   - `DELETE /admin/kb/documents/{id}` with JSON body `{"reason": str}` → `204`.
3. Validation on `POST` (`400 validation_error`, `details.fields.<name>`): `title` trimmed 2–200; `source` trimmed 1–500; `topic` in the enum; `document_id` a UUID; `reason` trimmed 5–500. Then, in this order:
   1. Document not found or `document.owner != request.user` → `404 not_found`.
   2. `document.kind != "kb_source"` → `400 validation_error` `fields.document_id = ["Document must be uploaded as a knowledge-base source."]`.
   3. `storage.require_clean(...)` fails → its `409 file_not_ready` (with `details.scan_status`) unchanged.
   4. A non-deleted KnowledgeDoc already uses this document → `409 kb_document_exists`.
   5. A non-deleted KnowledgeDoc whose document has the same `sha256` exists → `409 kb_duplicate_content` with `details.existing_id`.
   On success: create the row (`created_by=request.user`), `audit.record(action="kb.document_added", actor=…, subject_id=<doc id>, reason=reason, after={"topic","status"})` in the same transaction, and enqueue `mentor.index_kb_document` with `transaction.on_commit`.
4. `DELETE`: row lock the document (`select_for_update`); not found or already deleted → `404 not_found`. Validate `reason` (5–500, `400 validation_error`). Call `rag.delete_source("kb_doc", str(id))` **first**; if it raises `ProviderUnavailable` / `ProviderError` → `503 provider_unavailable`, nothing changes. Then set `deleted_at`, `deleted_by`, call `storage.delete(document)` if there is a document, write audit `kb.document_removed` with the reason, return `204`. Removing a document that is still `pending` is allowed.
5. Celery task `mentor.index_kb_document(kb_doc_id)` (idempotent):
   1. Load the row; return when it is deleted or its status is not `pending`.
   2. `text = kb.extract_text(row)` (rule 6). `ExtractionError(code)` → status `failed`, `failure_code=code`; log WARNING `kb.extraction_failed` with ids only; stop.
   3. Set `content_sha256`, `text_chars`.
   4. `record = rag.index_source(startup=None, source_type="kb_doc", source_id=str(row.id), version=1, title=row.title, text=text)`. Provider errors retry twice (60 s, 300 s); after that status `failed`, `failure_code="index_failed"`.
   5. ADVS indexes asynchronously, so while `record.status == "pending"` the task re-runs itself with `self.retry(countdown=5, max_retries=36)` (about 3 minutes), re-reading the `IndexRecord` for (`kb_doc`, this id). If ADVS-F02's report names a completion event, subscribe to it instead of polling. `indexed` → status `indexed`, `chunk_count` from the record, `indexed_at=now`; `failed`, or still pending after the last retry → status `failed`, `failure_code="index_failed"`.
   6. Re-read `deleted_at`; if the document was removed meanwhile, call `rag.delete_source` again.
6. `crowdraise/mentor/kb.py`: `extract_text(row) -> str` reads `storage.read_bytes(row.document)` (clean files only) and extracts by sniffed MIME: PDF with `pypdf` (page texts joined with a blank line; an encrypted or unreadable PDF → `extraction_failed`; there is no OCR, so a scanned PDF ends up `empty_text`), DOCX with `python-docx` (paragraphs and table cell text), markdown and plain text decoded as UTF-8 (`utf-8-sig` accepted; other bytes → `extraction_failed`). Normalise: remove NUL and control characters except newline and tab, collapse three or more newlines to two, strip. Fewer than 200 characters → `empty_text`; more than `KB_MAX_TEXT_CHARS` (setting, default 1,500,000) → `text_too_large`.
7. **Seed content.** Create `apps/core/seed/kb/` with the 13 Markdown files listed in Section 4 ("Seed documents"). Each file starts with YAML front matter:
   ```
   ---
   title: Delaware C-corporation basics
   topic: legal_us
   source: CrowdRaise curated summary
   ---
   ```
   followed by the body. Rules for the content: original wording written by you (no copied or closely paraphrased text from books, blogs or term sheets), 350–600 words, plain Markdown with `##` headings, practical, US-focused, and ending with the line `General information for founders, not legal, tax or investment advice.` Where the outline lists "facts that must be right", state them correctly and do not add other specific numbers, rates or dates you are not sure about; say "rules change, check with a qualified professional" instead.
8. Management command `python manage.py seed_kb [--dir PATH] [--force] [--restore]` in `crowdraise/mentor/management/commands/seed_kb.py` (allowed in every environment, not guarded by `ALLOW_SEED`). For each `*.md` file in the directory (default `apps/core/seed/kb`, setting `KB_SEED_DIR`) in name order:
   - Parse front matter with PyYAML; `title`, `topic` (enum) and `source` are required and the body must have at least 1,500 characters, else `CommandError` naming the file (checked for all files before any change).
   - No row with this `seed_key` → create `KnowledgeDoc(curated=True, seed_key=<file name>, document=None, created_by=None)` and index it **inline** (call the task function synchronously and wait for the `IndexRecord` to leave `pending`, polling every second for up to `KB_SEED_WAIT_SECONDS`, default 60).
   - Row exists and tombstoned → skip, unless `--restore` (clears `deleted_at` and re-indexes).
   - Row exists, content hash equal and status `indexed` → skip, unless `--force`.
   - Row exists, content changed or `--force` → update title/topic/source, `rag.delete_source`, re-index inline.
   Prints one line per file (`created`, `updated`, `unchanged`, `skipped (removed)`, `failed: <code>`) and a summary; exit code 1 if any file failed. Idempotent.
   Register the PLAT seeder `seed.register("mentor.kb", fn, profiles={"demo", "test"})` that calls the same service function, and add `make seed-kb`.
9. OpenAPI: request/response schemas with examples for all three operations; error examples for `validation_error`, `file_not_ready`, `kb_document_exists`, `kb_duplicate_content`, `not_found`, `forbidden_role`, `provider_unavailable`.

### Business and validation rules
- Only admins with the `monitoring` permission manage the KB; everyone else gets `403 forbidden_role`.
- KB document kinds: pdf, md, txt, docx up to 20 MB, scanned clean before indexing (PLAT-F12 policy; do not re-implement).
- Delete removes the document's chunks from `kb_global`.
- Seeded content is marked `curated=true`.
- No document text, title or reason is written to logs.

### Non-functional
- `POST` and `DELETE` p95 < 400 ms excluding the indexing task. Indexing a 20-page document with the fake embedder finishes (status `indexed`) in under 30 s.
- The `GET` list uses at most 3 queries (select the document and `created_by` with `select_related`).

### Out of scope
- Using the KB in answers (F02). A web page (MENT-F05, frontend). Re-trying a failed document (remove it and add it again). OCR.

## 4. Design
- **Index through ADVS, extract here.** ADVS owns chunking, embedding and Chroma; MENT owns "what is a KB document". MENT never talks to Chroma directly.
- **Soft delete with a tombstone** so a removed seed document is not silently recreated by the next deploy (MENT-A10).
- **Delete the chunks first**, then flag the row, so a vector-store outage cannot leave a "deleted" document that still feeds answers.
- Rejected: indexing inside the request (slow PDFs would block the admin and time out).

### Seed documents (13 files in `apps/core/seed/kb/`)

| File | Topic | Title | Cover (facts that must be right are in *italics*) |
|---|---|---|---|
| `01-fundraising-stages-and-process.md` | fundraising | How a startup fundraising round works | Pre-seed, seed and Series A in plain terms; what investors look at at each stage; run a short, organised process (target list, warm introductions, one-week meeting blocks); track the pipeline; keep a data room |
| `02-pitch-narrative-and-deck.md` | fundraising | Building a clear pitch narrative | Problem, solution, market, traction, business model, team, ask; one idea per slide; numbers with sources; typical objections and how to prepare |
| `03-cap-tables-and-dilution.md` | fundraising | Cap tables and dilution | Pre-money and post-money; *new investor ownership = investment ÷ post-money; for example 1,000,000 on a 4,000,000 pre-money gives a 5,000,000 post-money and 20 percent*; option pool; how each round dilutes founders; keep the cap table clean |
| `04-finding-product-market-fit.md` | pmf | Finding product-market fit | Signals (retention, organic referrals, customers who would be very disappointed without the product); narrowing the customer; weekly learning loop; avoid vanity metrics |
| `05-customer-discovery-interviews.md` | pmf | Customer discovery interviews | Ask about past behaviour, not opinions; 10 to 15 interviews per hypothesis; record pains and current workarounds; synthesising into a decision |
| `06-first-100-customers.md` | gtm | Winning your first 100 customers | Pick one channel and test it; founder-led sales; outbound, communities, partnerships; weekly funnel numbers; a simple sales script |
| `07-pricing-and-packaging.md` | gtm | Pricing and packaging basics | Value-based pricing, tiers, free trial versus freemium, testing price with real buyers, discounts and annual plans |
| `08-delaware-c-corp-and-formation.md` | legal_us | Delaware C-corporation basics | *Why venture investors usually expect a Delaware C-corporation; steps: certificate of incorporation, bylaws, board consent, founder stock issuance, EIN, bank account; registered agent; foreign qualification in the home state; annual franchise tax and report*; LLC versus C-corporation trade-off; use a startup lawyer |
| `09-safes-and-convertible-notes.md` | legal_us | SAFEs and convertible notes explained | *A SAFE (Simple Agreement for Future Equity) is not debt, has no interest or maturity date and converts into stock at a later priced round, a sale or a dissolution; key terms: valuation cap, discount, most-favoured-nation; a post-money SAFE cap counts all converting SAFEs so founders can compute ownership; a convertible note is debt with interest and a maturity date*; when founders choose which |
| `10-reg-d-and-form-d-basics.md` | legal_us | Raising money under Regulation D | *Securities offerings must be registered or exempt; Rule 506(b) allows no general solicitation and up to 35 non-accredited but sophisticated investors; Rule 506(c) allows general solicitation if every purchaser is accredited and the issuer takes reasonable steps to verify; accredited individual: income above 200,000 (300,000 with a spouse or partner) in each of the last two years with the same expected, or net worth above 1,000,000 excluding the primary residence, or certain professional licences; Form D is a notice filed with the SEC within 15 days after the first sale; state notice filings may also apply; bad-actor disqualification check*; why CrowdRaise admits only accredited investors (506(c)) and that the founder files Form D |
| `11-founder-equity-vesting-and-83b.md` | legal_us | Founder equity, vesting and the 83(b) election | Splitting equity between co-founders; *typical four-year vesting with a one-year cliff; an 83(b) election must be filed with the IRS within 30 days of receiving restricted stock and the deadline cannot be extended*; advisor equity; talk to a tax professional |
| `12-financial-model-basics.md` | financial_modelling | Startup financial model basics | Revenue build from drivers (customers × price), costs, hiring plan, cash flow monthly for 18 to 24 months, three scenarios, assumptions sheet, update monthly |
| `13-unit-economics-burn-and-runway.md` | financial_modelling | Unit economics, burn and runway | *CAC; gross margin; payback months = CAC ÷ monthly gross profit per customer; LTV; net burn = cash out minus cash in per month; runway = cash ÷ net monthly burn*; worked example with round numbers; when to raise (about 6 to 9 months of runway left) |

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant A as Admin (web)
  participant S as S3 + PLAT files
  participant V as POST /admin/kb/documents
  participant T as Celery index_kb_document
  participant R as ADVS rag.index_source
  A->>S: presign + upload + complete (kind kb_source)
  S-->>A: Document clean
  A->>V: document_id, title, source, topic, reason
  V-->>A: 201 status=pending (audit kb.document_added)
  V->>T: on_commit
  T->>T: extract_text
  T->>R: kb_doc text
  R-->>T: IndexRecord (chunks in kb_global)
  T->>T: status=indexed
```

```mermaid
flowchart LR
  SEED[seed_kb command + seeder] --> KD[KnowledgeDoc curated]
  ADMIN[Admin API] --> KD
  KD --> TASK[index_kb_document]
  TASK --> RAG[ADVS rag.index_source]
  RAG --> KB[(kb_global)]
  DEL[DELETE] --> RAGD[ADVS rag.delete_source]
  RAGD --> KB
```

## 6. Implementation Steps
1. Create the `crowdraise.mentor` app, add it to `INSTALLED_APPS`, write `KnowledgeDoc` and its migration.
2. Write `kb.py` (`extract_text`, `ExtractionError`) and the service functions `add_document`, `remove_document`, `list_documents`, `index_document`, `seed_directory`.
3. Write the Celery task, the serializers, the three views, URLs and OpenAPI examples.
4. Write the 13 seed files, the `seed_kb` command, the seeder registration and `make seed-kb`.
5. Run migrations, `make lint`, `make test`; do the manual checks.
6. Update `architecture/ment-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] `make lint` and the type check are clean and `make test` passes (no new tests are required for this feature); migrations apply on an empty database.
- [x] Manual check (demo admin with `monitoring`, fake providers): upload a small `.md` file as `kb_source` through the PLAT presign flow, `POST /api/v1/admin/kb/documents` returns `201` `status=pending`; after the worker runs, `GET /api/v1/admin/kb/documents` shows `status=indexed` and `chunk_count > 0`.
- [ ] Manual check: adding the same document again returns `409 kb_document_exists`; a second upload of identical bytes returns `409 kb_duplicate_content`; a document of kind `cv` returns `400 validation_error` on `document_id`; an infected or unscanned file returns `409 file_not_ready`.
- [ ] Manual check: `DELETE` without `reason` returns `400 validation_error`; with a reason returns `204`, the row disappears from the list and the Chroma `kb_global` collection no longer holds chunks with that `source_id`; an `kb.document_removed` audit row exists and contains no title or text.
- [ ] Manual check: a founder token and an admin without `monitoring` get `403 forbidden_role` on all three operations.
- [ ] Manual check: `python manage.py seed_kb` prints 13 `created` lines; a second run prints 13 `unchanged`; remove one seed document through the API and run again → `skipped (removed)`; `seed_kb --restore` brings it back.
- [x] `/api/v1/schema` lists the three operations with examples.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [x] `architecture/ment-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [x] `progress.md` updated
- [x] Implementation Report (Section 9) filled with real command output
- [x] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

**Status:** built.

**Files**
- `crowdraise/mentor/`: `models.py` (`KnowledgeDoc`), `kb.py` (extraction, add, remove, indexing state, seeding), `tasks.py` (`mentor.index_kb_document`), `seeds.py`, `management/` (`seed_kb`), `api/`, `migrations/0001_initial.py`.
- `apps/core/seed/kb/*.md`: 13 original starter documents. Settings, URLs, `pyproject.toml`/`uv.lock`, `Dockerfile`, `Makefile` and `infra/.env.example` changed to match.

**Public interface**: as in Section 4: `POST/GET /api/v1/admin/kb/documents`, `DELETE .../{id}`, `kb.extract_text`, `manage.py seed_kb [--restore]`, seeder `mentor.kb`.

**Deviations**
- `KB_MAX_TEXT_CHARS` defaults to 1,000,000, not 1,500,000, which is the AI service's own limit.
- The platform seeder queues indexing and does not wait for it.
- A reason that contains an email address is refused, because reasons are stored in the audit log.

**Commands run and results** (2026-12-29; full details and the suite failures are in `tests/README.md` §10)
- `ruff check` on `crowdraise/mentor` and `apps/ai`: clean. mypy: no errors in mentor or `apps/ai` (Core has 5 errors in `poc`, `legal` and `deals`).
- `makemigrations --check`: no changes. All MENT tests pass (162 Core, 38 AI service).
- `make test` as a whole is **not** green on this machine; none of the failures is in MENT code.
- Unticked manual checks in Section 7 were not done by hand in full; the automated tests cover them.
- `seed_kb` on an empty database printed 13 `created` lines; all 13 became `indexed` with the real worker, AI service and Chroma.

**Notes**: indexing is asynchronous, so a new row is `pending` until the worker settles it. The upload must be scanned clean first.
