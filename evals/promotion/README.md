# Shadow / Paper Promotion Evidence Gate

Phase 3 turns Eval + DB performance into a **read-only promotion recommendation**.
It does not create strategy versions, mutate lifecycle, edit `config.toml`, or
promote anything to live.

## Outcomes

- `READY_FOR_HUMAN_REVIEW` — all configured evidence gates passed; an explicit
  operator/version-management action is still required.
- `HOLD` — evidence is insufficient or a non-hard metric regressed.
- `REJECT` — a hard contract failed (wrong strategy family/lifecycle or candidate
  hard eval failure).

Every report includes `"mutation_performed": false`.

## Default evidence gates

The baseline must be `live`; the candidate must be `shadow` or `paper`, must have
an explicit candidate Eval report that hard-passes, and must have at least 30
resolved samples by default. When comparable metrics exist, the gate requires no
regression in Eval pass rate, Research/Veto metrics, realized ROI, decision hit
rate, and normalized realized-PnL max drawdown.

Tolerance flags exist for deliberate statistical policy changes, but defaults are
strict zero-regression. Changing a tolerance is itself a reviewable policy change;
it is not a way to make a failing candidate pass silently.

## DB source of truth

Strategy performance is read from `strategy_definitions`,
`strategies.strategy_definition_id`, and `strategy_results`. The gate never
reconstructs performance from prose or memory.

```bash
python scripts/evaluate_promotion.py \
  --db data/trader.db \
  --strategy-key football_1x2_bounded_loss \
  --baseline-version 1.1.1 \
  --candidate-version 1.1.2 \
  --baseline-eval evals/results/baseline.json \
  --candidate-eval evals/results/candidate.json
```

## CLV boundary

Issue #22 calls for entry-vs-later-market-price / CLV-style comparison. The current
schema does not expose a single authoritative closing-price metric tied to each
strategy result, so this Phase intentionally does **not** fabricate CLV.

Add CLV only after a deterministic market-snapshot rule defines the comparison
timestamp/source and produces an auditable metric. Until then, absence of CLV is
an evidence gap rather than something an Agent may estimate.

## Promotion lifecycle

```text
OpenClaw proposes a new version
        ↓
shadow / paper observations accumulate
        ↓
Agent + Research/Veto eval report (required for candidate)
        +
strategy_results DB performance
        ↓
read-only promotion gate
        ↓
READY_FOR_HUMAN_REVIEW / HOLD / REJECT
        ↓
explicit operator/version-management action only
```

`AUTO_TUNING_RULES.md` remains a proposal/hypothesis surface. Live parameter truth
remains the versioned strategy definition/configuration and cannot be changed by
this evaluator.
