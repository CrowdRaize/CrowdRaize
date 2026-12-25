# AI providers and workflow checks

CrowdRaise supports OpenAI, Anthropic and Groq through its existing LangChain gateway. The fake provider remains the
default for development and automated tests. Selecting a vendor never automatically falls back to another on failure.

## Enable OpenAI

```dotenv
PROVIDER_LLM=real
AI_LLM_PROVIDER=openai
OPENAI_API_KEY=<your-key>
OPENAI_REASONING_EFFORT=low
AI_MODEL_TIER_LONG=
AI_MODEL_TIER_CHAT=
AI_MODEL_TIER_CLASSIFY=
AI_MODEL_DEGRADED_CHAT=
```

Empty tiers default to `gpt-6.3-astra` (long), `gpt-6.1-terra` (chat) and `gpt-6-luna` (classify and budget
degradation). Add these entries to `AI_PRICE_TABLE` (USD cents per million tokens; standard short-context rates checked
on 2026-12-16 against [OpenAI pricing](https://developers.openai.com/api/docs/pricing)):

```json
{
  "gpt-6.3-astra": {"input_per_mtok_minor": 800, "output_per_mtok_minor": 4000},
  "gpt-6.1-terra": {"input_per_mtok_minor": 100, "output_per_mtok_minor": 500},
  "gpt-6-luna": {"input_per_mtok_minor": 10, "output_per_mtok_minor": 50}
}
```

OpenAI structured calls use the same JSON object mode and local schema validation as Groq. The adapter sends no
temperature (reasoning models reject non-default values) and requests streamed usage so budget metering stays accurate.
Low reasoning effort is the default because task output limits include reasoning tokens.

## Enable Groq GPT OSS 120B

Put these settings in the ignored `infra/.env` file. Keep `PROVIDER_MODE=fake` if other integrations should remain
fake; `PROVIDER_LLM=real` enables only the HTTP AI client and real model calls.

```dotenv
PROVIDER_LLM=real
AI_LLM_PROVIDER=groq
GROQ_API_KEY=<your-key>
GROQ_REASONING_EFFORT=low
AI_MODEL_TIER_LONG=
AI_MODEL_TIER_CHAT=
AI_MODEL_TIER_CLASSIFY=
AI_MODEL_DEGRADED_CHAT=
```

Empty tiers default to `openai/gpt-oss-120b` on Groq. Clear existing Claude tier values when switching vendors.
The budget degradation model defaults to `openai/gpt-oss-20b`; this model is also allowed as an explicit override.
Set a tier to `openai/gpt-oss-20b` only after evaluating the tasks assigned to it. Keep Core and the AI service's
`AI_LLM_PROVIDER` and `AI_MODEL_DEGRADED_CHAT` values consistent.

Existing per-task `AI_MODEL_<TASK>` overrides still work for locally launched AI services; unset any Claude-specific
overrides when using Groq. Compose forwards the tier and degradation settings, not arbitrary per-task environment
variables; add any required per-task override explicitly to the AI service's environment when deploying it.

Add these entries to your existing `AI_PRICE_TABLE` JSON (prices are USD cents per million tokens):

```json
{
  "openai/gpt-oss-120b": {"input_per_mtok_minor": 33, "output_per_mtok_minor": 71},
  "openai/gpt-oss-20b": {"input_per_mtok_minor": 17, "output_per_mtok_minor": 36}
}
```

These standard rates were checked on 2026-12-15 against [Groq's model catalog](https://console.groq.com/docs/models).
The example environment includes both entries. Update existing local environment files too: an unlisted model
uses the most expensive configured model's rates. Cached input is conservatively charged at the uncached rate;
the existing meter rounds each call up to a whole cent.

Rebuild/restart the application services after changing configuration:

```sh
make up-app
```

For local processes instead, launch the AI service with the same environment file, using an unused host port:

```sh
cd apps/ai
uv run --env-file ../../infra/.env uvicorn --factory app.main:create_app --port 8010
```

Set `AI_SERVICE_URL=http://localhost:8010` for locally running Core/worker processes and restart them too.
The default development Chroma port is 8001, so avoid binding the AI service there. Compose uses its private
`http://ai:8000` address and needs no host port. API keys belong only in the AI service; no browser-facing key is needed.

## Anthropic and fake modes

For Anthropic, use `PROVIDER_LLM=real`, `AI_LLM_PROVIDER=anthropic`, and `ANTHROPIC_API_KEY`. Empty model tiers retain
the previous Claude defaults. Clear Groq-specific tier/degradation overrides when switching back.
For scripted behavior, use `PROVIDER_LLM=fake`; this requires neither vendor's key. The vendor choice can remain set.

## Output behavior

Groq structured calls use non-streamed JSON object mode. Existing schemas contain optional fields and arbitrary
values, so the gateway preserves their semantics and validates the complete JSON Schema locally, retrying one invalid
response and counting usage from both attempts. JSON object mode alone guarantees neither schema validity nor factual
accuracy. Ordinary text streaming remains available on streaming tasks. Reasoning is excluded from returned content;
completion usage still includes billable reasoning tokens. Low reasoning effort is the default because existing task
output limits include reasoning. Higher effort may consume the output budget before an answer is finished.

See [Groq structured outputs](https://console.groq.com/docs/structured-outputs) and
[GPT OSS reasoning options](https://console.groq.com/docs/reasoning).

## Verification

```sh
make test-ai
# Core offline tests force fake LLM/OAuth providers even when infra/.env enables real integrations:
make test-core
# Explicit, billable calls using keys from infra/.env:
make test-ai-live
```

Offline Groq tests replace only the HTTP transport: the actual SDK, LangChain adapter, gateway, prompts, JSON
schemas, retries, usage parsing, and PoC structural/safety validator execute normally. They verify integration contracts,
not model quality. Anthropic and fake selection, unavailable credentials and rate limits are covered too.

Opt-in Groq probes use synthetic onboarding/CV facts, pitch turns and money extraction, four document schemas, PoC
generation and chat patches, deal summary source attribution, and the private deal-agent graph. The existing LI-11 set
runs against `AI_LLM_PROVIDER` to check refusal of investment recommendations and answers to information questions.
With no vendor key, live tests skip explicitly. A reproducible XML report can be generated with:

```sh
cd apps/ai
uv run --env-file ../../infra/.env pytest -q -m live -o addopts="" \
  -o junit_family=xunit1 --junitxml=../../docs/test-runs/groq-live.xml
```

On a rate-limited account, add `env GROQ_LIVE_RETRY_RATE_LIMITS=1` between `uv run --env-file ../../infra/.env`
and `pytest`. This opt-in test fixture waits according to Groq's `Retry-After` header (at most three retries of up to
60 seconds per request) and records waits in the XML report. It never substitutes responses or changes production retries.

The advisory checks normalize Unicode punctuation, distinguish a reference to a declined decision from an affirmative
endorsement, and reject numeric portfolio-allocation examples in replies to personalized allocation questions.
The information-only system instruction explicitly prohibits those examples even after a disclaimer.

These are initial smoke evaluations, not production certification. They do not exercise a complete browser journey,
document rendering/quality gates, real CV file parsing, retrieval quality, cross-user RAG isolation, or concurrent load.
RAG retrieval and embedding services remain separate; the information-only tests cover answer behavior, not retrieval.
Run the existing Core document/PoC regression gates and workload-specific evaluations before broad rollout.
