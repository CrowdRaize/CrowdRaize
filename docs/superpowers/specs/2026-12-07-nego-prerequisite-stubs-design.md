# NEGO prerequisite stubs (matching + advisory) — design

## Intent
Build NEGO (module 09) backend feature by feature. MATCH (06) and ADVS (07) are unbuilt; NEGO touches each in exactly one place. We add only those seams so NEGO-F01 can register against them, and so the real modules replace the stubs later without NEGO changes.

## Goals
- `crowdraise.matching`: `register_engagement_provider(fn)` and `engagement_state(investor, startup_ids) -> dict[UUID, "contracted"|"abandoned"|"none"]` (MATCH-F04 contract; default `none`).
- `crowdraise.advisory`: `register_access_rule(fn)` and `has_access(user, startup) -> bool` (ADVS-F04 contract, signature `fn(user, startup) -> bool`; any rule returning true grants access).
- Pure Python registries, no models, no routes, no migrations.

## Non-goals
- PoC (not a NEGO dependency; verified, no references in NEGO docs).
- Scoring, feed, search, RAG, embeddings, ADVS endpoints, frontend (F14–F16).
- NEGO-F07 benchmarks: `rag.answer` is not stubbed; F07 will return `source "none"` when ADVS is absent (F07 already tolerates AI/ADVS failure).

## Approaches
1. Registry-only seams (chosen): smallest surface, matches the documented names, real modules later add their app code beside the same registry functions.
2. Skeleton Django apps with models/endpoints: rejected, builds MATCH/ADVS scope the user excluded.
3. Guarded imports inside NEGO (`try: import matching`): rejected, scatters conditionals and hides contract drift.

## Builder's calls
- Docstrings mark each package as a stub to be superseded; real MATCH/ADVS keep these function names.
- Provider errors are logged and treated as `none`; multiple providers: first non-`none` state wins.
- Not added to INSTALLED_APPS (no models).
