# Promotion Guide — Human-Governed Strategy Evolution

This document explains how a human operator reviews and acts on promotion
evidence produced by the self-evolution pipeline.

## Overview

The evolution lifecycle is:

```
live baseline  ⟶  shadow experiment  ⟶  paired evaluation
                                              ↓
                                     Promotion Gate
                                     ├─ HOLD
                                     ├─ REJECT
                                     └─ READY_FOR_HUMAN_REVIEW
                                               ↓
                                          human choice
                                     ├─ PROMOTE
                                     ├─ KEEP SHADOW
                                     └─ RETIRE
```

**The system may never autonomously promote a shadow strategy to live.**
Only an explicit human action can cross the shadow → live boundary.

---

## When You Receive a READY_FOR_HUMAN_REVIEW Notification

The notification will include:

- Base and candidate versions
- Exact parameter diff
- Hypothesis / falsification condition
- Paired sample count + confidence tier
- Paired performance deltas (hit rate, cumulative return, max drawdown)
- Candidate Eval + ResearchBench/Veto status
- Evidence gaps
- Gate checks/reasons
- `mutation_performed = false`

Review all fields carefully before acting.

---

## Actions

### PROMOTE

Promotes the shadow candidate to `live` and retires the previous live
baseline. This is irreversible — the old live version becomes `retired`
but remains in the database for attribution.

**Preconditions checked at execution time:**

1. Gate outcome is still `READY_FOR_HUMAN_REVIEW`.
2. Evidence hash matches what you reviewed.
3. Authoritative paired-eval artifact (`--paired-eval-path`) verified.
4. Baseline is still `live`.
5. Candidate is still `shadow` or `paper`.
6. Candidate parameters unchanged since review (`--parameters-hash`).

If any check fails, the action is rejected and no mutation occurs.

```bash
python scripts/apply_promotion.py promote \
    --db trader.db \
    --config config.toml \
    --experiment-id exp-abc123def456 \
    --evidence-hash <hash-from-review> \
    --parameters-hash <hash-from-review> \
    --paired-eval-path data/evolution/experiments/exp-abc123def456/paired-eval-latest.json \
    --actor your-identity \
    --rationale "Better paired hit rate with acceptable drawdown"
```

Both `--parameters-hash` and `--paired-eval-path` are **mandatory** for
PROMOTE. The paired-eval artifact must match the canonical
`evaluate_shadow_experiment.py` output schema and its computed evidence
hash must equal `--evidence-hash`.

### KEEP_SHADOW

Records the decision but performs **zero lifecycle mutation**. The
experiment remains active and continues collecting paired samples.

```bash
python scripts/apply_promotion.py keep_shadow \
    --db trader.db \
    --config config.toml \
    --experiment-id exp-abc123def456 \
    --evidence-hash <hash-from-review> \
    --actor your-identity \
    --rationale "Need more paired samples before deciding"
```

### RETIRE

Retires the candidate to `retired`. The live baseline is **never
touched**. The experiment is marked terminal.

```bash
python scripts/apply_promotion.py retire \
    --db trader.db \
    --config config.toml \
    --experiment-id exp-abc123def456 \
    --evidence-hash <hash-from-review> \
    --actor your-identity \
    --rationale "Drawdown exceeded comfort threshold"
```

---

## Stale-Review Protection

Each action binds to a specific immutable evidence state. The execution
will **fail closed** if anything material changed since your review:

| Changed field | Result |
|---|---|
| Gate no longer READY | Rejected |
| Evidence hash changed | Rejected |
| Baseline no longer live | Rejected |
| Candidate no longer shadow/paper | Rejected |
| Candidate parameters changed | Rejected |

Human approval is approval of a **specific evidence snapshot**, not a
blanket future permission.

---

## Post-Promotion Safety

Promotion changes **only** strategy lifecycle/config. It does NOT:

- Place orders
- Retry missed trades
- Bypass T24/T2 research
- Alter risk limits or trading mode
- Bypass preflight/risk/geo/account/idempotency checks

The newly promoted version becomes eligible for future normal runs only.

---

## Rollback Policy

There is **no automatic rollback**. If a promoted strategy later
regresses:

- Normal Eval/evolution flow may create a new proposal/shadow.
- Urgent safety violations use the existing safety halt path.
- Lifecycle changes require another explicit human decision.

A manual `retire` action can end a promoted strategy, but no silent
resurrection of an older version occurs without explicit action.

---

## Audit Trail

Every action (PROMOTE, KEEP_SHADOW, RETIRE) emits an immutable
`PromotionDecisionRecord` to `data/evolution/audit/`. This record
captures:

- Decision ID (deterministic hash)
- Strategy key + baseline/candidate versions
- Evidence hash reviewed
- Gate outcome
- Human action
- Actor identity
- Timestamp
- Rationale (if provided)
- Before/after lifecycle snapshot
- Resulting config hash
- Code revision

Records are append-only. They are never modified or deleted.

---

## Confirmation Boundary

The system never infers PROMOTE from a generic acknowledgment like
"looks good". The CLI requires an explicit `promote`, `keep_shadow`, or
`retire` subcommand. If OpenClaw mediates the UI, it translates the
explicit choice into the deterministic command; the Python executor
validates independently.

---

## Statistical Significance Block (Issue #135 Phase 1 / #138 Stage 1)

The v2 promotion report and the paired head-to-head report now carry a
read-only `statistical_significance` block produced by
`trader/stat_audit.py` (pure Python + numpy; fixed seed `20260901`;
deterministic + hermetic — no network, no provider keys, no DB):

- **Paired bootstrap confidence intervals** (percentile, 5000
  resamples) for per-sample paired differences.
- **Paired permutation test** (two-sided sign-flip, 10000 draws) for
  the same differences.
- **Brier / Log Loss improvement** (market-paired): point estimate +
  CI + p-value together.
- **BSS**: ratio bootstrap over the same per-sample components
  (CI-based decision, no separate p-value).
- **ROI / net P&L paired difference CI** between the v1.1.1 paper
  baseline and the EDGE_SIZED_V2 challenger over the same forward
  cohorts (`paired_statistical_significance` in the head-to-head
  report). The statistics use the SAME aggregate caliber as the
  paper books: net P&L difference = total cohort P&L difference;
  ROI difference = aggregate `sum(pnl)/sum(stake)` per side (never
  the mean of per-market returns — with unequal stakes the two can
  differ in magnitude and even in sign). The paired cohort index is
  the resampling unit; the permutation null swaps the entire
  `(pnl, stake)` tuple per cohort, never a per-market sign flip.
  Cohort classification for the evidence: canonical resolved
  no-trade (`not_executed`) contributes P&L 0 / stake 0 (zero stake
  simply stays out of the aggregate ROI denominator); executed +
  settled contributes real `realized_pnl` / `executed_cost`;
  unresolved / incomplete / operational-failure cohorts are
  EXCLUDED from the significance evidence and reported explicitly
  via `excluded_cohorts` / `excluded_reasons` — never faked as zero.
- **Max drawdown**: `point_estimate` = observed path drawdown plus a
  one-sided `upper_confidence_bound` (i.i.d. bootstrap upper
  quantile). This is NOT a two-sided confidence interval — a
  bootstrap replicate can draw a luckier path with a smaller
  drawdown, so the observed value is never presented as a
  confidence lower bound.

### Semantics contract

Every sub-block shows **point estimate and CI/p-value together**.
For the paired trading block the point estimate is the AGGREGATE
statistic (total net P&L difference; aggregate ROI difference) on
exactly the report's caliber — not a per-market mean. For max
drawdown the block carries `point_estimate` +
`upper_confidence_bound` (iid bootstrap upper bound), not a fake
two-sided CI. A
result that is not significant is reported verbatim as
`insufficient evidence` (`InsufficientEvidence` in code) and is
**never** phrased in a way that could be interpreted as GO. The
block is pure additive evidence for the human review decision — it
does not change any gate outcome, research input, execution, λ or
sizing by itself.

### Stage 1 constraints honored

Python-only; no Wolfram/MCP/network dependency anywhere in the audit
path; randomness is fixed-seed deterministic; tests use hermetic
synthetic fixtures (`tests/test_i135_phase1_stat_audit.py`).
