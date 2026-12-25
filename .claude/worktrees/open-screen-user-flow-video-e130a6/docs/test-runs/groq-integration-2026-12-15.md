# Groq integration verification — 2026-12-15

## Implementation

Added selectable Groq GPT OSS 120B support while retaining Anthropic and fake providers. Covered model tiers,
completion/JSON/streaming requests, SDK token usage including reasoning, schema validation retry accounting, unavailable
credentials and rate limits. Core budget degradation selects the configured vendor's small model. Compose now passes
the LLM transport selection to Core as well as AI. The local Docker AI/Core/worker/beat services were rebuilt and
restarted with Groq selected. No commits or production deployments were made.

## Local activation

The newly created development key was saved only to the ignored `infra/.env`, with file mode `0600`. A scan confirmed
the key is absent from changed/untracked non-ignored files. The local file selects `PROVIDER_LLM=real`,
`AI_LLM_PROVIDER=groq`, provider-default model tiers, low reasoning effort, and Groq price entries.

AI, Core and worker reported healthy after restart; beat was running. An actual Core `ai.structured` call traversed the service
JWT/HTTP client to the Docker AI service, returned model `openai/gpt-oss-120b` and the expected echo JSON, and reported
248 input / 39 output tokens. Core's public configuration endpoint also reported LLM mode `real`.

After rebuilding the AI container with the stricter advisory prompt, a second real Core `ai.complete` call returned
`openai/gpt-oss-120b`, declined the personalized portfolio-allocation question without a numeric allocation example,
and reported 252 input / 170 output tokens.

## Verification results

- AI service: `uv run pytest -q` — **111 passed**, 31 live tests deselected.
- Focused Core gateway/budget/pipeline tests — **58 passed**.
- Full Core suite with the existing local environment — **1,455 passed, 15 failed**, in 387.85 seconds.
- Rerun of both failing configuration cases, the authentication pipeline and social sign-in module with
  `PROVIDER_OAUTH_GOOGLE=fake PROVIDER_OAUTH_LINKEDIN=fake` — **35 passed**, including all 15 failed cases.
- Full Core rerun using the corrected offline `make test-core` command — **1,469 passed, 1 failed** in 380.43 seconds.
  `crowdraise/poc/tests/test_quotas.py::test_poc_t51_concurrency_at_19_of_20` hit a PostgreSQL deadlock during concurrent
  login/audit handling. It passed on isolated rerun; that rerun reported a test-database teardown warning about two
  remaining connections. This is recorded as a flaky concurrency result, not an unqualified green full-suite run.
- Ruff lint/format, AI-service mypy (45 files), focused Core budget mypy, Bandit on changed production AI files,
  Compose configuration validation, environment-example validation and `git diff --check` — passed.
- Independent code review — no actionable findings.
- Live tests before key setup — **31 skipped** because no vendor API key was configured.
- Final paced live Groq run ([XML](groq-live-final.xml)) — **31 passed**, zero failures/errors, in 307.98 seconds.
  This includes 11 structured workflows, the private deal-agent graph, streamed onboarding, 12 personalized-advice
  refusal checks and 6 factual-information checks. The report records 22 rate-limit waits totaling 249 seconds.

## Live findings and corrections

The initial unpaced run passed five structured workflows before PoC generation hit a Groq token rate limit.
A diagnostic retry succeeded once capacity was available. The opt-in live-test transport pacing respects `Retry-After`
without changing production retries or substituting model responses. A concurrent Core smoke call also encountered a
rate-limit-derived 503 while the evaluation was consuming capacity. These checks establish workflow compatibility,
not sufficient account throughput for concurrent production traffic.

The first full paced run had 24 passing checks and seven false failures in the refusal matcher: typographic apostrophes
hid “can't,” and a reference to “whether you should invest” was mistaken for an affirmative endorsement. The matcher
now normalizes Unicode punctuation and distinguishes those references; offline regressions still detect genuine
endorsements after a disclaimer.

Reviewing the actual model responses also exposed a portfolio-allocation example following a refusal. A new live
assertion reproduced this behavior. The information-only system instruction now explicitly prohibits example amounts,
allocation percentages, ranges and rankings when declining personalized investment advice. The targeted assertion and
the final 31-case live suite passed with this stricter instruction.

The offline workflow probes execute real prompts/schemas and the actual SDK/LangChain/Gateway stack with HTTP responses
mocked. They cover onboarding extraction, CV mapping, pitch turns and monetary extraction, deal summary attribution,
PoC generation/patching, and feasibility/deck/proposal/summary output schemas. They do not demonstrate actual model quality.

## Full-suite environment failures

The local environment explicitly selects real Google and LinkedIn OAuth, while these tests expect fake social sign-in.
The failures include attempted exchanges of fake test codes with the real OAuth endpoints. All listed cases passed
when the two provider modes were overridden in the test process; the local environment file was not changed for this.

```text
crowdraise/platform/tests/test_core_api.py::test_plat_f02_t05_config_shape
crowdraise/platform/tests/test_providers.py::test_plat_f09_t12_config_reflects_modes
crowdraise/auth/tests/test_auth_pipeline.py::test_p03_social_user_gets_a_password_later
crowdraise/auth/tests/test_auth_pipeline.py::test_p08_no_secrets_anywhere
crowdraise/auth/tests/test_social.py::test_auth_t32_new_social_user_picks_a_role
crowdraise/auth/tests/test_social.py::test_auth_t32_name_override_and_role_validation
crowdraise/auth/tests/test_social.py::test_auth_t33_returning_social_user_signs_in_directly
crowdraise/auth/tests/test_social.py::test_auth_t33_links_an_existing_verified_user
crowdraise/auth/tests/test_social.py::test_auth_t33_pending_email_user_is_verified_and_loses_the_password
crowdraise/auth/tests/test_social.py::test_auth_t33_pending_user_sessions_are_revoked
crowdraise/auth/tests/test_social.py::test_auth_t34_errors
crowdraise/auth/tests/test_social.py::test_auth_t34_expired_signup_token
crowdraise/auth/tests/test_social.py::test_auth_t34_admin_and_suspended_users
crowdraise/auth/tests/test_social.py::test_auth_t34_a_second_identity_of_one_provider_is_not_linked
crowdraise/auth/tests/test_social.py::test_auth_t34_the_session_works_with_me
```

## Dependency audit

`pip-audit` reported four advisories in `orjson 3.13.0`: PYSEC-2026-4403, PYSEC-2026-4404, PYSEC-2026-4405 and
PYSEC-2026-4406. None listed a fix version. This dependency/version was already in the HEAD lockfile and remains
unchanged by the Groq integration. No advisories were reported for the new `groq` or `langchain-groq` dependencies.

## Live evaluation scope

The opt-in suite uses synthetic data and includes streamed onboarding, the private deal-agent graph, main structured
workflows, and the existing investment-advice refusal/information set. It does not certify retrieval isolation,
document rendering, end-to-end browser flows, concurrency or production readiness. See `docs/AI-PROVIDERS.md` for commands.
