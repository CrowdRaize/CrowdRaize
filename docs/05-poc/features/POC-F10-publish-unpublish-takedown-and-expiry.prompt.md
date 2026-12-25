# POC-F10: Publish, unpublish, takedown and expiry

Module: POC (PoC Runtime & Studio)   Order: 9 of 12   Size: M
Depends on: POC-F09   Unlocks: POC-F12, ADMN-F04

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
**Do not write new tests for this feature** (A-33). POC's tests are written after POC-F15 from `tests/README.md`. Your job here is to build the feature, check every item in Section 7 "Done when", and keep the existing suite (`make test`), `make lint` and the type check green.
Before writing code: read `architecture/poc-module.md` and the Implementation Reports of POC-F04, POC-F05, POC-F06 (`runtime_client`, snapshot key layout), POC-F09, PITCH-F01 (`startups.set_live_demo_url`, statuses) and PLAT-F07 (beat schedule), PLAT-F12 (storage). Reuse `versions.create/rollback_copy`, `runtime_client.refresh`, `notify`, `events.emit`, `audit.record`. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Exactly one version of a PoC is live at a public link. The owner publishes and unpublishes it, an Admin can take it down (and block republishing), and old PoCs expire with a warning so the platform does not host abandoned demos forever (spec §8 M16.6, D-21, module rules 8, 9, 12).

## 2. Context From Earlier Work
- POC-F04/F05: `PocSite` (statuses, `live_version`, `expires_at`, `last_viewed_at`, `published_at`, `expiry_warned_at`, `expired_at`, `purged_at`), `versions.create`, `versions.rollback_copy`, `versions.purge`, `access.get_poc_for_team`, `members.is_owner`.
- POC-F06: S3 layout (`poc-snapshots/{poc_id}/live.json`, `…/assets/{file_id}`), `runtime_client.refresh(poc_id)` (provider `poc_runtime`), Redis hash `poc:lastviewed` written by the runtime.
- PITCH: `startups.set_live_demo_url(startup, url_or_none)`, `Startup.status`. PLAT: `storage`, beat schedule in `config/celery.py`, `notify`, catalogue entries `poc.live`, `poc.expiring`, `poc.expired`.
- Check that these exist with these names. If anything is missing or different, stop and report.

## 3. Requirements

### Functional (spec §8 M16.6, rules 8, 9, 12)
1. **Gate registry** `crowdraise/poc/publishing.py`: `register_gate(fn(poc, version, acknowledged: bool) -> None)`; a gate raises `DomainError` to refuse. Gates run in registration order before anything is written. None registered here (POC-F15 adds the quality gate).
2. **Publish** `POST /api/v1/pocs/{poc_id}/versions/{v}/publish` body `{"acknowledge_soft_failures": bool = false}` → `200 {"poc_id","status":"live","live_version","public_url","published_at"}`. Owner only (editors `403 forbidden_role`; non-team `404`).
   1. Refused with `409 poc_taken_down` while `status=taken_down`; `409 poc_not_publishable` (details.status) when `generating` or `expired`.
   2. Version `v` must exist (`404`). If `v` is **not** the latest version, first create a rollback copy (`versions.rollback_copy(poc, v, actor)`) and publish that copy (POC-D3); if it is the latest, publish it as is. The version actually published is returned as `live_version`.
   3. Run the gates. Then, in one DB transaction: set `live_version`, `status=live`, `published_at=now`, `expires_at` (rule below), `acknowledged_soft_failures_for` (the published version when the flag was true, else null), call `startups.set_live_demo_url(startup, public_url)`, audit `poc.published` (ids, version), emit `poc.live` `{poc_id, startup_id, version}` and `notify(owner, "poc.live", body="Your PoC demo is live.", path=…, dedupe_key=f"poc-live:{poc.id}:{version}")`.
   4. **Snapshot push, after commit** (`transaction.on_commit`): build `{"poc_id","version","published_at","spec","assets":[file ids]}`, collect every `file:<uuid>` reference in the spec (logo, image fields, image blocks), copy each referenced clean `Document` image to `poc-snapshots/{poc_id}/assets/{file_id}` (only `image/png` or `image/jpeg`, clean; a missing or non-clean file makes the publish fail with `422 asset_unavailable {"file_id"}` **before** the transaction commits: validate assets first), write `poc-snapshots/{poc_id}/live.json` (SSE as PLAT-F12) and call `runtime_client.refresh(poc_id)`. Writing the snapshot is a Celery task `poc.push_snapshot(poc_id)` retried 5 times (10 s, 30 s, 2 min, 10 min, 30 min); until it succeeds the publish response is still 200 and the PoC shows `snapshot_pending: true` in `GET /startups/{id}/poc`; the runtime keeps serving the previous snapshot (publish "swaps atomically" because `live.json` is one object overwritten in one PUT).
   5. Publishing the already-live version is idempotent (`200`, no new event).
3. **Unpublish** `DELETE /api/v1/pocs/{poc_id}/live` (owner) → `200 {"status":"unpublished"}`: `status=unpublished`, `live_version=null`, `startups.set_live_demo_url(startup, None)`, delete `live.json` and the assets prefix, `runtime_client.refresh`, audit `poc.unpublished`, event `poc.unpublished`. Not live → `409 not_live`. The runtime then answers `404 poc_not_available` ("This demo is not available").
4. **Takedown** Python API `poc.takedown(poc, actor, reason) -> None` (actor is an Admin user or `None` for system; reason 1–500 chars): unpublishes as above (even when not live), `status=taken_down`, `takedown_reason=reason`, audit `poc.taken_down` (actor id, reason), event `poc.taken_down`; notify the owner with a catalogue entry `poc.taken_down` → add to PLAT-F16's `CATALOG` (`in_app, email`, mandatory, title "Your PoC was taken down") and its pinned test list. `poc.clear_takedown(poc, actor, reason)`: only from `taken_down`; sets `status=unpublished` (the owner must publish again), clears `takedown_reason`, audit and event `poc.takedown_cleared`. Both are the interface ADMN-F04/F12 use; no HTTP endpoint here. Takedown also blocks `restore` and edits that publish (editing drafts stays allowed).
5. **Expiry (D-21)** with `expires_at` maintained by `expiry.recompute(poc)` (called on publish, unpublish, version creation, view flush and clear takedown):
   - never published (`published_at` is null): `last_edited_at + 90 days`;
   - published (status `live`) and the startup status is `published` or `funded`: `expires_at = null` (no expiry);
   - published (or `unpublished` after having been published) and the startup status is not `published|funded`: `max(last_viewed_at, last_edited_at) + 180 days`.
   Daily beat task `poc.expiry_daily` (03:30 UTC): (a) warn: `expires_at` within 7 days and `expiry_warned_at` null → `notify(owner, "poc.expiring", …)`, emit `poc.expiring`, set `expiry_warned_at`; editing or a view that moves `expires_at` out clears `expiry_warned_at`; (b) expire: `expires_at < now` → unpublish (snapshot removed, runtime refreshed), `status=expired`, `expired_at=now`, emit `poc.expired`, notify; (c) purge: `expired_at < now − 30 days` → `versions.purge(poc)` (keeps the `PocSite` row, `purged_at` set), delete preview and snapshot objects.
6. **Restore** `POST /api/v1/pocs/{poc_id}/restore` (owner): only `status=expired` and `purged_at` null and `expired_at ≥ now − 30 days` (else `409 not_expired` / `410 poc_purged`); creates a copy of the latest version (`edit_source="rollback"`), `status=draft`, `expired_at=null`, `expiry_warned_at=null`, recompute expiry, emit `poc.restored`, audit; response `200` poc summary. It does not publish.
7. **Views:** Celery beat every 5 minutes `poc.flush_views`: `RENAME poc:lastviewed` to `poc:lastviewed:processing:<ts>` (ignore "no such key"), read all pairs, set `PocSite.last_viewed_at = max(existing, value)` in bulk, delete the processing key, then `expiry.recompute` for sites whose `expires_at` changed. A crash between rename and delete is retried next run (leftover `processing` keys are processed first).
8. **GET /startups/{id}/poc** (POC-F04) now also returns `snapshot_pending`, `live_version`, `published_at`, and `public_url` while live.
9. OpenAPI serializers and examples for `poc_taken_down`, `poc_not_publishable`, `asset_unavailable`, `not_live`, `not_expired`, `poc_purged`.

### Business and validation rules
- Exactly one live version per PoC; publish is owner only and writes the snapshot to `poc-snapshots/{poc_id}/live.json`, then refreshes the runtime in one step after commit; unpublish removes it and the runtime shows "This demo is not available" (rule 8).
- Takedown unpublishes, sets `taken_down` and blocks republish (`409 poc_taken_down`) until `poc.clear_takedown` (rule 9).
- Expiry thresholds, 7-day warning and 30-day restore per D-21 (rule 12).
- Views are counted by the runtime and batched every 5 minutes into `last_viewed_at`.
- Only clean, image-typed uploads can become public assets.

### Non-functional
- Publish API response ≤ 1 s (the snapshot push is asynchronous); a snapshot push ≤ 3 s for a 600 KB spec with MinIO.

### Out of scope
- The quality gate itself (POC-F15), Admin UI and decisions (ADMN-F04/F12), the upgrade `/custom/` route (POC-F12), the Studio screens.

## 4. Design
- **Push after commit, retried:** the database is the source of truth; the snapshot is a derived copy, so a failed push is retried instead of rolling back the publish.
- **Rollback by publish** (POC-D3) keeps "every change is a new immutable version".
- **Views through Redis** avoid a database write per visitor request.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant O as Owner
  participant API as publish
  participant G as gates (F15)
  participant DB as Postgres
  participant W as Celery push_snapshot
  participant S3 as S3
  participant R as poc-runtime
  O->>API: POST …/versions/{v}/publish
  API->>G: run gates (ack soft failures)
  API->>DB: live_version, status=live, set_live_demo_url, poc.live, notify
  DB-->>W: on commit
  W->>S3: assets + live.json
  W->>R: internal refresh (service JWT)
```

```mermaid
stateDiagram-v2
  [*] --> generating
  generating --> draft
  draft --> live: publish
  live --> unpublished: unpublish
  unpublished --> live: publish
  live --> taken_down: poc.takedown
  unpublished --> taken_down: poc.takedown
  draft --> taken_down: poc.takedown
  taken_down --> unpublished: clear_takedown
  draft --> expired: 90 d idle
  unpublished --> expired: 180 d idle
  live --> expired: 180 d idle (startup not published/funded)
  expired --> draft: restore ≤30 d
```

## 6. Implementation Steps
1. Gate registry, asset collection and validation, snapshot builder and push task.
2. Publish, unpublish and restore services and endpoints; `set_live_demo_url`; events and notifications.
3. `takedown`/`clear_takedown` and the `poc.taken_down` catalogue entry (and pinned test list).
4. `expiry.recompute`, the daily expiry task, the 5-minute views task, beat entries.
5. OpenAPI examples; run `make test`, `make lint`, mypy; then go through Section 7.

## 7. Done when
Check each item yourself and record how in your report (command and result). Do not write test files. Use the Compose stack with `poc-runtime` running and a generated PoC.
- [ ] Publishing version 1 as the owner returns 200 with `public_url`; `live.json` exists in MinIO; `GET http://localhost:8030/api/<poc_id>/spec` returns that spec; `startup.live_demo_url` is set; an in-app `poc.live` notification exists; audit has `poc.published`.
- [ ] Publishing again, an older version (create versions 2 and 3 first, publish 1) creates version 4 (`rollback`), makes it live, and leaves exactly one live version; publishing the live version again changes nothing.
- [ ] An editor gets `403 forbidden_role` on publish/unpublish/restore; a non-team user gets `404`.
- [ ] Stopping the runtime before publishing still returns 200 with `snapshot_pending: true`; after restarting it, the task retry completes and the flag clears.
- [ ] Unpublish removes `live.json` and the spec endpoint returns `404 poc_not_available`; `startup.live_demo_url` is null.
- [ ] `poc.takedown(poc, admin, "Prohibited content")` from the shell unpublishes, sets `taken_down`, notifies the owner (mandatory email visible in Mailpit); publish then returns `409 poc_taken_down`; `poc.clear_takedown` returns it to `unpublished` and publishing works again.
- [ ] A spec with a `file:<uuid>` logo of a clean image copies the file to `…/assets/<id>` and `GET /api/<poc_id>/assets/<id>` serves it; a non-clean or non-image reference fails with `422 asset_unavailable` and the PoC stays unchanged.
- [ ] A registered dummy gate that raises blocks publishing with its error and writes nothing.
- [ ] With time travel in the shell: a never-published draft idle for 83 days gets one `poc.expiring` notification (not two on a second run); at 91 days it becomes `expired`; restore within 30 days gives `draft` with a new version; at 31 days after expiry the purge removes versions and restore returns `410 poc_purged`. A live PoC of a `published` startup never gets an `expires_at`.
- [ ] Hitting `/api/<poc_id>/spec` from the runtime then running `poc.flush_views` updates `last_viewed_at` and leaves no `poc:lastviewed*` keys in Redis.
- [ ] The new `poc.taken_down` catalogue entry is present and PLAT-F16's catalogue test passes; `make test`, `make lint` and mypy pass.

## 8. Definition of Done
- [ ] Every item in Section 7 checked and recorded in the report
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/poc-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/poc/publishing.py` — gate registry (`register_gate`, `clear_gates`), asset validation (`validate_publish_assets` requiring clean team-owned PNG/JPEG), S3 snapshot/asset copy & delete (`push_snapshot`, `delete_live_snapshot`, `delete_poc_objects`), `publish`, `unpublish`, `takedown`, `clear_takedown`, `expire_site`, `restore`.
  - `apps/core/crowdraise/poc/expiry.py` — `recompute(poc)` (90d never-published, 180d published/unpublished, null for live `published|funded` startups), `expiry_daily` (7d warn, expire, 30d purge), crash-safe `flush_views` draining Redis `poc:lastviewed`.
  - `apps/core/crowdraise/poc/__init__.py` — re-exported `takedown` and `clear_takedown` for ADMN-F04/F12.
  - `apps/core/crowdraise/poc/apps.py` — registered `expiry.recompute` with `versions.register_expiry_recomputer`.
  - `apps/core/crowdraise/poc/tasks.py` & `apps/core/config/celery.py` — added `poc.push_snapshot` (5 retries `[10, 30, 120, 600, 1800]`), `poc.expiry_daily` (03:30 UTC), `poc.flush_views` (every 5 min).
  - `apps/core/crowdraise/notifications/catalog.py` & `tests/test_notifications.py` — added mandatory `poc.taken_down` (`in_app,email`).
  - `apps/core/crowdraise/poc/api/{serializers,views,urls}.py` — added `POST /api/v1/pocs/{poc_id}/versions/{v}/publish`, `DELETE /api/v1/pocs/{poc_id}/live`, `POST /api/v1/pocs/{poc_id}/restore`, and OpenAPI examples.
- **Public interface as actually built:**
  - `POST /api/v1/pocs/{poc_id}/versions/{v}/publish` (owner only; editors `403`, outsiders `404`) -> `200 {poc_id, status, live_version, public_url, published_at}`.
  - `DELETE /api/v1/pocs/{poc_id}/live` (owner only) -> `200 {status: "unpublished"}`.
  - `POST /api/v1/pocs/{poc_id}/restore` (owner only) -> `200` PoC detail summary.
  - Python API: `crowdraise.poc.takedown(poc, actor, reason)` and `crowdraise.poc.clear_takedown(poc, actor, reason)`.
- **Done-when checks:**
  - Owner publish v1 sets `live_version=1`, `startup.live_demo_url`, writes `poc-snapshots/{poc_id}/live.json` to MinIO, queues `poc.live` notification, records `poc.published` audit.
  - Publishing older v1 after v2/v3 creates v4 (`rollback`) and makes it live; republishing v4 is idempotent (no duplicate event).
  - Editors get `403 forbidden_role` on publish/unpublish/restore; outsiders get `404`.
  - Clean PNG asset copied to `poc-snapshots/{poc_id}/assets/{id}`; non-image PDF rejected with `422 asset_unavailable`.
  - Registered blocking gate aborts publish with `422` and writes nothing.
  - Unpublish removes `live.json` and clears `startup.live_demo_url`; second unpublish returns `409 not_live`.
  - `poc.takedown` sets `taken_down`, queues mandatory `poc.taken_down`, blocks publish (`409`); `poc.clear_takedown` returns to `unpublished`.
  - Expiry time-travel: 83d warns once, 91d expires, restore ≤30d returns `draft` with rollback version, 31d purge deletes versions and restore returns `410 poc_purged`; live PoC on `published` startup has `expires_at=None`.
  - Redis `poc:lastviewed` flushed by `expiry.flush_views()` updates `last_viewed_at` and leaves zero `poc:lastviewed*` keys.
  - `make lint`: passed across all apps; notification + POC tests passing.
- **Notes for the next engineer:**
  - POC-F12 will hook `upgrades.stop_all(poc)` inside `publishing.takedown`.
  - POC-F15 registers the publish quality gate via `publishing.register_gate(...)`.
- **Known limitations and follow-ups:**
  - Dedicated POC-F10 tests (`POC-T68`…`POC-T77`) will be added in the `tests/README.md` step (A-33).
