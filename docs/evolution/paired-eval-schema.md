# Paired Evaluation Report Schema (Issue #40)

## Overview

The paired live-vs-shadow evaluator produces apples-to-apples comparison
evidence for promotion decisions. It evaluates a shadow strategy against
the live baseline on the **same historical decision opportunities**.

## CLI Usage

```bash
python scripts/evaluate_shadow_experiment.py \
  --db data/trader.db \
  --strategy-key football_1x2_bounded_loss \
  --baseline-version 1.1.1 \
  --candidate-version 1.2.0 \
  --baseline-eval data/eval/baseline-results.json \
  --candidate-eval data/eval/candidate-results.json \
  --output data/evolution/experiments/<id>/paired-eval.json
```

### Exit Codes

- `0`: READY_FOR_HUMAN_REVIEW
- `1`: HOLD or REJECT

## Report Schema

The output JSON has two top-level keys:

### `evidence_bundle`

| Field | Type | Description |
|---|---|---|
| `baseline_strategy_version` | string | Baseline (live) version |
| `candidate_strategy_version` | string | Candidate (shadow) version |
| `pair_count` | int | Number of paired observations |
| `pair_keys` | string[] | Pair identity keys (from single-read snapshot) |
| `paired_metrics` | object | Full paired evaluation (see below) |
| `baseline_eval` | object\|null | Baseline Eval evidence (with provenance) |
| `candidate_eval` | object\|null | Candidate Eval evidence (with provenance) |
| `researchbench_metrics` | object\|null | ResearchBench/VetoBench metrics |
| `evidence_gaps` | string[] | Identified evidence gaps |
| `clv_status` | string | Always "unavailable/not_authoritative" |
| `mutation_performed` | bool | Always false |

### `promotion_gate`

| Field | Type | Description |
|---|---|---|
| `outcome` | string | HOLD \| REJECT \| READY_FOR_HUMAN_REVIEW |
| `checks` | object | Named boolean checks |
| `reasons` | string[] | Failed check names |
| `paired_evaluation` | object | Same as `evidence_bundle.paired_metrics` |
| `candidate_eval` | object\|null | Candidate Eval evidence |
| `mutation_performed` | bool | Always false |

## Paired Metrics Structure

Each group (overall, subgroups) contains:

| Field | Type | Description |
|---|---|---|
| `sample_count` | int | Number of paired samples in this group |
| `baseline_hit_rate` | float | Baseline decision hit rate |
| `shadow_hit_rate` | float | Shadow decision hit rate |
| `delta_hit_rate` | float | Shadow - baseline hit rate |
| `baseline_cumulative_return` | float | Sum of baseline one-share returns |
| `shadow_cumulative_return` | float | Sum of shadow one-share returns |
| `delta_cumulative_return` | float | Shadow - baseline cumulative |
| `baseline_mean_return` | float\|null | Mean baseline return |
| `shadow_mean_return` | float\|null | Mean shadow return |
| `delta_mean_return` | float\|null | Shadow - baseline mean |
| `baseline_median_return` | float\|null | Median baseline return |
| `shadow_median_return` | float\|null | Median shadow return |
| `delta_median_return` | float\|null | Shadow - baseline median |
| `baseline_max_drawdown` | float | Max drawdown on baseline return sequence |
| `shadow_max_drawdown` | float | Max drawdown on shadow return sequence |
| `delta_max_drawdown` | float | Shadow - baseline drawdown |
| `coverage_rate` | null | **Unavailable** — no authoritative recommendation/decision source persisted |
| `no_trade_rate` | null | **Unavailable** — no authoritative recommendation/decision source persisted |

### Coverage / No-Trade Metric Status

Coverage and no-trade rates are **unavailable** (`null`). These metrics
would require an authoritative persistent decision/recommendation source
to distinguish "no recommendation issued" from "recommendation blocked".
`execution_status` is **not** a valid proxy because it represents
fills/cash execution, not recommendation/block state.

The evidence gap `coverage_metric_unavailable` is always reported.
Per issue #40, missing coverage must **not** permanently block
`READY_FOR_HUMAN_REVIEW` — the authoritative coverage/no-trade
persistence is deferred to **#41**.

## Subgroups

- `subgroup_t24`: T24 phase pairs
- `subgroup_t2`: T2 phase pairs
- `subgroup_strong`: Pairs where shadow has strong signal (risk_budget_multiplier >= 1.0)
- `subgroup_standard`: Pairs where shadow has standard signal
- `subgroup_leagues`: Per-league buckets (minimum 5 samples to report)

## Sample Confidence Tiers

| Tier | Sample Count | Description |
|---|---|---|
| `insufficient` | < 30 | Exploratory; not enough for evaluation |
| `low_confidence` | 30–99 | Evaluable but low confidence |
| `stronger_evidence` | >= 100 | Stronger evidence for promotion |

## Pair Identity

A pair is defined by:

```
strategy_key + market_id + decision_phase + research_run_id + market_snapshot_id
```

Both baseline and shadow must share the same market, decision phase,
research lineage, **and authoritative market snapshot** to be paired.
T24 and T2 decisions are never cross-paired. Different market snapshots
for the same market/phase/research are correctly treated as unpaired.

### Duplicate Pair Detection

If two or more rows produce the same pair identity, the evaluation
**fails closed** (raises `ValueError`) rather than silently inflating
`pair_count`.

### Single-Read Snapshot Consistency

The entire report is built from a **single read-only transaction**.
The CLI does not issue separate DB queries for pair keys and metrics,
eliminating the risk of inconsistent data if settlements change between
reads.

## Lineage Integrity

The `lineage_integrity_ok` flag (on `PairedEvaluationResult`) is **True**
only when every paired strategy has a matching `research_runs` row with
consistent `market_id` and `phase`. Two conditions set it to **False**:

1. **Mismatch** — a `research_runs` row exists but its `market_id` or
   `phase` differs from the strategy record.  These pairs are excluded
   from metrics and reported in `evidence_gaps` as
   `research_lineage_mismatch: …`.

2. **Missing** — no `research_runs` row exists for the strategy's
   `research_id`.  The INNER JOIN in the paired query silently drops
   these pairs.  A dedicated detection query catches them and reports
   them in `evidence_gaps` as `research_lineage_missing: …`.

When `lineage_integrity_ok` is False, the promotion gate **hard HOLDs**
regardless of sample count or Eval results.

## Eval Evidence Provenance

Eval evidence **must** include `strategy_key` and `version` fields that
match the expected baseline/candidate. This ensures the eval was actually
run against the strategy version under consideration.

| Field | Type | Description |
|---|---|---|
| `strategy_key` | string\|null | Strategy key (e.g. `football_1x2_bounded_loss`) |
| `version` | string\|null | Strategy version (e.g. `1.2.0`) |

- **Bound eval** (correct `strategy_key` + `version`): eligible for READY
- **Unbound eval** (missing `strategy_key`/`version`): → HOLD
- **Version mismatch**: → HOLD

The promotion gate checks both `candidate_eval_provenance` and
`baseline_eval_provenance`.

### Version-Bound Eval / ResearchBench Production

The `wrap_eval_with_version` helper has been **removed**.  Generic Eval
results must not be retroactively packaged as version-bound evidence.
Version-bound Eval and ResearchBench artifact production is tracked in
**#41**, which will add `strategy_key`/`version` emission directly to
Eval producers.

### ResearchBench Provenance

ResearchBench/VetoBench metrics similarly require `strategy_key` and
`version` for provenance validation.

## Actual Execution Metrics

Realized live PnL is kept **separate** from hypothetical decision metrics.
Shadow realized PnL is never fabricated — only baseline (live) execution
metrics are reported.

## Promotion Gate Integration

The paired promotion gate is read-only and extends the existing promotion gate:

- Missing/incomplete candidate evidence → **HOLD**
- Unbound or version-mismatched candidate eval → **HOLD**
- **Research lineage mismatch or missing → hard HOLD** (regardless of sample count)
- Hard Eval failure → **REJECT**
- Enough paired samples + no configured regressions + required Eval pass
  + all provenance checks pass + lineage integrity OK
  → **READY_FOR_HUMAN_REVIEW**
- Coverage metric unavailable is **informational only** (not a hard blocker)
- `mutation_performed` is always `false`
- No auto-promote

## CLV Status

CLV (Conditional Logic Value) remains deferred unless authoritative.
The report always includes `clv_status: "unavailable/not_authoritative"`
as an evidence gap.
