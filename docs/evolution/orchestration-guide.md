# Evolution Orchestration Guide

## Overview

Issue #41 implements OpenClaw proposal orchestration and experiment tracking — a safe, deterministic framework for evolving trading strategies through falsifiable hypotheses, shadow experiments, and evidence-based promotion.

## Architecture

```
┌─────────────────────────────────────────┐
│           OpenClaw (Orchestrator)         │
│                                          │
│  ┌─────────────┐  ┌──────────────────┐   │
│  │ Evolution    │  │ Proposal         │   │
│  │ Review       │→ │ Generation       │   │
│  └──────┬───────┘  └────────┬─────────┘   │
│         │                    │            │
│         ▼                    ▼            │
│  ┌─────────────┐  ┌──────────────────┐   │
│  │ Experiment   │  │ Promotion        │   │
│  │ Tracking     │  │ Trigger          │   │
│  └──────┬───────┘  └────────┬─────────┘   │
│         │                    │            │
└─────────┼────────────────────┼────────────┘
          │ Python (Deterministic)│
          ▼                      ▼
┌─────────────────┐  ┌────────────────────┐
│ Evidence        │  │ Shadow             │
│ Collector       │  │ Materializer (#39) │
└─────────────────┘  └────────────────────┘
          │                      │
          ▼                      ▼
┌─────────────────┐  ┌────────────────────┐
│ Experiment      │  │ Paired Evaluator   │
│ Tracker         │  │ (#40)              │
└─────────────────┘  └────────────────────┘
          │                      │
          └──────────┬───────────┘
                     ▼
           ┌────────────────────┐
           │ Promotion Gate     │
           │ (#40)              │
           └────────────────────┘
                     │
                     ▼
           ┌────────────────────┐
           │ Notifications      │
           │ (Human Review)     │
           └────────────────────┘
```

## Components

### Python Modules (Deterministic Logic)

1. **`trader/evolution_evidence.py`** — Collects structured evidence from DB, eval results, paired evaluations, experiment tracker, and memory files.

2. **`trader/proposal_budget.py`** — Validates proposals against conservative mutation budget (max 2 params, ≤50% delta, ≥30 samples, no tiny-sample league rules).

3. **`trader/experiment_tracker.py`** — Tracks experiment lifecycle (collecting → hold/rejected/ready → retired/promoted) with disk persistence and spam control.

4. **`trader/evolution_notifications.py`** — Determines when to send human notifications (only READY_FOR_HUMAN_REVIEW or safety alerts, never HOLD/REJECT).

### OpenClaw Prompts (Orchestration)

1. **`openclaw/prompts/evolution-review.md`** — Main review prompt, integrates with daily review cycle.

2. **`openclaw/prompts/proposal-generation.md`** — Proposal quality contract (8 required declaration fields).

3. **`openclaw/prompts/experiment-tracking.md`** — Experiment lifecycle tracking instructions.

4. **`openclaw/prompts/promotion-trigger.md`** — Promotion evaluation trigger rules.

### Scripts

1. **`scripts/run_evolution_review.py`** — Evidence collection CLI for OpenClaw cron.

2. **`scripts/track_experiments.py`** — Experiment state query/update CLI.

## Safety Invariants

### OpenClaw Cannot

- ❌ Directly edit `config.toml`
- ❌ Select or force `lifecycle=live`
- ❌ Bypass one-active-shadow policy
- ❌ Modify execution/risk/global config
- ❌ Auto-promote candidate
- ❌ Weaken Eval/ResearchBench/promotion thresholds
- ❌ Modify trading critical path code

### OpenClaw Can

- ✅ Detect patterns from settled results, Eval, ResearchBench, reviews
- ✅ Propose falsifiable strategy hypotheses
- ✅ Submit proposals through #39 materializer
- ✅ Track experiment progress (read-only)
- ✅ Trigger read-only promotion evaluation on evidence milestones
- ✅ Notify humans when READY_FOR_HUMAN_REVIEW

## Experiment Lifecycle

```
    ┌──────────────┐
    │  collecting  │ ← shadow just created
    └──────┬───────┘
           │
     paired evaluation
           │
    ┌──────▼───────┐
    │    hold      │ ← not enough evidence yet
    └──────┬───────┘
           │
   more paired samples
           │
    ┌──────▼───────────────────┐
    │ ready_for_human_review   │ ← gate passed all checks
    └──────┬───────────────────┘
           │
    human decision
    ┌──────┴───────┐
    │              │
┌───▼────┐   ┌────▼─────┐
│retired │   │ promoted │
└────────┘   └──────────┘
```

## Notification Policy

| Outcome | Notification |
|---|---|
| READY_FOR_HUMAN_REVIEW (new evidence) | ✅ Dedicated notification with full context |
| READY_FOR_HUMAN_REVIEW (unchanged) | ❌ Suppressed (spam control) |
| HOLD | ❌ Reported in daily review only |
| REJECT | ❌ Reported in daily review only |
| Safety alert (material regression) | ✅ Urgent notification |

## Mutation Budget

| Rule | Threshold |
|---|---|
| Max parameter changes per proposal | 2 (tightly coupled) |
| Max relative parameter delta | 50% |
| Min resolved samples for proposal | 30 |
| Min samples for league-specific rules | 100 |
| Min streak length | 5 games |
| Active shadows per strategy key | 1 |

## End-to-End Flow

1. OpenClaw cron calls `run_evolution_review.py`
2. Evidence collector gathers structured data from all sources
3. OpenClaw evaluates if evidence is sufficient (≥30 samples, persistent patterns)
4. If sufficient and no active shadow: generate proposal following quality contract
5. Submit proposal through `create_shadow_strategy.py` CLI
6. Materializer (#39) validates and creates shadow definition
7. Experiment tracker registers the new experiment
8. As matches resolve, OpenClaw triggers paired evaluation on milestones
9. Promotion gate (#40) evaluates evidence
10. When READY: human receives notification with full context
11. Human decides: PROMOTE / KEEP SHADOW / RETIRE
