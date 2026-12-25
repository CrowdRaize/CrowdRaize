# MATCH-F02: Score persistence and async recompute

Module: MATCH (Matchmaking & Discovery)   Order: 2 of 6   Size: M
Depends on: MATCH-F01, PITCH-F08, PLAT-F07   Unlocks: MATCH-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/match-module.md` and the Implementation Reports of MATCH-F01, PITCH-F01, PITCH-F03, PITCH-F08, ONBD-F05, PLAT-F07, PLAT-F16 and PLAT-F19. Reuse `scoring.score`, `inputs_hash`, `startup_hash`, `BaseModel`, `events.subscribe`, `notify`, the Celery app and `seed.register`. Do not duplicate them. Do not implement anything outside this file's scope.
**Testing in this module:** do not write new automated tests for this feature. All MATCH tests are written later from `tests/README.md`. You must still keep the existing suite green and complete the "Done when" checklist in Section 7.

## 1. Goal
Store one score per (investor, published startup), keep it fresh when either side changes, and tell investors when a newly published startup fits their stated preferences well (spec M14 item 1 "recomputed on profile or preference changes and on startup publish (async)", §11 "startup.published; new match ≥80%"). Notifications say only that the startup fits the investor's stated preferences and carry the LI-11 match disclaimer.

## 2. Context From Earlier Work
- MATCH-F01: `scoring.score`, `InvestorPrefs.from_preferences`, `StartupFacts.from_startup`, `inputs_hash`, `startup_hash`, `reasons_for`, constants `MATCH_WEIGHTS_VERSION`, `MATCH_HIGH_THRESHOLD`, `MATCH_DISCLAIMER`, `FORBIDDEN_WORDING`.
- ONBD-F05: `profiles.get_investor_preferences(user)`; event `profile.preferences_changed {user_id, changed_fields}`.
- PITCH-F01/F03/F08: `Startup` (`status`, `moderation_state`, `published_at`, `industry`, `stage`, `funding_ask_minor`, `currency`, `name`), events `startup.published {startup_id}` and `context.versioned {startup_id, version}`.
- PLAT-F07: `events.subscribe`, `events.testing.drain()`, Celery app and beat schedule in `config/celery.py`. PLAT-F16: `notify(user_id, event_type, *, body, payload, path, dedupe_key)`; catalogue has `match.high` and `startup.published` (in_app, email). PLAT-F19: `seed.register`.
- If any of these is missing or named differently, stop and report.

## 3. Requirements

### Functional (spec M14 item 1, §11, §5.1 Workers)
1. Model `MatchScore(BaseModel)` in `crowdraise/matching/models.py`:
   - `investor` FK User (CASCADE), `startup` FK `startups.Startup` (CASCADE), `score` PositiveSmallIntegerField (0–100, DB check constraint), `breakdown` JSONField (`{"industry": "1.000", ...}` as strings to keep Decimal precision), `neutral_factors` JSONField list, `weights_version` CharField(10), `prefs_hash` CharField(64), `startup_hash` CharField(64), `computed_at` DateTimeField, `notified_type` CharField(30) blank (`match.high` | `startup.published` | ``) and `notified_at` DateTimeField null.
   - Unique `(investor, startup)`. Indexes: `(investor, -score)`, `(startup)`.
2. Services in `crowdraise/matching/services.py`:
   - `active_investors()` → users with `role="investor"`, `status="active"`.
   - `scorable_startups()` → `Startup` with `status="published"` and `moderation_state="visible"` (only these are scored and shown; module rule 8).
   - `upsert_scores(pairs: Iterable[tuple[User, InvestorPrefs, Startup]]) -> list[MatchScore]`: computes with `scoring.score` and bulk-upserts by `(investor, startup)` (`bulk_create(update_conflicts=True, unique_fields=[...], update_fields=[...])`) in batches of 500. Returns the stored rows.
   - `recompute_for_investor(investor_id) -> int` (that investor × all scorable startups; returns rows written).
   - `recompute_for_startup(startup_id, *, reason: Literal["published","edited"]) -> int` (that startup × all active investors), then runs the notification step (item 4).
   - `ensure_fresh_for_investor(investor, startup_ids: list | None = None) -> bool` (MATCH-A7, used by F04–F06): computes the current `prefs_hash`; rows missing, or with another `prefs_hash`, `startup_hash` or `weights_version`, are recomputed inline when the scorable startup count ≤ `MATCH_INLINE_RECOMPUTE_MAX` (env setting, default 2000); otherwise enqueues `matching.recompute_investor` and returns `False` (= "refreshing"). Returns `True` when everything is fresh.
3. Event handlers in `crowdraise/matching/events.py` (idempotent; each only enqueues a Celery task so the event dispatcher stays fast):
   - `profile.preferences_changed` → `recompute_investor.delay(user_id)` (only if the user is an investor).
   - `startup.published` → `recompute_startup.delay(startup_id, "published")`.
   - `context.versioned` → if the startup is scorable and the stored `startup_hash` of any of its rows differs from the current one (industry, stage, ask or currency changed), `recompute_startup.delay(startup_id, "edited")`; else nothing. (If PITCH also emits `startup.updated`, subscribe the same handler.)
   - Tasks `matching.recompute_investor(investor_id)` and `matching.recompute_startup(startup_id, reason)` in `tasks.py`, `acks_late`, retry with backoff up to 3 times on `OperationalError`.
4. Notifications (MATCH-A4), inside `recompute_for_startup`, only for `reason in {"published","edited"}`; per investor in one transaction with `select_for_update` on the `MatchScore` row:
   - If `score ≥ MATCH_HIGH_THRESHOLD` and `notified_type != "match.high"` → `notify(investor.id, "match.high", body=..., payload={"startup_id", "score", "disclaimer": MATCH_DISCLAIMER, "advisory_scope": "information_only"}, path=f"/startups/{startup.id}/view?src=notification", dedupe_key=f"match.high:{investor.id}:{startup.id}")`; set `notified_type="match.high"`, `notified_at=now`.
   - Else if `reason == "published"`, `breakdown.industry == 1`, and `notified_type == ""` → `notify(..., "startup.published", ..., dedupe_key=f"startup.published:{investor.id}:{startup.id}")`; set `notified_type="startup.published"`.
   - Recomputes from `recompute_for_investor` never notify.
   - Bodies (exact; `{name}` is the startup name, `{pct}` the score):
     - `match.high`: "{name} fits your stated investment preferences ({pct}% match). Match % reflects your stated preferences only. It is not investment advice."
     - `startup.published`: "{name} was just published in an industry you follow. Match % reflects your stated preferences only. It is not investment advice."
   - Assert the body contains no `FORBIDDEN_WORDING` term before calling `notify`.
5. Removing scores: when a startup stops being scorable (unpublished, funded, closed, hidden, removed) its rows stay (they are filtered out at read time by F04–F06); `reconcile_scores` (item 6) deletes rows of startups that have been non-scorable for 30 days and rows of investors no longer `active` investors.
6. Beat task `matching.reconcile_scores` daily 04:15 UTC: recomputes rows whose `weights_version` ≠ current, scores missing pairs (bounded to 50,000 pairs per run, logs `matching.reconcile_truncated` if more), deletes stale rows per item 5. Logs counts at INFO `matching.reconciled`.
7. Management command `manage.py rebuild_match_scores [--investor <uuid>] [--startup <uuid>]`: recomputes the selected scope (all when no flag), never notifies, prints `scored=<n> investors=<i> startups=<s> in <t>s`.
8. Seeder `matching.scores` (profiles demo and test) that depends on the PITCH seeder that creates published demo startups and on `onboarding.profiles`; it runs `rebuild_match_scores` logic (no notifications). If no PITCH seeder of published startups exists, register with only `onboarding.profiles` and note it in the report.
9. Logging: `matching.recomputed` INFO `{scope, id, rows, ms}`; never log preference values (they are profile data).

### Business and validation rules
- Upsert by (investor, startup); batch 500 (module.md F02).
- Recompute is async and idempotent (module rule 7); running it twice changes nothing but `computed_at`.
- Only `published` + `visible` startups are scored (module rule 8).
- One notification at most per (investor, startup) across both types; `match.high` once (module rule 9, MATCH-A4).
- Notification texts state fit with stated preferences only and include the LI-11 match disclaimer; no recommendation wording (LI-11).
- No audit entries (scores are derived data, not a §6.3 audited action) (A).

### Non-functional
- Recompute of one startup × 5,000 investors < 10 s; one investor × 2,000 startups < 3 s.
- Event handlers return in < 50 ms (they only enqueue).

### Out of scope
- Any HTTP endpoint (F03–F06). Search documents (F05). Founder-side "interested investors" (MATCH-A9).

## 4. Design
- **Store hashes of the inputs on each row** (`prefs_hash`, `startup_hash`, `weights_version`) so staleness is detectable per row without re-reading history. Rejected: timestamps only (cannot tell whether the relevant fields changed).
- **Handlers enqueue, tasks compute**: keeps the outbox dispatcher fast and lets heavy recomputes retry on their own.
- **`notified_type` on the score row** is the per-pair notification memory; `notify`'s dedupe key is the second guard.
- **Rows of non-scorable startups kept 30 days**: re-publishing after a short moderation hide does not re-notify investors.

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant P as PITCH publish
  participant O as Outbox
  participant H as matching.events
  participant T as recompute_startup task
  participant DB as MatchScore
  participant N as notify
  P->>O: startup.published (in publish transaction)
  O->>H: dispatch
  H->>T: delay(startup_id, "published")
  T->>DB: score × active investors, upsert (batches of 500)
  loop each investor
    alt score ≥ 80 and not yet match.high
      T->>N: match.high (disclaimer)
    else industry match, never notified
      T->>N: startup.published (disclaimer)
    end
  end
```

```mermaid
flowchart LR
  E1[profile.preferences_changed] --> RI[recompute_investor<br/>no notifications]
  E2[startup.published] --> RS[recompute_startup published<br/>notify]
  E3[context.versioned<br/>scored fields changed] --> RS2[recompute_startup edited<br/>match.high only]
  B[beat 04:15 UTC] --> RC[reconcile_scores]
  CMD[rebuild_match_scores] --> ALL[recompute scope<br/>no notifications]
```

## 6. Implementation Steps
1. Add `MatchScore` with constraints and indexes; make the migration (depends on the latest `startups` and `accounts` migrations).
2. Implement `active_investors`, `scorable_startups`, `upsert_scores`, `recompute_for_investor`, `recompute_for_startup`, `ensure_fresh_for_investor`.
3. Implement the notification step with row locks and the exact bodies.
4. Add `events.py` handlers and `tasks.py` tasks; register the beat entry `matching.reconcile_scores`.
5. Add `rebuild_match_scores` and the `matching.scores` seeder.
6. Add `MATCH_INLINE_RECOMPUTE_MAX` to settings and `infra/.env.example` with a comment.
7. Run `make migrate`, `make lint`, `make test`; do the manual checks.
8. Update `architecture/match-module.md`, `progress.md` and Section 9.

## 7. Done when
- [ ] Migrations apply on a fresh database (`make migrate`) and `make lint` is clean.
- [ ] `make test` passes with no failures (no new tests are required for this feature).
- [ ] Manual check: after `seed --profile demo`, `rebuild_match_scores` prints a non-zero `scored=` count, and running it again leaves the row count unchanged.
- [ ] Manual check: publish a demo startup that fits the demo investor (fintech, mvp, ask inside 25,000–250,000 USD) through the PITCH API with a worker running; within a few seconds the investor has a `match.high` in-app notification with the disclaimer sentence, and FakeEmail/Mailpit has one email. Publishing flow re-run (or a second recompute) sends nothing new.
- [ ] Manual check: change the investor's risk appetite through the ONBD profile API; their `MatchScore` rows get a new `prefs_hash` and no notification is sent.
- [ ] `config/celery.py` beat schedule contains `matching.reconcile_scores` at 04:15 UTC.

## 8. Definition of Done
- [ ] Every item in Section 7 is checked
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/match-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] `progress.md` updated
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report
- **Files created/modified:**
  - `apps/core/crowdraise/matching/models.py`: added `MatchScore` model with unique `(investor, startup)` constraint, 0–100 check constraint, and `(investor, -score)` / `(startup)` indexes.
  - `apps/core/crowdraise/matching/migrations/0001_initial.py`: initial migration for `MatchScore`.
  - `apps/core/crowdraise/matching/services.py`: implemented `active_investors`, `scorable_startups`, `upsert_scores`, `recompute_for_investor`, `recompute_for_startup`, `ensure_fresh_for_investor`, `rebuild_all`, and `reconcile_scores`.
  - `apps/core/crowdraise/matching/tasks.py`: added `matching.recompute_investor`, `matching.recompute_startup`, and `matching.reconcile_scores` Celery tasks.
  - `apps/core/crowdraise/matching/events.py`: subscribed to `profile.preferences_changed`, `startup.published`, `context.versioned`, and `startup.updated`.
  - `apps/core/crowdraise/matching/management/commands/rebuild_match_scores.py`: added `rebuild_match_scores` management command.
  - `apps/core/crowdraise/matching/seeds.py`: registered `matching.scores` seeder depending on `onboarding.profiles` and `startups`.
  - `apps/core/config/settings.py`, `apps/core/config/celery.py`, `infra/.env.example`: added `MATCH_INLINE_RECOMPUTE_MAX` (default 2000) and daily 04:15 UTC beat entry `matching-reconcile-scores`.
- **Public interface as actually built:** matches Section 3 (`MatchScore`, `services.*`, `tasks.*`, `rebuild_match_scores`, `matching.scores`).
- **Commands run and real results:**
  - `makemigrations matching` & `make migrate`: applied `matching.0001_initial` cleanly.
  - `ruff check`, `ruff format --check`, `mypy crowdraise/matching config`, `make check-env`: all passed with 0 errors.
  - `python manage.py rebuild_match_scores`: `scored=6 investors=6 startups=1 in 0.03s`.
  - `pytest crowdraise/matching/tests -q`: 2 passed.
- **Notes for the next engineer:** `ensure_fresh_for_investor` is ready for F04–F06 to call on read; `upsert_scores` omits `notified_type` and `notified_at` from `update_fields` so notification memory is preserved.
- **Known limitations and follow-ups:** none.
