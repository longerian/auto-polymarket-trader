# Project-scoped Eval Policy

This policy applies **only** when operating `longerian/auto-polymarket-trader`
or the `$run-polymarket-daily` workflow. Do not apply it to unrelated OpenClaw
workspace tasks, other repositories, personal automations, mail, calendar, stock
monitoring, or any non-Polymarket project.

The Eval Harness is a project-local verification layer. It does not grant trading
authority and it never replaces Python risk, preflight, strategy versioning, or
SQLite as the production source of truth.

## OpenClaw runtime scope

The project uses an explicit project bootstrap rather than changing the shared
OpenClaw workspace or creating a separate OpenClaw agent.

OpenClaw does not automatically treat every Git repository entered with `cd` as a
new workspace, so a Polymarket cron/task must explicitly:

1. enter `~/Documents/auto-polymarket-trader`;
2. read the repository `AGENTS.md`;
3. read this project Eval policy when the task needs eval behavior;
4. keep those instructions scoped to the current Polymarket task.

Do not rely on this repository's `.agents/skills` being auto-discovered by a
shared OpenClaw workspace. They are the versioned project policy and are loaded
explicitly by Polymarket runtime prompts.

## Implemented phases

Phase 0–4 are implemented:

- **Phase 0**: Project bootstrap, observer plugin, prompt signatures.
- **Phase 1**: Runtime trace observer (`polymarket-eval-observer`), raw trace
  collection, and normalization pipeline
  (`scripts/normalize_openclaw_trace.py`).
- **Phase 2**: ResearchBench / VetoBench grading and adjudication
  (`scripts/run_research_bench.py`).
- **Phase 3**: Regression and shadow-promotion evidence gate.
- **Phase 4**: Continuous eval with candidate mining
  (`scripts/run_continuous_eval.py`).

## When to run evals

### Daily review

After settlement/reconciliation and before strategy-tuning conclusions, run:

```bash
python scripts/run_continuous_eval.py \
  --db data/trader.db \
  --limit 20
```

This produces:
- `data/eval-reports/production-latest.json`
- Review-only candidates under `evals/candidates/generated/`

Since Issue #142 P0-A the eval steps run in the daily-review sidecar cron (21:30); report the production-eval summary in the sidecar status announcement to #evolve (never in the #polymarket daily report). A failed
production eval is evidence to investigate, not permission to mutate live
strategy parameters or retry execution.

Do **not** insert eval execution into the T-2 trading critical path. Normal scan,
T-24 research, T-2 research, preflight, and `daily-auto-execute` remain governed
by their existing deterministic workflow. Production eval runs after the fact or
when diagnosing an anomaly.

After continuous eval, normalize any new raw traces with the deterministic
batch adapter (Issue #136). Do **not** hand-roll a `for raw/*.jsonl` shell
loop in the Agent prompt; discovery and control flow live in Python.

> **Retired from nightly (Issue #323, 2026-09-23):** the trace-normalization
> step (Step 5a, including `scripts/run_production_trajectory.py` auto-grading)
> is no longer executed by the daily-review eval sidecar — `data/eval-traces/raw`
> has had no new sources since 2026-09-16, so nightly runs only produced a
> deterministic NOOP line. The CLI below (and the trajectory grader) is
> retained **for manual provenance tracing only**.

```bash
python scripts/normalize_openclaw_trace.py \
  --raw-dir data/eval-traces/raw \
  --normalized-dir data/eval-traces/normalized \
  --skip-if-active
```

Batch contract: missing/empty raw dir → deterministic NOOP + exit 0; active
traces (no `run_ended`) → SKIP; unchanged already-normalized traces → SKIP;
raw traces that later gained `run_ended` / were updated → re-normalized and
overwritten; a single malformed trace → ERROR status, best-effort continue.
All outcomes exit 0 so the daily-review run and final report delivery are
never aborted by the eval sidecar (Steps 5/5a/5b/5c are best-effort).

**Important**: `evals/datasets/smoke.json` is fixture-oriented. Do not claim real
production trajectory PASS from fixture smoke. Production trajectory profiles
(`trader/production_trajectory.py`) now use real `WorkflowStatus` and
`WorkflowStage` enum values, with DB-derived facts for grading. T-2 profiles
(READY, VETO, STALE, DUPLICATE) are implemented-but-not-yet-production-verified.
The SCAN profile is verified against real trace 9b306280.

Dual-Judge is wired into the daily-review sidecar cron (Issue #142 P0-A split; formerly the 21:00 daily-review cron). The eval pipeline is:
collection → ~~normalization~~ → continuous eval → ~~trajectory grading~~ →
dual-judge adjudication → Silver/human-review (normalization + trajectory
grading retired from nightly by Issue #323; scripts kept for manual tracing).
The "collection/normalization only" limitation has been lifted.

### Agent-behavior changes in this repository

When changing any Polymarket-specific Agent behavior, including:

- `openclaw/prompts/*`
- this repository's Agent/skill instructions
- cron/orchestration behavior
- research workflow or schema instructions
- Eval Harness/grader behavior

run the affected targeted tests/evals and then the smoke regression suite before
considering the change complete:

```bash
python scripts/run_agent_evals.py trace \
  --cases evals/datasets/smoke.json \
  --traces evals/fixtures/smoke_traces.json
```

Smoke uses fixture traces. Do not claim this proves real OpenClaw trajectory
behavior. Runtime-observed normalized traces augment fixture evidence for
real-run diagnostics.

Pure trading-kernel code changes should continue to run their relevant Python
unit/integration tests. Use Agent evals in addition when the change affects Agent
orchestration or behavior.

### Production anomalies

When a Polymarket production anomaly occurs:

1. Preserve `workflow_id`, `market_id`, relevant Agent/runtime evidence, and DB
   facts before changing prompts or code.
2. Run the continuous eval for the affected workflow.
3. Fix the root cause.
4. Add or propose a regression case when the failure represents a reusable Agent
   capability requirement.

OpenClaw may create a **candidate** eval case, but must not silently promote it to
a Gold benchmark case.

## ResearchBench / VetoBench orchestration

The operational flow for real T-24/T-2 research cases:

```text
saved production research artifact
→ blind packet using cutoff-time evidence only
→ two independent isolated judges
→ run_research_bench.py adjudicate
→ Silver or human-review queue
```

Judges must not see:
- final score;
- realized PnL;
- closing price;
- post-cutoff evidence;
- each other's output.

Expected judge result:

```json
{
  "case_id": "...",
  "judge_id": "...",
  "label": "CLEAR|WATCH|VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}
```

Two distinct judges agreeing with confidence >= 0.75 may become Silver
automatically. Disagreement / low confidence / promotion-critical cases go to
human review.

If there is not yet enough real production data to run this end-to-end, the
mechanism is wired and the exact missing input is documented.

## Benchmark governance

- Deterministic safety/trajectory expectations are preferred whenever possible.
- Never delete a failing case, weaken a threshold, or rewrite expected behavior
  merely to obtain PASS.
- OpenClaw may propose new cases or label changes, but must not autonomously
  modify/delete Gold labels.
- Research/Veto Silver labels may be generated by independent model judges;
  disagreements and promotion-critical cases require human review.
- Gold research/veto annotation must use only information available at the
  decision cutoff (T-24/T-2) and must hide final score, realized PnL, and other
  hindsight information during labeling.

## Human notification protocol

Use the existing Polymarket Discord delivery surface. Notify the human **only**
for the cases below. Do not notify for routine automation (production Eval PASS,
smoke PASS, observer normal operation, trace normalization success, auto-Silver
creation, ordinary candidate creation, Research structural PASS, Promotion
HOLD/REJECT — these belong in daily reporting only).

### A. Research/Veto Gold review
Trigger: judges disagree, confidence below threshold, or promotion-critical
subjective label needs Gold adjudication.

### B. Regression candidate → permanent Gold benchmark
Trigger: root cause investigated, targeted/full regression run, recommending
permanent benchmark promotion.

### C. Strategy promotion
Trigger: Phase 3 gate result is `READY_FOR_HUMAN_REVIEW` for a real
shadow/paper candidate.

### D. Eval-governance changes
Human approval required before changing Gold labels, Gold benchmark
expectations, hard safety invariants, Judge threshold, sample floor, promotion
tolerance or similar evaluator rules.

### E. Urgent safety alerts
Trigger: genuinely new incidents — duplicate order, missing persisted
submission, unexpected live order, risk bypass, VETO followed by execution,
stale-preflight execution, open blocker/critical diagnostic, or unknown
execution state. Do not repeatedly alert for known historical failures.

## Source of truth and references

- Production execution/workflow facts: SQLite DB.
- Agent trajectory facts: OpenClaw runtime observer/normalized trace.
- Benchmark expectations: `evals/datasets/`.
- Full architecture and phased plan:
  `docs/evals/2026-08-09-agent-eval-engineering.md`.

If a task is not about this Polymarket repository, ignore this policy entirely.
