# ResearchBench / VetoBench Runtime Orchestration

## Status: MECHANISM WIRED — AWAITING PRODUCTION DATA

### What's implemented

1. **Blind packet creation**: `python scripts/run_research_bench.py blind-packet <case.json> --output <output.json>`
   - Strips hindsight fields (final score, realized PnL, closing price, post-cutoff evidence)
   - Preserves only evidence available at decision cutoff

2. **Judge adjudication**: `python scripts/run_research_bench.py adjudicate --judges <judges.json> --silver-output <silver.json> --review-output <review.json>`
   - Two judges with confidence >= 0.75 agreeing → Silver auto-promotion
   - Disagreement / low confidence / promotion-critical → human review queue

3. **Research case grading**: `python scripts/run_research_bench.py grade --cases <cases.json> --attempts <attempts.json> --labels <labels.json>`

### What's missing for end-to-end production runs

The orchestration path requires **two independent isolated model judges** to evaluate blind packets. This needs:

1. **Judge prompt template**: A structured prompt that presents the blind packet and asks for CLEAR/WATCH/VETO + confidence + rationale. Must enforce no-hindsight constraints.
2. **Judge execution**: Two separate model calls (different sessions or different models) to ensure independence.
3. **Judge result aggregation**: Combine judge outputs into the JSON format expected by `parse_judges()`.

### How to run when data is ready

```bash
# 1. Create blind packet from a saved production research artifact
python scripts/run_research_bench.py blind-packet \
  data/research-bench/cases/<case-id>.json \
  --output data/research-bench/blind/<case-id>.json

# 2. Run two independent judges (manually or via isolated sessions)
# Judge A writes to data/research-bench/judges/<case-id>-a.json
# Judge B writes to data/research-bench/judges/<case-id>-b.json

# 3. Adjudicate
python scripts/run_research_bench.py adjudicate \
  --judges data/research-bench/judges/<case-id>-combined.json \
  --silver-output data/research-bench/silver/<date>.json \
  --review-output data/research-bench/review/<date>.json
```

### Judge result JSON format

```json
[
  {
    "case_id": "...",
    "judge_id": "judge-a",
    "label": "CLEAR",
    "confidence": 0.85,
    "material_evidence_ids": ["evidence-1", "evidence-2"],
    "rationale": "..."
  },
  {
    "case_id": "...",
    "judge_id": "judge-b",
    "label": "CLEAR",
    "confidence": 0.80,
    "material_evidence_ids": ["evidence-1"],
    "rationale": "..."
  }
]
```

### Constraints

- Judges must NOT see: final score, realized PnL, closing price, post-cutoff evidence, each other's output
- Two distinct judges agreeing with confidence >= 0.75 → Silver
- Disagreement / low confidence / promotion-critical → human review
- Gold promotion always requires human approval
