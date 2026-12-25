# Groq Integration Implementation Plan

**Goal:** Add GPT OSS 120B through Groq, retain Anthropic and fake modes, and exercise representative AI workflows.

**Architecture:** Keep `PROVIDER_LLM=fake|real` for Core transport selection. Add `AI_LLM_PROVIDER=anthropic|groq` inside the AI service. Use LangChain ChatGroq, JSON object mode plus existing full schema validation/retry, ordinary text streaming, and provider token usage. Existing schemas contain optional fields and unconstrained values, so strict schema conversion would change their semantics.

**Constraints:** No commits, secrets in source, automatic cross-provider fallback, or production deployment. Preserve unrelated demo reports. Live tests use synthetic data and require a locally supplied key.

## Tasks

- [x] Add transport-level tests for provider selection, JSON requests, retries, streaming usage, errors, and missing credentials; observe failures.
- [x] Implement Groq adapter/configuration and provider-specific model defaults; keep Anthropic and fake behavior.
- [x] Make budget degradation provider-aware and pass configuration through Compose to both services. Add Groq prices to the example price table.
- [x] Add repeatable main-workflow smoke evaluations using existing prompts/schemas; distinguish mocked integration tests from live quality checks.
- [x] Document setup, run AI and relevant Core regression tests, lint/type checks, and available live evaluations; record results and limitations.

## Review focus

Unknown provider fails configuration; missing key fails closed; JSON validation retries account for both calls; reasoning stays out of user-facing output; streaming failures produce the established error event; Groq budget degradation never routes to an Anthropic-only model.
