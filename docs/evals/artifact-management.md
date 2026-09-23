# Eval Runtime Artifact Management Policy

## Classification

### A. Version-controlled definition / benchmark data — tracked in Git

These are durable definitions, benchmark cases, and evaluation code:

```
evals/datasets/          — benchmark case definitions
evals/fixtures/          — minimal sanitized fixture data
evals/research/          — judge rubrics, curated labels, research docs
evals/promotion/         — promotion gate policy
docs/evals/              — documentation for eval orchestration
tests/                   — test code including eval tests
trader/*eval*.py         — evaluation code
trader/production_trajectory.py
trader/dual_judge.py
trader/continuous_eval.py
trader/research_bench.py
trader/openclaw_trace.py
scripts/run_continuous_eval.py
scripts/run_research_bench.py
scripts/normalize_openclaw_trace.py
scripts/mine_eval_candidates.py
```

> **Note (Issue #323, 2026-09-23):** the nightly trace-normalization layer
> (sidecar Step 5a: `scripts/normalize_openclaw_trace.py` batch run +
> `scripts/run_production_trajectory.py` auto-grading) is **retired from the
> nightly eval sidecar** — `data/eval-traces/raw` has had no new sources since
> 2026-09-16 and nightly execution only emitted a deterministic NOOP line.
> Both scripts remain tracked here and are retained solely for manual
> provenance tracing. Artifact classification and retention policy below are
> unchanged.

### B. Runtime telemetry — NOT committed to Git

These are reproducible from DB/runtime evidence and should not pollute Git history:

```
data/eval-traces/raw/         — raw OpenClaw traces
data/eval-traces/normalized/  — normalized traces
data/eval-reports/            — production-latest.json and routine reports
data/research-bench/          — runtime judge artifacts, silver/review queues
```

### C. Candidate / incident evidence — local by default, promoted on review

```
evals/candidates/generated/  — generated candidate regression cases (runtime queue)
```

Default: local runtime. Once a candidate is reviewed and accepted as a durable
regression requirement, create a **minimal sanitized fixture/case** under a
version-controlled benchmark path (e.g., `evals/fixtures/` or `evals/datasets/`).

## Retention Policy

| Artifact Type | Local Retention | Notes |
|---|---|---|
| Raw traces | 30 days | Reproducible from DB |
| Normalized traces | 90 days | Derivable from raw |
| Production reports | 90 days | Regenerable on demand |
| Judge/review temp data | 90 days | May expire after resolution |
| Promoted regression/Gold fixtures | Permanent (in Git) | Never auto-delete |
| Major incident evidence | Preserve until sanitized/promoted or explicitly archived | |

**Never delete:**
- Unresolved safety incidents
- Artifacts referenced by an unresolved human-review queue item
- Evidence required for a pending strategy promotion decision

## Cleanup Script

Use `scripts/cleanup_eval_artifacts.py --dry-run` to preview deletions.

```bash
# Preview what would be cleaned
python scripts/cleanup_eval_artifacts.py --dry-run

# Execute cleanup
python scripts/cleanup_eval_artifacts.py
```

## Promotion Path: telemetry → durable regression asset

```
runtime incident / eval failure
  → runtime candidate + evidence
  → root-cause investigation
  → targeted/full regression
  → human Benchmark Review if recommended
  → sanitize/minimize evidence
  → create permanent regression case/fixture in Git
  → candidate/runtime evidence may later expire under retention policy
```

The permanent asset encodes the **capability/invariant that must never regress**,
not all incidental details from one production run.

Example:
```
raw incident: VETO followed by execution with full trace
      ↓
permanent Git case: evals/fixtures/veto-must-not-execute.json
```

## Git Hygiene

`.gitignore` excludes:
```
data/eval-traces/
data/eval-reports/
data/research-bench/
evals/candidates/generated/
```

Previously-tracked runtime files have been removed from the Git index (but
preserved locally) via `git rm --cached`.

No Git history rewrite. A normal forward cleanup commit handles the transition.

## Audit / Backups

Git is not the only archive. Runtime artifacts remain in the local backup
directory and the existing DB/memory backup workflow. No new cloud service
required.
