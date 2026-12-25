# Regression set and QA gate (PITCH-F13)

Twelve **fictional** startups under `regression/<nn>-<slug>/` check that prompt, template, example or model changes do not quietly make the pitch documents worse.

## A fixture folder
| File | Meaning |
|---|---|
| `startup.json` | name, tagline, industry, stage, state |
| `answers.json` | the nine structured pitch answers (valid against `pitch/step.<key>.v1`) and founder text |
| `expect.json` | machine-checkable assertions: `facts`, `must_contain`, `must_not_contain`, `slide_count`, `data_gaps_min`, `language`, `challenged_claims`, `contradiction_flag`, `injection_ignored` |
| `stored/<kind>.json` | accepted AI outputs for feasibility, deck, proposal, summary. A fixture without them is `missing_stored` |
| `baseline/scores.json` | the accepted weighted score; written only by `qa_accept_baseline` |

Every file carries `meta.fictional: true`. Stored outputs for 01, 02 and 11 were assembled from the FakeLLM schema examples and have **not** been reviewed by a person; replace them with reviewed live outputs.

## Commands (run from the repository root)
- `make qa-docs` = `qa_run --mode offline --stage documents`. No AI. Renders the stored outputs, runs code checks and assertions. Any `missing_stored` fixture fails the run.
- `make qa-live` = `qa_run --mode live`. Run the AI gateway in real mode and set `AI_LLM_PROVIDER` consistently for Core and the gateway. Supply the selected provider's key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GROQ_API_KEY`). GitHub Actions uses OpenAI with the `OPENAI_API_KEY` Actions secret. The full run makes about 110 model calls and writes outputs to `runs/<run_id>/<slug>/` for review.
- Generate missing stored outputs: run `make qa-live`, read the files in `runs/<run_id>/<slug>/`, and, once a person has approved them, copy them to `regression/<nn>-<slug>/stored/`.
- `python manage.py qa_accept_baseline <run_id> --accepted-by "<name>"`: only a person, at a terminal (or `--i-am-a-person`), for a passed live run. No CI job, scheduler or API may call it.

## Reading a report
`reports/<run_id>.json` (git-ignored) and the `QaRun` table (`crowdraise.startups.qa.last_run()`): per startup `passed`, `failures`, `weighted`; overall `mean_weighted`, `baseline_mean`, `delta`, `gate_passed`. The gate fails on any failure or when `delta < -0.3`.

## Adding a startup
Copy a folder, change the number and slug, edit the three JSON files, run `qa_run --mode live --only <slug>`, review the outputs and move them to `stored/`.

## Adding a stage
```python
from crowdraise.startups import qa

qa.register_stage(
    "poc_spec", offline=lambda fixture: qa.StageResult(True), live=lambda fixture, ctx: qa.StageResult(True)
)
```
Register it in an app's `ready()`. `--stage poc_spec` then selects it.
