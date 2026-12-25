# PLAT-F11: Encryption helper and encrypted fields

Module: PLAT (Platform Foundation)   Order: 11 of 19   Size: S
Depends on: PLAT-F04   Unlocks: AUTH-F11, DASH-F03

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Report of PLAT-F04. Reuse `BaseModel` and settings. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
PII, OAuth tokens and 2FA secrets must be encrypted at rest (spec §6.2). This feature provides one AES-256-GCM helper with versioned keys and a Django model field that encrypts on save and decrypts on load, with key rotation that never breaks old values.

## 2. Context From Earlier Work
- PLAT-F04: `BaseModel`; settings via `django-environ`.
- PLAT-F02: log redaction (keys named `secret`, `token` are masked).

## 3. Requirements

### Functional (spec §6.2)
1. `crowdraise/platform/crypto.py`:
   - Keys: env `ENCRYPTION_KEYS` = JSON object `{"<kid>": "<base64 32-byte key>", ...}`, env `ENCRYPTION_ACTIVE_KID`. At startup validate: JSON parses, each key decodes to exactly 32 bytes, kid matches `^[a-z0-9]{1,16}$`, active kid present. Any violation → `ImproperlyConfigured` naming the problem (never printing key material).
   - `encrypt(plaintext: bytes, *, aad: bytes = b"") -> str`: random 12-byte nonce (`os.urandom`), AES-256-GCM via `cryptography`'s `AESGCM`, returns `"v1:<kid>:<nonce_b64url>:<ciphertext_b64url>"` (base64url without padding; ciphertext includes the GCM tag).
   - `decrypt(token: str, *, aad: bytes = b"") -> bytes`: parses the format; unknown version → `DecryptionError("unsupported version")`; unknown kid → `DecryptionError("unknown key id")`; tag failure → `DecryptionError("integrity check failed")`. `DecryptionError` messages never include key or plaintext.
   - `encrypt_str` / `decrypt_str` UTF-8 conveniences.
   - `is_encrypted(value: str) -> bool` (prefix `v1:` and 4 parts).
   - `rotate(token: str, *, aad=b"") -> str`: decrypt with its kid, re-encrypt with the active kid (returns same token if already active).
2. `EncryptedTextField(models.TextField)` in `crowdraise/platform/fields.py`:
   - Python value `str | None`; DB value the token string.
   - `aad` = `f"{app_label}.{model_name}.{field_name}".encode()` so a ciphertext copied to another column fails to decrypt.
   - Not filterable/searchable: `get_lookup` for anything except `isnull` raises `FieldError("Encrypted fields cannot be queried")`.
   - `EncryptedJSONField` variant storing `json.dumps` of the value encrypted.
   - `deconstruct` works for migrations.
3. Management command `rotate_encryption --model app_label.Model --field name [--batch 500]`: re-encrypts every row whose token kid ≠ active kid, in batches, with `select_for_update(skip_locked=True)` per batch; prints counts. Audits nothing (no business change), logs `crypto.rotated` with counts.
4. Add `cryptography` to Core deps; `ENCRYPTION_KEYS` and `ENCRYPTION_ACTIVE_KID` to `.env.example` with a comment showing how to generate a key (`python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"`) and no real key.

### Business and validation rules
- Ciphertext format `v1:<kid>:<nonce_b64>:<ct_b64>`.
- Decryption with an unknown kid raises `DecryptionError`.
- Key rotation: new writes use the active kid; old values still decrypt while their kid remains in `ENCRYPTION_KEYS`.

### Non-functional
- Nonces never repeat (random 96-bit per encryption). Encrypt/decrypt < 1 ms for 1 KB.

### Out of scope
- Encrypting S3 objects (S3 server-side encryption is configured in PLAT-F12). Which fields use encryption (later modules decide: KYC data, OAuth tokens, TOTP secrets, payout details).

## 4. Design
- **AES-256-GCM with per-value random nonce and AAD bound to the column** (authenticated, prevents swapping values between columns). Rejected: Fernet (AES-128-CBC + HMAC, no AAD, fixed key size); `django-cryptography` (unmaintained).
- **Envelope via key ring** (kid in the token) allows rotation without a data migration freeze. A KMS can later supply the key ring; the token format already supports it.
- Example token: `v1:k2026a:Qm9uY2U...:c2VjcmV0...`

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant M as Model save
  participant F as EncryptedTextField
  participant C as crypto
  participant DB as Postgres
  M->>F: get_prep_value("123-45-6789")
  F->>C: encrypt(bytes, aad="app.model.field")
  C-->>F: v1:kid:nonce:ct
  F->>DB: store token
  DB-->>F: token (on load)
  F->>C: decrypt(token, aad)
  C-->>M: "123-45-6789"
```

```mermaid
flowchart LR
  ENV[ENCRYPTION_KEYS + ACTIVE_KID] --> C[crypto encrypt/decrypt/rotate]
  C --> F[EncryptedTextField / EncryptedJSONField]
  C --> CMD[rotate_encryption command]
  F -.used by.-> AUTH11[AUTH-F11 TOTP secrets]
  F -.used by.-> DASH3[DASH-F03 OAuth tokens]
```

## 6. Implementation Steps
1. Add `cryptography`; implement key-ring loading and validation in `crypto.py`.
2. Implement `encrypt`, `decrypt`, string helpers, `is_encrypted`, `rotate`, `DecryptionError`.
3. Implement the two fields with AAD and lookup restriction.
4. Implement the `rotate_encryption` command.
5. Create a test-only model with both fields (test app under test settings).
6. Write tests; run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Round trip | `decrypt(encrypt(b"hello"))` | `b"hello"` | unit |
| T02 | Format | `encrypt(b"x")` | Matches `^v1:[a-z0-9]{1,16}:[A-Za-z0-9_-]+:[A-Za-z0-9_-]+$` | unit |
| T03 | Nonce uniqueness | Encrypt same plaintext twice | Different tokens | security |
| T04 | Tamper | Flip one character of the ciphertext part | `DecryptionError("integrity check failed")` | security |
| T05 | Wrong AAD | Encrypt with aad A, decrypt with aad B | `DecryptionError` | security |
| T06 | Unknown kid | Token with kid `zz` | `DecryptionError("unknown key id")` | negative |
| T07 | Rotation read | Encrypt with kid `a`; set active `b` keeping `a` | Old token decrypts; new writes use `b` | unit |
| T08 | rotate() | Token with kid `a`, active `b` | Returned token has kid `b`, same plaintext | unit |
| T09 | Field round trip | Save model with SSN-like value, reload | Value equal; raw DB column starts with `v1:` and does not contain the plaintext | integration |
| T10 | Column binding | Copy ciphertext from field X to field Y via raw SQL | Loading Y raises `DecryptionError` | security |
| T11 | Lookup blocked | `Model.objects.filter(secret="x")` | `FieldError` ; `filter(secret__isnull=True)` works | negative |
| T12 | JSON field | Save `{"a":1}` | Reload equal | unit |
| T13 | Rotate command | 3 rows on kid `a`, active `b` | Command reports 3 rotated; all rows on `b`; values intact | integration |
| T14 | Bad config | Key of 16 bytes; active kid missing | `ImproperlyConfigured`; message has no key material | negative |
| T15 | Error messages safe | Trigger each `DecryptionError` | Message contains neither key bytes nor plaintext | security |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/crowdraise/platform/crypto.py`: `load_keyring`, `encrypt`, `decrypt`, `encrypt_str`, `decrypt_str`, `is_encrypted`, `token_kid`, `rotate`, `active_kid`, `DecryptionError`.
- `apps/core/crowdraise/platform/fields.py`: `EncryptedTextField`, `EncryptedJSONField`.
- `apps/core/crowdraise/platform/management/commands/rotate_encryption.py`: `--model app_label.Model --field name [--batch 500]`.
- `apps/core/config/settings.py`: `ENCRYPTION_KEYS` (validated dict kid -> 32 bytes) and `ENCRYPTION_ACTIVE_KID`, both required, checked at start-up.
- `infra/.env.example` (placeholder key ring and a generation command), `infra/docker-compose.yml` (`x-core-env`, both variables required), `.github/workflows/ci.yml` (per-run random key for the test job and the Docker smoke test), `pyproject.toml`/`uv.lock` (`cryptography` 51.0.0).
- Tests: `crowdraise/platform/tests/test_crypto.py` (18) and the test-only `Secret` model in `tests/testapp/models.py`.

### Public interface as built
- Token `v1:<kid>:<nonce_b64url>:<ct_b64url>`; 12-byte random nonce; AAD supported. Errors: `DecryptionError("malformed token" | "unsupported version" | "unknown key id" | "integrity check failed")`.
- `EncryptedTextField` / `EncryptedJSONField` (use `null=True`; AAD is `app_label.model_name.field_name`). Only the `isnull` lookup works; anything else raises `FieldError("Encrypted fields cannot be queried")`.
- `manage.py rotate_encryption --model platform_testapp.Secret --field ssn`: keyset-paginated batches, `FOR UPDATE SKIP LOCKED`, logs `crypto.rotated`, exits with an error if any value could not be decrypted (those rows stay unchanged).

### Deviations
1. **Raw token reads in the command.** The command reads and writes the column with SQL so it can handle values whose key is still in the ring without going through the field's decrypt. Rows another transaction holds locked are skipped; run it again to pick them up.
2. Extra `DecryptionError("malformed token")` for tokens with the wrong number of parts or bad base64 (the spec lists three messages).
3. `ENCRYPTION_KEYS` is parsed into a dict of bytes in settings, so tests change the ring through `settings.ENCRYPTION_KEYS` using `crypto.load_keyring`.
4. `bandit` flags the command's SQL as B608; the identifiers come from model metadata quoted by `quote_name` and every value is a parameter, so the lines carry `# nosec B608` with a comment.

### Tests
- `cd apps/core && uv run --env-file ../../infra/.env pytest -q` -> **227 passed** (18 new). `make test` -> Core 227, AI 2, realtime 2. `make lint` and `make security` exit 0.
- Speed: 200 encrypt+decrypt round trips of 1 KB finish well under the 2 ms per pair the test allows (each operation is far below the 1 ms target).

### Notes for the next engineer
- Add a field with `ssn = EncryptedTextField(null=True)`; reading with a missing key raises `DecryptionError`, so keep old keys in `ENCRYPTION_KEYS` until `rotate_encryption` has run for every encrypted field.
- Rotation: add a new key, make it active, deploy, run the command once per encrypted field, then remove the old key.
- Encrypted columns cannot be searched or unique; for lookups add a separate keyed-hash column.
- Do not log decrypted values; log redaction (PLAT-F02) masks keys named `secret` or `token` only.
- `.env` values containing JSON need single quotes (see `.env.example`).

### Known limitations and follow-ups
- `EncryptedJSONField` cannot store a JSON `null` (None means SQL NULL).
- The key ring lives in the environment; a KMS can later supply it (the token format already carries the key id).
- Existing plaintext rows (none today) would fail to read once a column becomes encrypted; a data migration must encrypt them first.
