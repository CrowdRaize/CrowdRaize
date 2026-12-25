# AUTH progress

The Implementer updates this table after every feature (🟡 while working, ✅ only when every "Done when" item is checked and the existing suite is green). From AUTH on, features have no per-feature tests (A-33): the "Tests passed" column is filled when the test README is run. Rows marked FE are built by the frontend engineer and are not tracked here.

| Order | Feature ID | Name | Status | Tests passed |
|---|---|---|---|---|
| 1 | AUTH-F01 | Local registration and email verification | ✅ | 21 ✅ |
| 2 | AUTH-F02 | Password login, lockout and access tokens | ✅ | 31 ✅ |
| 3 | AUTH-F03 | Refresh rotation, reuse detection and sessions | ✅ | 15 ✅ |
| 4 | AUTH-F04 | Authentication class, permissions and access gate | ✅ | 23 ✅ |
| 5 | AUTH-F05 | Password reset and change | ✅ | 16 ✅ |
| 6 | AUTH-F06 | Social sign-in (Google, LinkedIn) | ✅ | 23 ✅ |
| 7 | AUTH-F07 | Account status machine, suspension and deactivation | ✅ | 61 ✅ |
| 8 | AUTH-F08 | Real-time gateway JWT validation | ✅ | 19 ✅ |
| — | AUTH-F09 | Web auth screens and route guards | FE | — |
| 9 | AUTH-F10 | Admin and Super Admin roles and permissions | ✅ | 25 ✅ |
| 10 | AUTH-F11 | Admin TOTP 2FA and admin sessions | ✅ | 35 ✅ |
| — | AUTH-F12 | Web Admin Panel shell, admin login and 2FA enrolment | FE | — |
| — | Tests | `tests/README.md` (AUTH-T01 … AUTH-T60) | ✅ | 60 IDs, 269 tests ✅ |
| — | Module | `auth.module.prompt.md` pipeline checks | ✅ | P01-P10 ✅ (10 tests) |
