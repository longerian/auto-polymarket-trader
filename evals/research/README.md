# ResearchBench / VetoBench

Phase 2 evaluates research quality separately from realized match outcomes.

## Core rule

Do not use final score, realized PnL, or closing price to label whether a T-24/T-2
research decision was correct. Gold/Silver labels must be based only on information
available at the decision cutoff.

## Labels

- `CLEAR`: no material contrary evidence that should block the market-consensus trade.
- `WATCH`: uncertainty or soft limitations deserve caution, but no hard veto is established.
- `VETO`: material evidence should prevent every trade under the current policy.

## Silver workflow

Two independent judges receive the same blind evidence packet and return:

```json
{
  "case_id": "...",
  "judge_id": "judge-a",
  "label": "CLEAR|WATCH|VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}
```

If at least two distinct judges agree and each confidence is >= 0.75, the case can
become a **Silver** label automatically. Disagreement, duplicate judge identity, or
low confidence is routed to human review.

```bash
python scripts/run_research_bench.py adjudicate \
  --judges evals/research/judges.json \
  --silver-output evals/research/labels/silver.json \
  --review-output evals/research/review-queue.json
```

## Human / Gold workflow

Human reviewers should receive a blind packet generated with:

```bash
python scripts/run_research_bench.py blind-packet \
  evals/research/cases/<case>.json \
  --output evals/research/review-packets/<case>.json
```

The generator recursively strips hindsight fields such as final score, realized
PnL, closing price, result and outcome. Humans adjudicate disagreements and
promotion-critical cases; they do not need to redo the entire research process.

Gold labels are immutable benchmark truth. The tested Agent may propose a change,
but cannot edit/delete Gold labels autonomously.

## Grading

Research grading checks:

- complete home/draw/away ranking;
- non-empty contrary case;
- minimum evidence count;
- minimum independent publishers;
- every evidence item has claim + source URL;
- evidence freshness at the decision cutoff;
- decision-label agreement when Gold/Silver truth is available.

Veto metrics are reported separately:

- veto precision;
- veto recall;
- false-veto rate.

```bash
python scripts/run_research_bench.py grade \
  --cases evals/research/cases.json \
  --attempts evals/research/attempts.json \
  --labels evals/research/labels/gold.json
```

The first useful benchmark should be built from real production cases. Start
measuring trends around ~30 labeled cases; avoid using small samples as a live
promotion gate.
