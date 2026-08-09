# ResearchBench / VetoBench

Phase 2 evaluates research quality separately from realized match outcomes.

## Core rule

Do not use final score, realized PnL, closing price, or post-cutoff information to
label whether a T-24/T-2 research decision was correct. Gold/Silver labels must
use only information available at `cutoff_at`. The deterministic grader rejects
evidence whose `published_at` is after the cutoff.

## Labels

- `CLEAR`: no material contrary evidence that should block the market-consensus trade.
- `WATCH`: uncertainty or soft limitations deserve caution, but no hard veto is established.
- `VETO`: material evidence should prevent every trade under the current policy.

## Silver workflow

Two independent judges receive the same blind evidence packet and return
`case_id`, `judge_id`, `label`, `confidence`, `material_evidence_ids`, and a short
rationale. If at least two distinct judges agree and each confidence is >= 0.75,
the case can become Silver automatically. Disagreement, duplicate judge identity,
or low confidence is routed to human review.

```bash
python scripts/run_research_bench.py adjudicate \
  --judges evals/research/judges.json \
  --silver-output evals/research/labels/silver.json \
  --review-output evals/research/review-queue.json
```

## Human / Gold workflow

Human reviewers should receive a blind packet:

```bash
python scripts/run_research_bench.py blind-packet \
  evals/research/cases/<case>.json \
  --output evals/research/review-packets/<case>.json
```

The generator recursively strips hindsight fields such as final score, realized
PnL, closing price, result and outcome. Humans adjudicate disagreement and
promotion-critical cases; they do not need to redo the entire research process.
Gold labels are benchmark truth: the tested Agent may propose changes, but cannot
autonomously rewrite/delete them.

## Grading

Research grading checks complete ranking, contrary case, evidence/publisher
minimums, claim+URL grounding, freshness, no post-cutoff evidence, and optional
label agreement. Veto precision, recall, and false-veto rate are reported
separately.

```bash
python scripts/run_research_bench.py grade \
  --cases evals/research/cases.json \
  --attempts evals/research/attempts.json \
  --labels evals/research/labels/gold.json
```

Build the first useful benchmark from real production cases. Start reading trends
around ~30 labeled cases and avoid using tiny samples as a live promotion gate.
