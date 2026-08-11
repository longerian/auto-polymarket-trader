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
| `pair_keys` | string[] | Pair identity keys |
| `paired_metrics` | object | Full paired evaluation (see below) |
| `baseline_eval` | object\|null | Baseline Eval evidence |
| `candidate_eval` | object\|null | Candidate Eval evidence |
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
| `coverage_rate` | float | Fraction of pairs with a trade/recommendation |
| `no_trade_rate` | float | Fraction of pairs blocked by both |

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
strategy_key + market_id + decision_phase + research_run_id
```

Both baseline and shadow must share the same market, decision phase, and
research lineage to be paired. T24 and T2 decisions are never cross-paired.

## Actual Execution Metrics

Realized live PnL is kept **separate** from hypothetical decision metrics.
Shadow realized PnL is never fabricated — only baseline (live) execution
metrics are reported.

## Promotion Gate Integration

The paired promotion gate is read-only and extends the existing promotion gate:

- Missing/incomplete candidate evidence → **HOLD**
- Hard Eval failure → **REJECT**
- Enough paired samples + no configured regressions + required Eval pass
  → **READY_FOR_HUMAN_REVIEW**
- `mutation_performed` is always `false`
- No auto-promote

## CLV Status

CLV (Conditional Logic Value) remains deferred unless authoritative.
The report always includes `clv_status: "unavailable/not_authoritative"`
as an evidence gap.
