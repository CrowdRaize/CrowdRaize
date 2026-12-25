# MATCH module: test README

Give this file to the Implementer **after MATCH-F06 is ✅** and before `match.module.prompt.md`. It replaces the per-feature test plans (A-33): every MATCH test is written and run from here, in one pass, against the features as built.

Abbas (or anyone checking the work) can also use Section 6 on its own: a copy-paste smoke run of the whole module with `curl`, no test code needed.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6 (testing standards), `architecture/match-module.md` and the Implementation Reports (Section 9) of MATCH-F01 … MATCH-F06. Test the interface **as built and reported**; list any deviation from the feature files in Section 8.
2. Write the tests in Sections 2–5 in `apps/core/crowdraise/matching/tests/`, one file per section as named. Put the test ID in each test name, e.g. `test_match_t07_cross_currency_range_is_neutral`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 8.
4. Run the whole backend suite (`make test`) and the smoke run in Section 6.
5. Update `progress.md` (the "MATCH test README" row and test counts per feature) and fill Section 8.
6. Stop and report in the usual format. Do not start `match.module.prompt.md` until the gate in Section 7 is met.

## 1. Setup shared by all tests

Tools: pytest, pytest-django, factory_boy, time-machine, hypothesis (scoring properties). Real Postgres 17 and Redis 8; `PROVIDER_MODE=fake`. Never SQLite.

Create in `apps/core/crowdraise/matching/tests/conftest.py` and `factories.py`:

| Fixture / helper | What it gives |
|---|---|
| `investor(prefs=...)` | active investor with an `InvestorProfile`; defaults: industries (fintech, saas), stages (mvp, early_revenue), ticket 2,500,000–25,000,000 USD minor, risk medium. Param `prefs=None` leaves them empty. |
| `founder`, `engineer`, `admin` | active users of those roles (reuse AUTH/ONBD factories if they exist) |
| `startup(**kw)` | `Startup` factory: status `published`, moderation `visible`, `published_at` auto-increasing; params for `industry`, `stage`, `funding_ask_minor`, `currency`, `name`, `tagline`, `equity_offered_pct`, `live_demo_url`, `status`, `moderation_state` |
| `api(user)` | authenticated `APIClient` |
| `drain` | `events.testing.drain()` |
| `fake_email`, `notifications_for(user)` | FakeEmail messages and in-app `Notification` rows |
| `engagement(map)` | context manager registering a provider returning the given states and restoring the previous one |
| `freeze` | time-machine travel helper |

Rules: assert status **and** `error.code`; use `assert_no_forbidden_wording(text)` (checks `FORBIDDEN_WORDING`) on every notification body, reason and response `meta` text.

## 2. Scoring engine (MATCH-F01): `test_scoring.py`

| ID | Scenario | Expected |
|---|---|---|
| MATCH-T01 | Worked example: investor (fintech, saas; mvp, early_revenue; 25k–250k USD; medium), startup fintech/mvp/ask 50,000,000 | score 65; breakdown 1.000/1.000/0.000/0.500 |
| MATCH-T02 | Same investor without ticket range | range neutral; 77.5 → 78 (half-up); `neutral_factors == ("range",)` |
| MATCH-T03 | Industry in/out of list; empty list; startup industry None | 1 / 0 / 0.5 / 0.5 |
| MATCH-T04 | Stage in/out; empty list; None | 1 / 0 / 0.5 / 0.5 |
| MATCH-T05 | Range: ask below min, equal to min, inside, equal to max, above max | 0, 1, 1, 1, 0 |
| MATCH-T06 | Range with ask None, min None, max None | 0.5 each |
| MATCH-T07 | Range with different currency (EUR vs USD) and with unknown currency | 0.5, factor in `neutral_factors` |
| MATCH-T08 | Risk matrix: 3 appetites × 4 stages | values 1/0.5/0 per the formula (`low`+`growth`=1, `low`+`idea`=0, `medium`+`mvp`=0.5, `high`+`idea`=1 …) |
| MATCH-T09 | Risk with appetite None or stage None | 0.5 neutral |
| MATCH-T10 | All data missing | score 50, all four in `neutral_factors` |
| MATCH-T11 | Property test (hypothesis): any valid inputs | 0 ≤ score ≤ 100; weights sum to 100; deterministic (two calls equal); every breakdown value ∈ {0, 0.5, 1} |
| MATCH-T12 | Rounding: construct a case with exactly .5 | rounds up |
| MATCH-T13 | Unknown enum values (industry `"nope"`, appetite `"extreme"`) | `ValueError` |
| MATCH-T14 | `reasons_for` for each factor state (match, no match, neutral missing, neutral currency) | exact template sentences; four items in order |
| MATCH-T15 | Forbidden wording | no reason, `MATCH_DISCLAIMER` or notification template contains a `FORBIDDEN_WORDING` term |
| MATCH-T16 | `inputs_hash` / `startup_hash` | same input → same hash; a change in any field or weights version → different hash; tuple order does not matter |
| MATCH-T17 | Purity | scoring runs with DB access blocked (`django_db_blocker`) |

## 3. Persistence, recompute, notifications (MATCH-F02): `test_recompute.py`

| ID | Scenario | Expected |
|---|---|---|
| MATCH-T18 | Publish a startup (through the PITCH service or by emitting `startup.published`) with 3 active investors; `drain()` | 3 `MatchScore` rows with correct scores, `weights_version="w1"`, hashes set |
| MATCH-T19 | Only published + visible are scored: draft, ready, hidden, removed startups | no rows for them |
| MATCH-T20 | Only active investors: pending, suspended, founder users | no rows |
| MATCH-T21 | `profile.preferences_changed` for an investor with 5 published startups | their 5 rows updated, new `prefs_hash`; other investors untouched; **no notifications** |
| MATCH-T22 | Run the recompute twice | same rows and scores; row count unchanged |
| MATCH-T23 | Batches: 1,200 investors for one startup | all scored; no more than 500 rows per bulk statement (assert query count/batches) |
| MATCH-T24 | Score ≥ 80 on publish | in-app `match.high` notification and one email; body equals the template with name and pct and includes the disclaimer sentence; payload has `advisory_scope="information_only"` |
| MATCH-T25 | Score < 80, industry matches, on publish | `startup.published` notification, not `match.high` |
| MATCH-T26 | Score < 80, industry does not match | no notification |
| MATCH-T27 | Never both types for one (investor, startup); second publish event or second recompute | still exactly one notification |
| MATCH-T28 | Startup edit raises an investor from 70 to 90 (`context.versioned` with changed ask) | one `match.high`; a later edit keeping ≥ 80 sends nothing more |
| MATCH-T29 | Startup edit that changes none of industry/stage/ask/currency | no recompute task enqueued |
| MATCH-T30 | `ensure_fresh_for_investor`: stale `prefs_hash` below the inline max; and with `MATCH_INLINE_RECOMPUTE_MAX=1` | recomputed inline and returns True; enqueues a task and returns False |
| MATCH-T31 | `rebuild_match_scores` (all, `--investor`, `--startup`) | prints counts; no notifications; idempotent |
| MATCH-T32 | `reconcile_scores`: rows with old `weights_version`; startup non-scorable for 31 days; investor no longer active | recomputed / deleted / deleted; beat schedule contains the 04:15 UTC entry |
| MATCH-T33 | Handler failure (Celery task raises `OperationalError` once) | retried; end state correct |
| MATCH-T34 | Privacy | logs and outbox payloads of the run contain no preference values; payloads hold ids and scores only; `assert_no_pii` passes |

## 4. Preferences, feed, search, detail (MATCH-F03–F06): `test_preferences.py`, `test_feed.py`, `test_search.py`, `test_score_detail.py`

| ID | Feature | Scenario | Expected |
|---|---|---|---|
| MATCH-T35 | F03 | GET as investor | 200, six fields + `profile_completeness_pct`, `profile_complete`, `missing_fields` |
| MATCH-T36 | F03 | PUT valid change; PUT same values | 200 and `profile.preferences_changed` emitted and scores refreshed; second PUT emits nothing |
| MATCH-T37 | F03 | PUT invalid: min > max, 0 industries, 11 industries, bad stage, bad risk, missing key, extra profile field, currency EUR | 400 `validation_error` each with the right `details.fields` |
| MATCH-T38 | F03 | Founder, engineer, admin, anonymous | 403 `forbidden_role` ×3, 401 `unauthenticated` |
| MATCH-T39 | F04 | Feed ordering with scores 90, 90 (older), 60 and 50 | score desc then `published_at` desc |
| MATCH-T40 | F04 | Hand-calculated score equals the card's `score` and `match_pct` | equal (module acceptance) |
| MATCH-T41 | F04 | Draft/ready/hidden/removed/funded/closed startups | never in the feed |
| MATCH-T42 | F04 | Startup published but not yet scored | appears, with a stored row afterwards |
| MATCH-T43 | F04 | Paging 25 startups with `limit=10` and equal scores | 10, 10, 5, no duplicates, no gaps, `next_cursor` null at the end; `limit=0`, `101` → 400; garbage cursor → 400 `invalid_cursor` |
| MATCH-T44 | F04 | Engagement registry: default none; provider returning contracted/abandoned; `exclude_engaged` true/false; provider raising | defaults show all; true hides engaged; false shows; exception treated as none and logged; pages stay full |
| MATCH-T45 | F04 | Incomplete profile | scores neutral where data is missing; `profile_complete=false`, `profile_completeness_pct` present |
| MATCH-T46 | F04 | `meta` block | disclaimer equals the exact sentence, `advisory_scope="information_only"`, `ai_generated=false`; no forbidden wording anywhere in the body |
| MATCH-T47 | F04 | `accreditation_status` for none, pending, verified, expired; feed works for all | status reported; feed never blocked |
| MATCH-T48 | F04 | Card shape | exactly the twelve documented fields; `has_live_poc` follows `live_demo_url` |
| MATCH-T49 | F04 | Query count and index | ≤ 6 queries for 20 cards; stale scores trigger the refresh path (`scores_refreshing`) when above the inline max |
| MATCH-T50 | F05 | Text search by name, tagline, industry label; `q` with quotes/minus/OR; 100 and 101 chars; SQL-injection string | correct matches; 400 on 101; no 500; injected text harmless |
| MATCH-T51 | F05 | Filters: `industry` (repeated and comma), `stage`, ask range, equity range, `min_match`, `has_poc` and combinations | each narrows exactly; combined = intersection |
| MATCH-T52 | F05 | Range validation: `ask_min>ask_max`, `equity_min>equity_max`, `min_match=101`, negative ask, equity 101, unknown industry | 400 `validation_error` naming the params |
| MATCH-T53 | F05 | Sorts `match`, `newest`, `ask` (nulls last) | correct order; paging each with `limit=2` has no duplicates |
| MATCH-T54 | F05 | Cursor reused with different sort or filters | 400 `invalid_cursor` |
| MATCH-T55 | F05 | `total_estimate` for 5 and for 1,200 results | exact; capped with `total_is_capped=true` |
| MATCH-T56 | F05 | Search docs: publish, rename, `rebuild_search_docs`, unchanged `source_hash` | doc created/updated; idempotent; found by the new name |
| MATCH-T57 | F05 | Draft and hidden startups, and `exclude_engaged` | never returned; engaged filter as in the feed |
| MATCH-T58 | F06 | Detail for a visible startup | breakdown, weights 35/20/25/20, `weights_version`, four reasons, disclaimer, `advisory_scope`, `ai_generated=false`; score equals feed |
| MATCH-T59 | F06 | Draft, hidden, funded, closed, random UUID; founder token | 404 `not_found` ×5; 403 `forbidden_role` |
| MATCH-T60 | F06 | Investor without preferences | all factors in `neutral_factors`; score 50; reasons say "counted as neutral" |
| MATCH-T61 | F06 | Preferences changed then detail immediately | new score without waiting for the worker |

## 5. Cross-cutting: `test_cross_cutting.py`

| ID | Scenario | Expected |
|---|---|---|
| MATCH-T62 | Authorization matrix over the four endpoints plus preferences: anonymous, investor (not active), founder, engineer, admin | 401 / 403 `account_not_active` / 403 `forbidden_role` as AUTH defines |
| MATCH-T63 | Accredited-investor rule (§1.4, LI-9): investor without accreditation uses feed, search, detail and preferences | all 200 (discovery is open); no endpoint in MATCH returns `accreditation_required` |
| MATCH-T64 | US-only: scoring a EUR startup against a USD investor | neutral range; no conversion code path |
| MATCH-T65 | LI-11 sweep: collect every string in every MATCH response and notification in the suite | none contain a `FORBIDDEN_WORDING` term; every list/detail response has the disclaimer |
| MATCH-T66 | OpenAPI | `GET /api/v1/schema` lists the five MATCH operations with request/response schemas and error examples; spec validator passes |
| MATCH-T67 | Throttle | exceeding `GlobalUserThrottle` on the feed returns 429 `rate_limited` |
| MATCH-T68 | Migrations | `makemigrations --check` clean; fresh `migrate` works |

## 6. Smoke run (manual, copy-paste)

With `make up` running, a worker running, `PROVIDER_MODE=fake`, and `seed --profile demo` applied. Needs `curl` and `jq`. Demo user emails and password come from the PLAT seed report; replace `INV` and `FND` below with logins for the demo investor and founder.

```bash
API=localhost:8000/api/v1; J='Content-Type: application/json'
login() { curl -s -X POST $API/auth/login -H "$J" -H 'X-Client: mobile' -d "{\"email\":\"$1\",\"password\":\"$2\"}" | jq -r .access_token; }
IT=$(login "$INV_EMAIL" "$INV_PASSWORD"); FT=$(login "$FND_EMAIL" "$FND_PASSWORD")

# 1. Preferences
curl -s $API/matching/preferences -H "Authorization: Bearer $IT" | jq .
curl -s -X PUT $API/matching/preferences -H "$J" -H "Authorization: Bearer $IT" -d '{"industries":["fintech"],"stages":["mvp"],"ticket_min_minor":5000000,"ticket_max_minor":1000000,"currency":"USD","risk_appetite":"medium"}' | jq .error.code   # "validation_error"
curl -s $API/matching/preferences -H "Authorization: Bearer $FT" | jq .error.code                                # "forbidden_role"

# 2. Feed: ordered, with disclaimer
curl -s "$API/matching/feed?limit=5" -H "Authorization: Bearer $IT" | jq '{scores: [.results[].match_pct], disclaimer: .meta.disclaimer, advisory: .meta.advisory_scope}'

# 3. Search and filters
curl -s "$API/matching/search?q=fin&stage=mvp&min_match=50&sort=newest" -H "Authorization: Bearer $IT" | jq '{n: (.results|length), total: .total_estimate}'
curl -s "$API/matching/search?ask_min=9&ask_max=1" -H "Authorization: Bearer $IT" | jq .error.details.fields

# 4. Score detail equals the card
SID=$(curl -s "$API/matching/feed?limit=1" -H "Authorization: Bearer $IT" | jq -r '.results[0].startup_id')
curl -s $API/matching/startups/$SID/score -H "Authorization: Bearer $IT" | jq '{score, weights, reasons, disclaimer}'
curl -s -o /dev/null -w "%{http_code}\n" $API/matching/startups/00000000-0000-0000-0000-000000000000/score -H "Authorization: Bearer $IT"   # 404

# 5. Preference change refreshes scores immediately
curl -s -X PUT $API/matching/preferences -H "$J" -H "Authorization: Bearer $IT" -d '{"industries":["agritech"],"stages":["growth"],"ticket_min_minor":100,"ticket_max_minor":200,"currency":"USD","risk_appetite":"low"}' | jq .industries
curl -s "$API/matching/feed?limit=3" -H "Authorization: Bearer $IT" | jq '[.results[].match_pct]'               # changed

# 6. Rebuild command is idempotent
docker compose exec core uv run python manage.py rebuild_match_scores
docker compose exec core uv run python manage.py rebuild_match_scores
```

Adapt service names and the demo logins to what PLAT-F01/F19 built; record the exact script you ran in Section 8.

## 7. Gate (all must be true)
- [ ] MATCH-T01 … MATCH-T68 written, each named with its ID, and passing
- [ ] `make test` (all backend) passing; `make lint` and mypy passing
- [ ] Smoke run (Section 6) gives the commented results
- [ ] Every defect found is fixed in the owning feature and listed in Section 8
- [ ] `progress.md` updated with test counts per feature and the README row ✅

## 8. Test report (left blank; the Implementer fills this in)
- Test files created, with the IDs each holds
- Commands run and the real summary lines
- Smoke run: the script as run and its output
- Defects found and fixed: test ID → feature → file → one-line fix
- Deviations from the feature files that the tests follow (from the Implementation Reports)
- Tests that were hard to make deterministic and how they were made stable
