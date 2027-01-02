# MOB module: test README

Give this file to the Implementer **after MOB-F07 (MOB-F06 may still be 🟡 if LEGAL's briefing is not built; see T63) is ✅** and before `mob.module.prompt.md`. It replaces per-feature test plans (A-33): every MOB test is written and run from here, in one pass, against the features as built.

Anyone checking the work can also use Section 10 on its own: a smoke run of the module without writing test code.

## 0. Instructions to the Implementer
1. Read `02-implementer-instructions.md` §6, `architecture/mob-module.md` and the Implementation Reports (Section 9) of every MOB feature. Test the interface **as built and reported**; list every deviation from the feature files in Section 12.
2. Write the tests of the sections below in `apps/core/crowdraise/mobile/tests/` (pytest), `apps/mobile/test/` (unit and widget) and `apps/mobile/integration_test/` (device), one file per section as named. Put the test ID in each test name, e.g. `test_mob_t05_token_moves_to_new_user / 'MOB-T46 fills the gap after reconnect'`.
3. Run them. When a test fails, find the real defect and fix it in the owning feature's code in the smallest way. Never change a test to match a bug, and never skip, xfail or weaken a test. List each fix in Section 12.
4. Run the whole suite with fakes forced, then the smoke run in Section 10: `PROVIDER_EMAIL=fake PROVIDER_PUSH=fake PROVIDER_LLM=fake PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake make test && make test-mobile`
5. Update `progress.md` (the "MOB test README" row and the counts) and fill Section 12.
6. Stop and report. Do not start `mob.module.prompt.md` until the gate in Section 11 is met.

## 1. Setup shared by all tests
Backend: pytest, real Postgres 17 and Redis 8, `PROVIDER_MODE=fake`. App: `flutter_test`, `mocktail`, a fake `dio` adapter, a fake WebSocket, `fake_async`; `integration_test` against the local stack seeded with `manage.py seed --profile test`.

| Fixture / helper | What it gives |
|---|---|
| `device(user, token)` (pytest) | a registered device |
| `push_calls()` (pytest) | messages the fake push provider received |
| `pumpApp(route, session, api)` | the app on a 360 × 640 dp screen with fakes |
| `FakeSocket` | sends messages, drops the connection, closes with a code |
| `apiFixture(name)` | JSON recorded from the real API; one test checks each against the OpenAPI schema |
| `signIn(role)` (integration) | signs in with a seeded account |

Rules: assert `error.code`, not only the status. Widget tests also run with 200% text and dark mode. No test calls Firebase, Google, LinkedIn or the signing provider.

## 2. Mobile backend (F01): `test_mobile_api.py`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T01 | Config for 1.9.0, 1.10.0 and pre-release versions against minimum and latest | `forced`, `soft`, `none` by semantic order |
| MOB-T02 | Unknown platform; version `abc`; signed out | 400; 400; 200 |
| MOB-T03 | Register; register the same token again | one row, updated |
| MOB-T04 | Pending user registers | allowed |
| MOB-T05 | Token registered by user B after A | row moves to B; A gets no push |
| MOB-T06 | Delete own, foreign and already deleted device | 204; 404; 204 |
| MOB-T07 | Two devices, one unregistered at FCM | the other gets the push; the dead one is revoked |
| MOB-T08 | FCM 500 or 429 | delivery retried; no device revoked |
| MOB-T09 | `data.link` for every notification type with `push` | matches the F01 table |
| MOB-T10 | Log out everywhere, password change, suspension | devices revoked |
| MOB-T11 | Eleventh device | oldest revoked |
| MOB-T12 | Responses, logs, audit and database column | token never readable |

## 3. Scaffold and client (F02): `test/core/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T13 | Error envelope, HTML error page, no network, timeout | right `ApiException`; clear texts |
| MOB-T14 | Three parallel 401s | one refresh, three repeats |
| MOB-T15 | Refresh fails | signed out, storage empty |
| MOB-T16 | Second 401 after the repeat | no loop |
| MOB-T17 | `idempotentPost` retried | same key; a new action gets a new key |
| MOB-T18 | GET and POST on network errors | GET repeated twice; POST not |
| MOB-T19 | Realtime: ping, drop, 4401, 4403 | pong; waits 1, 2, 4 … 30 s; refresh; stops |
| MOB-T20 | `MoneyText` for 0, 1, 100000, negative | exact, no rounding |
| MOB-T21 | Missing configuration; `http` in a release build | readable stop; refused |
| MOB-T22 | Shared widgets at 360 dp, 200% text, dark mode | no overflow; labels for screen readers |

## 4. Sign-in and onboarding (F03): `test/features/auth/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T23 | Login: success, wrong password, too many tries | dashboard; message; message with waiting time |
| MOB-T24 | Admin account | "Admin accounts use the web Admin Panel" |
| MOB-T25 | Every login request | header `X-Client: mobile` |
| MOB-T26 | Restart with a stored refresh token | signed in without a form |
| MOB-T27 | Social sign-in: success, cancelled, state mismatch, new user | signed in; back; refused; role choice |
| MOB-T28 | Pending, rejected and suspended user open every route | onboarding status or message only |
| MOB-T29 | ID upload: ok, too large, wrong type, network lost | status changes; clear message; retry |
| MOB-T30 | Location data in a photo | removed before upload |
| MOB-T31 | Forced and soft update | nothing else reachable; banner closes for that version |
| MOB-T32 | Notification preferences | saved; server error restores the switch |
| MOB-T33 | Log out | device deleted, storage and cache empty |
| MOB-T34 | Logs during sign-in | no password, code or token |

## 5. Dashboards (F04): `test/features/dashboard/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T35 | Founder and investor fixtures | every card with the API's values |
| MOB-T36 | Start offline with a cache | data and "Last updated"; actions disabled |
| MOB-T37 | Start offline without a cache | clear empty state |
| MOB-T38 | Other user signs in; new cache version | old data never shown |
| MOB-T39 | Ten `dashboard.invalidate` in one second | one reload |
| MOB-T40 | Back online | refreshes and enables actions |
| MOB-T41 | Notifications list, read, read all, paging | matches the server |

## 6. Deal room (F05): `test/features/deals/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T42 | Older pages with `before_seq` | continuous, no repeats |
| MOB-T43 | Message by REST and WebSocket | shown once |
| MOB-T44 | Messages arrive as 5, 7, 6 | shown 5, 6, 7 |
| MOB-T45 | Jump from 5 to 9 | loads 6 to 8 first |
| MOB-T46 | Connection lost, 30 messages missed (more than one page) | all shown in order |
| MOB-T47 | Send: success, failure and retry | one message on the server |
| MOB-T48 | "Use" on an agent output | text in the field; no request sent |
| MOB-T49 | Subscribed channels | own party channel only |
| MOB-T50 | Term changes while the agree dialog is open | dialog closes with a note |
| MOB-T51 | Hidden and restored message | "Message removed", then the text |
| MOB-T52 | Closed deal; offline | read-only; sending disabled |
| MOB-T53 | Device storage after use | no message or agent text |

## 7. Contracts (F06): `test/features/contracts/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T54 | Each contract state as founder and investor | right timeline and buttons |
| MOB-T55 | Payment instructions | every fee line; "held payment" wording |
| MOB-T56 | Approve tapped twice; network lost, then retried | one key, one release |
| MOB-T57 | Reject without a reason | not sent |
| MOB-T58 | Evidence: 10 files, 11 files, one upload fails | sent; refused; only that one retried |
| MOB-T59 | Signing: confirmed at once, after 20 s, not within 60 s, cancelled | signed; signed; message; unchanged |
| MOB-T60 | Server says unsigned after return | app shows unsigned |
| MOB-T61 | 409 on any action | screen reloads and explains |
| MOB-T62 | Link with a host outside the list; `javascript:` link | not opened |
| MOB-T63 | Briefing with the flag on and off. If LEGAL's briefing isn't built, record T63 as blocked in the report | own text with disclaimer; entry hidden |
| MOB-T64 | Accreditation missing, ends in 10 days, valid | banner; banner; none |
| MOB-T65 | Raise and answer a dispute | requests as the API expects; deadline and LI-8 notice shown |
| MOB-T66 | Other side's evidence absent in the API answer | not shown, with an explanation |
| MOB-T67 | Contract on hold | banner, actions off |

## 8. Push and links (F07): `test/features/push/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T68 | Parser: every link of the table | right route |
| MOB-T69 | Parser: other scheme, foreign host, broken id, extra path, very long input | `/notifications` |
| MOB-T70 | Foreground message | banner; tap opens the screen |
| MOB-T71 | Tap from the background; from closed | right screen, once |
| MOB-T72 | Tap while signed out: same user; other user; after 11 minutes | opens; dropped; dropped |
| MOB-T73 | Message for the open deal room | no banner |
| MOB-T74 | Token refresh; permission refused | registered again; not asked again |
| MOB-T75 | No Firebase files | app works, settings say push is off |
| MOB-T76 | Link to something the user may not see | "Not available" |

## 9. Device and cross-cutting: `integration_test/`

| ID | Scenario | Expected |
|---|---|---|
| MOB-T77 | Login → dashboard → deal → message → contract, on Android and iOS | passes on both |
| MOB-T78 | Investor approves a milestone that a founder submitted | release visible on both |
| MOB-T79 | Push tap in three states on Android (`adb`) and iOS (`simctl push`) | right screen each time |
| MOB-T80 | Every fixture against `/api/v1/schema` | valid |
| MOB-T81 | Whole app: wording | no "escrow", no "custody"; AI and legal labels present |
| MOB-T82 | Release build of both platforms | builds without debug screens or request logs |

Acceptance criteria covered: login to contract on both platforms T77 (plus the manual device check); push in three states T71, T79; forced and soft update T31.

## 10. Smoke run (by hand)
1. Start the local stack, then `make mobile-run` for the `dev` flavour on an Android emulator.
2. Sign in as the seeded investor. Compare the dashboard with the web.
3. Turn on flight mode and restart: the old dashboard and its time appear. Turn it off.
4. Open a deal, send a message, answer it from the web.
5. Open a contract, approve a submitted milestone.
6. Raise `MOBILE_MIN_VERSION` above the app's version and restart: the app is blocked. Put it back.
7. Repeat steps 2 to 5 on an iOS simulator.
8. On one real device per platform with the Firebase files: receive a push with the app open, in the background and closed.

## 11. Gate
- [ ] MOB-T01 … MOB-T82 written and passing, no skips
- [ ] The whole suite is green (list environment-only failures with their cause)
- [ ] The smoke run in Section 10 was done and its output pasted below
- [ ] `make lint` clean; the integration run passed on one Android emulator and one iOS simulator; the manual check on one real device per platform is recorded, or listed as open with the reason

## 12. Report (2 January 2027)

| Check | Result |
|---|---|
| Flutter tests and analyzer | 120 passed, 0 failed; no analyzer findings |
| Android builds | Debug (`dev`) and release (`prod`, arm64, 21.1 MB, signed with the debug key) both build |
| By hand on an Android emulator, against a real Core, worker, realtime gateway, Postgres, Redis and storage | Passed: blocked old version, wrong password, sign-in, both dashboards, live chat both ways, terms, agent tab, contract and payments by link, milestone approval by the investor, evidence with a photo by the founder, unknown link, start without a network, sign-out and a second user on the same phone |
| Whole Core suite, Linux container | 2,250 passed, 14 failed, 29 errors, on a computer short of memory and with service environments missing in the container |
| Those 43 again, with the services added | 30 passed, 8 failed, 5 errors |

The 13 that still fail:

- 5 errors: the AI service or `poc-runtime` did not start in time (`test_advs_t135`, `test_p01`, `p04`, `p07`, `p10`).
- 5 time limits missed on the overloaded computer: `test_pipeline_p06`, `test_plat_f20`, `test_plat_f19_speed`, `test_auth_t51`, `test_cntr_p01`.
- 2 cannot work in the container: `test_onbd_t51` needs storage on localhost, `test_pitch_t88` needs `.github`.
- 1 fails for everybody since 2 January 2027: `test_onbd_t28` travels to 1 February 2027, which is no longer 30 days away.

None of them touches MOB, but the suite was not green here, so nothing is marked ✅.

Open:

- **T66:** blocked. There is no endpoint to answer a dispute or add evidence to it (ADMN-F06).
- **T77, T78:** done by hand on an Android emulator, not written as integration tests. No real phone, no iOS.
- **T79:** no real push; it needs the owner's Firebase project and APNs key.
- **T80:** the check of the test answers against the API schema is not written.
- **T82:** Android only. iOS needs a Mac.

### Defects found by the smoke run, all fixed

| Defect | Fix |
|---|---|
| After a new sign-in, the dashboard of the previous person stayed on screen until the new one arrived. | One dashboard state per user; two tests, for another role and for the same role |
| Push start waited for itself and never finished | Registration runs on its own |
| A link to another tab of the open contract did nothing | The page follows its address |
| No live chat: the gateway refuses connections without a known `Origin` | The app sends the origin of `web_url` |
| The app's version was below the server's minimum | `1.0.0+1` |
| The offline notice was shown twice | Shown once |

On the slow test computer the first photo upload ran into the 30-second limit and the scan into its one-minute limit. Both times the app said so, and "Try again" worked.
