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
