# Proposal Schema & Shadow Materializer

**Issue:** #39  
**Date:** 2026-08-11

## Overview

This document describes the structured proposal schema and deterministic shadow
materializer that bridges Agent-generated tuning hypotheses to shadow-only
strategy definitions.

The core invariant: **the Agent may propose, Python decides whether the proposal
is valid, and only deterministic code may append a shadow strategy definition.**
No autonomous path can mutate the live strategy.

## Proposal Schema (v1)

A proposal is a JSON document emitted by the OpenClaw daily review or evolution
review step.

```json
{
  "proposal_schema_version": 1,
  "proposal_id": "evo-20260811-001",
  "strategy_key": "football_1x2_bounded_loss",
  "base_version": "1.1.1",
  "hypothesis": "A slightly larger minimum top gap may reduce ambiguous-market false positives.",
  "falsification": "Reject if paired decision return regresses after the required sample window.",
  "changes": {"minimum_top_gap": "0.12"},
  "evidence": {
    "resolved_sample_count": 30,
    "references": ["strategy_results:report-1"]
  },
  "created_at": "2026-08-11T00:00:00Z",
  "source": "openclaw-daily-review"
}
```

### Required fields

| Field | Description |
|-------|-------------|
| `proposal_schema_version` | Must be `1` |
| `proposal_id` | Unique identifier for this proposal |
| `strategy_key` | Strategy to tune (e.g. `football_1x2_bounded_loss`) |
| `base_version` | Current live version the proposal is based on |
| `hypothesis` | What the change expects to improve (non-empty) |
| `falsification` | What would disprove the hypothesis (non-empty) |
| `changes` | Parameter overrides (at least one; must be in allowlist) |
| `evidence` | Sample count and references supporting the hypothesis |
| `created_at` | ISO 8601 timestamp |
| `source` | Origin of the proposal |

### Tunable parameters for `football_1x2_bounded_loss`

- `max_loss_fraction`
- `minimum_top_probability`
- `minimum_top_gap`
- `strong_top_probability`
- `strong_top_gap`
- `standard_risk_multiplier`
- `strong_risk_multiplier`
- `minimum_evidence_sources`

### Proposal fingerprint

A SHA-256 fingerprint is computed from `strategy_key`, `base_version`, and the
sorted `changes` map. This enables idempotent dedup — the same tuning hypothesis
retried with different evidence or timestamps will not create a duplicate shadow.

## Validator

The validator (`trader.proposal.validate_proposal`) checks:

1. `base_version` matches the current live version for `strategy_key`
2. All changed parameters are in the allowlist
3. At least one change actually differs from live values
4. No duplicate proposal (via fingerprint)
5. No existing active shadow for the same strategy key

Validation results: `VALID`, `STALE_BASELINE`, `DUPLICATE`,
`ACTIVE_EXPERIMENT_EXISTS`, `UNSUPPORTED_PARAMETER`,
`SEMANTIC_INVARIANT_FAILED`.

## Shadow Materializer

The materializer (`trader.shadow_materializer.materialize_shadow`) consumes a
validated proposal and appends a new `shadow` strategy definition to `config.toml`.

### Safety rules

- Only appends `lifecycle = "shadow"` — never sets `live`
- Never edits live definition parameters
- Never retires or promotes anything
- Preserves comments and unrelated config sections
- Validates the full resulting config before writing
- Writes atomically (temp file + rename)
- Idempotent: same fingerprint → no duplicate
- At most one active shadow per strategy key

### Dry-run guarantee

`materialize_shadow(..., dry_run=True)` is **strictly side-effect free**:

- Does **not** acquire the inter-process lock
- Does **not** call `_recover_prepared_receipts()` — no receipt mutation
- Does **not** write any receipt (blocked, invalid, or active)
- Does **not** modify or delete existing prepared receipts
- The config file and receipts directory are **byte-for-byte identical**
  before and after a dry-run

### Version policy

The next version is auto-generated as `{major}.{minor+1}.0` from the highest
existing version for the strategy key. Example: live `1.1.1` → shadow `1.2.0`.

### Audit receipt

Each successful materialization writes a receipt to
`data/evolution/receipts/{fingerprint[:16]}_{sanitized_timestamp}.json`
containing:

- Proposal ID + fingerprint
- Base/shadow strategy identities
- Full parameter diff and resolved snapshot
- Implementation generation + code revision
- Timestamp + status

Receipt filenames use a fingerprint prefix and sanitized timestamp (not the
proposal_id) to prevent path traversal and ensure immutability.

## CLI

```bash
# Dry run (validate only, no write, no side effects)
python scripts/create_shadow_strategy.py \
  --proposal data/evolution/proposals/evo-20260811-001.json \
  --config config.toml \
  --dry-run

# Real run
python scripts/create_shadow_strategy.py \
  --proposal data/evolution/proposals/evo-20260811-001.json \
  --config config.toml
```

## Implementation generation decoupling

`trader/strategy_versions.py` uses an `ImplementationGeneration` enum to
dispatch strategy logic instead of hard-coded version strings. Each
`StrategyDefinitionConfig` carries an explicit `implementation_generation`
field that binds it to a specific engine.

### Explicit field (preferred)

New definitions (including all shadow variants created by the materializer)
carry an `implementation_generation` field:

```toml
implementation_generation = "bounded_loss_market_consensus_v1_1"
```

### Historical fallback (narrow)

Only known historical versions that predate the explicit field use a
hard-coded mapping:

| Version | Generation | Engine |
|---------|------------|--------|
| 1.0.x | `bounded_loss_v1_0` | `bounded_loss_strategy.py` |
| 1.1.0 | `bounded_loss_market_consensus_v1_1` | `bounded_loss_strategy_v1_1.py` |
| 1.1.1 | `bounded_loss_market_consensus_v1_1` | `bounded_loss_strategy_v1_1.py` |
| legacy | `legacy_coverage` | `strategy.py` |

Newer versions (1.2.0+, 1.5.0+, etc.) **must** carry an explicit
`implementation_generation` field — there is no broad version-regex
fallback. This ensures that incompatible engine changes are always
deliberately tagged rather than silently inherited.

### `strategy_code_revision(definition)`

The preferred call form accepts a `StrategyDefinitionConfig` and uses its
explicit `implementation_generation` field to compute the content-based code
revision. The legacy `(strategy_key, version)` string form only works for
historical pinned versions (1.0.0, 1.1.0) and the known live version (1.1.1);
newer versions require the definition-based call.
