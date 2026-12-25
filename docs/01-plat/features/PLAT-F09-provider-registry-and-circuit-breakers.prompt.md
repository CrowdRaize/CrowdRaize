# PLAT-F09: Provider registry and circuit breakers

Module: PLAT (Platform Foundation)   Order: 9 of 19   Size: S
Depends on: PLAT-F02   Unlocks: PLAT-F12, PLAT-F13, PLAT-F16, ONBD-F13, LEGAL-F08, FUND-F02, ADMN-F14

## 0. Instructions to the Implementer
You are implementing this single feature. Follow `02-implementer-instructions.md`.
Before writing code: read `architecture/plat-module.md` and the Implementation Report of PLAT-F02. Reuse `DomainError`, settings and the config view. Do not duplicate them. Do not implement anything outside this file's scope.

## 1. Goal
Every external service (payments, e-sign, email, push, LLM, malware scan, identity and accreditation checks, MCP, OAuth) is reached through one registry that returns either the real adapter or a deterministic fake, chosen by configuration. Every call goes through a timeout and a circuit breaker, so a failing provider degrades one feature instead of the whole platform (spec §5.2 rule 4, A-03). Later modules register their providers here.

## 2. Context From Earlier Work
- PLAT-F02: settings from env (`PROVIDER_MODE`), `DomainError`, error envelope, `GET /api/v1/config` with a placeholder `provider_modes`.
- Verify `GET /api/v1/config` exists. If not, stop and report.

## 3. Requirements

### Functional (spec §5.2 rule 4, §13)
1. Package `crowdraise/platform/providers/` with:
   - `register(name: str, *, interface: type, real: Callable[[], object] | None, fake: Callable[[], object], timeout_s: float = 10.0) -> None`. `real=None` means no real adapter exists yet. Registering the same name twice raises `ValueError` (except in tests via `providers.testing.override`).
   - `get(name: str) -> object`: resolves the mode `PROVIDER_<NAME>` env (e.g. `PROVIDER_PAYMENTS=fake`) else `PROVIDER_MODE`; returns a cached singleton instance wrapped by `GuardedProvider`. Mode `real` with `real=None` → raises `ProviderNotConfigured(name)` (a `DomainError`, `503 provider_not_configured`). Unknown name → `KeyError`.
   - `modes() -> dict[str, str]` resolved mode per registered name (`"fake"`, `"real"` or `"unconfigured"`).
   - `GuardedProvider` proxies every public method of the wrapped instance: runs it under a pybreaker `CircuitBreaker` per provider name (`fail_max=5`, `reset_timeout=30` s) and records timing in a structured log line `provider.call` (`provider`, `method`, `duration_ms`, `outcome`). Exceptions that count as failures: `ProviderError` subclasses, `TimeoutError`, `httpx.HTTPError`, `ConnectionError`. `DomainError` raised by an adapter for business reasons (e.g. card declined) does **not** count.
   - When the breaker is open, calls raise `ProviderUnavailable(name)` immediately: `DomainError` code `provider_unavailable`, status 503, message `"<Name> is temporarily unavailable. Please try again shortly."`, `details={"provider": name, "retry_after": <seconds until half-open>}`.
   - Timeouts: adapters receive their `timeout_s` via a `ProviderContext` (`providers.context(name).timeout_s`) and must pass it to their HTTP client. Defaults: 10 s for HTTP providers, 120 s for `llm` (registered by PLAT-F13/F14). Provide `providers.http_client(name) -> httpx.Client` preconfigured with that timeout and a `User-Agent: CrowdRaise/1.0` header.
   - `ProviderError(Exception)` base class for adapters to raise on transport/remote failure.
2. Fakes contract: every fake records calls in `self.calls: list[tuple[str, dict]]` (method name and kwargs) and is deterministic (no randomness, no network). `providers.testing.override(name, instance)` context manager swaps an instance in tests; `providers.testing.reset()` clears caches and breaker states between tests (autouse fixture in `conftest.py`).
3. Register now the providers that have no feature of their own yet so the registry is complete for `GET /config`: none. Each later feature registers its own (`malware_scan` in PLAT-F12, `llm` in PLAT-F13, `email`/`push` in PLAT-F16, etc.). Register one demo provider `echo` only under test settings.
4. `GET /api/v1/config` `provider_modes` now returns `providers.modes()` (replacing the PLAT-F02 placeholder); names not registered yet are simply absent.
5. Readiness is **not** affected by provider state (spec: if the AI service or a provider fails, the rest keeps working).

### Business and validation rules
- Breaker opens after 5 consecutive failures, half-opens after 30 s; one success in half-open closes it.
- Default timeouts: 10 s HTTP, 120 s LLM.
- Fake providers are deterministic and record calls for assertions.

### Non-functional
- Breaker state is per process (pybreaker in-memory). Acceptable for now; noted as a limitation (A-03). Overhead of the guard < 1 ms per call.

### Out of scope
- Any concrete provider (later features). Admin provider monitoring (ADMN-F14).

## 4. Design
- **Registry + proxy wrapper** keeps adapters plain and testable; breakers and logs are uniform. Rejected: decorating each adapter method by hand (inconsistent); a service mesh (overkill).
- **pybreaker** chosen (small, well known); add `pybreaker` and `httpx` to Core deps.
- Example:
```python
providers.register("payments", interface=PaymentProvider, real=None, fake=FakePaymentProvider)
pay = providers.get("payments")      # GuardedProvider(FakePaymentProvider)
pay.create_payment_request(...)      # breaker + timing log
```
Error when open:
```json
{"error":{"code":"provider_unavailable","message":"Payments is temporarily unavailable. Please try again shortly.","details":{"provider":"payments","retry_after":27},"request_id":"..."}}
```

## 5. Architecture Diagrams

```mermaid
sequenceDiagram
  participant S as Service
  participant R as providers.get
  participant G as GuardedProvider
  participant B as CircuitBreaker
  participant A as Adapter (real/fake)
  S->>R: get("payments")
  R-->>S: GuardedProvider
  S->>G: method(...)
  G->>B: call
  alt closed / half-open
    B->>A: method(...) with timeout
    A-->>S: result or ProviderError (counted)
  else open
    B-->>S: ProviderUnavailable 503
  end
```

```mermaid
stateDiagram-v2
  [*] --> closed
  closed --> open: 5 consecutive failures
  open --> half_open: after 30 s
  half_open --> closed: success
  half_open --> open: failure
```

```mermaid
flowchart LR
  F02[PLAT-F02 config ✅] --> REG[providers registry]
  REG --> G[GuardedProvider + pybreaker]
  REG --> CFG["/api/v1/config provider_modes"]
  REG -.registered later.-> P12[malware_scan F12]
  REG -.-> P13[llm F13]
  REG -.-> P16[email, push F16]
```

## 6. Implementation Steps
1. Add `pybreaker`, `httpx` to Core deps.
2. Implement `providers/__init__.py` (`register`, `get`, `modes`, `context`, `http_client`), `errors.py` (`ProviderError`, `ProviderUnavailable`, `ProviderNotConfigured`), `guard.py` (`GuardedProvider`).
3. Implement `providers/testing.py` and an autouse reset fixture.
4. Update the config view to use `providers.modes()`.
5. Add `PROVIDER_<NAME>` documentation lines to `.env.example` (generic comment; each feature adds its own variable).
6. Write tests with the test-only `echo` provider (fake that can be told to fail N times); run `make test-core`, `make lint`.

## 7. Test Plan (the Implementer must write and run these)

| ID | Scenario | Input | Expected result | Type |
|---|---|---|---|---|
| T01 | Fake by default | `PROVIDER_MODE=fake`, `get("echo")` | Fake instance (wrapped); calls recorded | unit |
| T02 | Per-provider override | `PROVIDER_MODE=fake`, `PROVIDER_ECHO=real` | Real instance | unit |
| T03 | Not configured | Register with `real=None`, mode real | `ProviderNotConfigured`; via a test view → 503 `provider_not_configured` | negative |
| T04 | Unknown name | `get("nope")` | `KeyError` | negative |
| T05 | Breaker opens | Fake raising `ProviderError` 5 times | 6th call raises `ProviderUnavailable` without calling the fake (call count stays 5) | integration |
| T06 | Half-open recovers | After open, advance time 30 s (time-machine), next call succeeds | Breaker closed; later calls pass | integration |
| T07 | Half-open fails again | After 30 s, call fails | Open again | edge |
| T08 | DomainError not counted | Fake raising `DomainError` 10 times | Breaker stays closed | edge |
| T09 | Error envelope | Test view calling an open-breaker provider | 503 `provider_unavailable` with `details.provider` and `retry_after` ≤ 30 | unit |
| T10 | Timeout passed | `providers.http_client("echo").timeout` | 10 s; `llm` style registration with 120 → 120 s | unit |
| T11 | Duplicate registration | Register `echo` twice | `ValueError` | negative |
| T12 | Config reflects modes | `GET /api/v1/config` | `provider_modes.echo == "fake"` under test settings | unit |
| T13 | Readiness unaffected | Breaker open on `echo`; `GET /health/ready` | 200 | edge |
| T14 | Call log | One call | Log line `provider.call` with provider, method, duration_ms, outcome=ok | unit |
| T15 | Regression | Earlier PLAT tests | All pass | integration |

## 8. Definition of Done
- [ ] All tests in Section 7 written and passing
- [ ] Full existing test suite passing (no regressions)
- [ ] `architecture/plat-module.md` updated: this feature's node changed from ⬜ to ✅, new components/edges/data added
- [ ] Implementation Report (Section 9) filled with real command output
- [ ] No TODOs, hard-coded secrets or skipped tests left behind

## 9. Implementation Report

### Files created/modified
- `apps/core/crowdraise/platform/providers/`: `__init__.py` (`register`, `get`, `modes`, `context`, `http_client`, `ProviderContext`), `errors.py` (`ProviderError`, `ProviderUnavailable`, `ProviderNotConfigured`), `guard.py` (`GuardedProvider`, pybreaker wiring, `provider.call` log), `testing.py` (`reset`, `override`, `registered`).
- `crowdraise/platform/tests/testapp/providers.py` + `apps.py` `ready()`: the demo `echo` provider (fake that can fail N times, plus a real stand-in), registered only while the test app is installed. `tests/urls.py`: `/api/v1/test/provider-echo`. `tests/test_providers.py`: the tests.
- `crowdraise/platform/views.py`: `GET /api/v1/config` `provider_modes` now returns `providers.modes()` (placeholder list removed; schema is a map of name to `fake|real|unconfigured`). `tests/test_core_api.py`: the F02 config-shape test now expects `{"echo": "fake"}`.
- `crowdraise/conftest.py` (autouse `testing.reset()`), `infra/.env.example` (`PROVIDER_<NAME>` comment), `pyproject.toml`/`uv.lock` (`pybreaker`, `httpx`).

### Public interface as built
- `providers.register(name, *, interface, real, fake, timeout_s=10.0)`: `ValueError` on a second registration. `providers.get(name) -> GuardedProvider` (cached per name and mode; `KeyError` unknown; `ProviderNotConfigured` 503 for real mode without an adapter; `ImproperlyConfigured` for a mode other than fake or real). `providers.modes()`, `providers.context(name).timeout_s`, `providers.http_client(name)` (timeout and `User-Agent: CrowdRaise/1.0`; the caller closes it).
- Breaker per provider: `fail_max=5`, `reset_timeout=30`. Counted: `ProviderError`, `TimeoutError`, `httpx.HTTPError`, `ConnectionError`. Anything else, including `DomainError`, does not count (it resets the consecutive-failure count). Open breaker -> `ProviderUnavailable` (503 `provider_unavailable`, `details.provider`, `details.retry_after` 1-30).
- Log line `provider.call` with `provider`, `method`, `duration_ms`, `outcome` (`ok`, `error`, `domain_error`, `unavailable`).
- Testing: `providers.testing.override(name, instance)`, `.registered(name, ...)`, `.reset()` (autouse).

### Deviations
1. The call that trips the breaker (the 5th failure, or a failed half-open trial) re-raises the adapter's own error instead of pybreaker's `CircuitBreakerError`, so the caller sees what went wrong; only calls made while open get `ProviderUnavailable`.
2. `get()` checks that the adapter has every public method of `interface` (a duck-typed check, so Protocols and plain classes both work) and raises `TypeError` otherwise.
3. The F02 config test was changed on purpose: the spec replaces the placeholder list, and names not registered are absent.

### Tests
- `cd apps/core && uv run --env-file ../../infra/.env pytest -q` -> **189 passed** (21 new). `make test` -> Core 189, AI 2, realtime 2. `make lint` and `make security` exit 0.
- Guard overhead measured at 0.004 ms per call (20,000 calls, logging disabled; the structured log line itself adds the usual logging cost).

### Notes for the next engineer
- Register in your app's `apps.py` `ready()` or a module imported from it; call `providers.get("name")` at use time, never at import time.
- Adapters must pass `providers.context(name).timeout_s` to their client, or use `providers.http_client(name)`; the guard does not interrupt a running call.
- Raise `ProviderError` (or let httpx errors through) for outages; raise `DomainError` for business refusals.
- Fakes must keep `self.calls: list[tuple[str, dict]]` and stay deterministic.
- Per-provider env var: `PROVIDER_<NAME>=real|fake`; document it in `infra/.env.example` when you register.

### Known limitations and follow-ups
- Breaker state is per process (each worker and web process counts failures alone). Noted as A-03.
- Mode is read from the environment on each `get`/`modes` call; changing it needs no restart in tests but a deployment sets it at start.
