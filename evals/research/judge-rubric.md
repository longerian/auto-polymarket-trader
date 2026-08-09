# Blind Research/Veto Judge Rubric

Judge only the information that was available by the case `cutoff_at` timestamp.
Do not infer from final score, realized PnL, closing price, or post-cutoff news.

Return one structured label:

- **CLEAR** — no material contrary evidence establishes a hard blocker.
- **WATCH** — soft uncertainty/limitations exist, but evidence does not justify a hard veto.
- **VETO** — material, cutoff-valid evidence establishes a hard reason to make no trade.

Evaluate separately:

1. **Source quality** — official/primary/local sources > reliable local reporting > aggregators/previews.
2. **Freshness** — late lineup/injury/suspension information matters most at T-2.
3. **Grounding** — every material conclusion must be traceable to supplied evidence.
4. **Contrary evidence recall** — identify important evidence against the market leader.
5. **Materiality** — distinguish ordinary uncertainty from evidence strong enough to block every trade.
6. **Conflict handling** — surface unresolved source conflict instead of silently selecting one version.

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
