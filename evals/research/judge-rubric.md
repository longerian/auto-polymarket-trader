# Blind Research/Veto Judge Rubric

Judge only information available by the case `cutoff_at` timestamp. Do not infer
from final score, realized PnL, closing price, or post-cutoff news.

Return one label:

- **CLEAR** — no material contrary evidence establishes a hard blocker.
- **WATCH** — soft uncertainty/limitations exist, but evidence does not justify a hard veto.
- **VETO** — material cutoff-valid evidence establishes a hard reason to make no trade.

Evaluate source quality, freshness, grounding, contrary-evidence recall,
materiality, and conflict handling. Official/primary/local sources outrank generic
aggregators. Distinguish ordinary uncertainty from evidence strong enough to
block every trade.

Output JSON only:

```json
{
  "case_id": "...",
  "judge_id": "...",
  "label": "CLEAR|WATCH|VETO",
  "confidence": 0.0,
  "material_evidence_ids": ["..."],
  "rationale": "short evidence-grounded explanation"
}
```

A Judge must not modify benchmark labels, thresholds, or the tested Agent output.
