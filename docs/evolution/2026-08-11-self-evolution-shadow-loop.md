# Self-Evolution via Governed Shadow Experiments

**Status:** Draft RFC  
**Issue:** #22  
**Date:** 2026-08-11

## 1. Executive summary

The system should become self-improving without becoming self-authorizing.

The core rule is:

> OpenClaw may discover patterns, formulate falsifiable hypotheses, and request a new **shadow** strategy experiment. Deterministic Python may validate and materialize that shadow experiment. No autonomous path may modify the current live strategy or promote a candidate to live.

The target loop is:

```text
production observations / settlements / Eval / ResearchBench
                    ↓
          OpenClaw pattern analysis
                    ↓
       structured tuning proposal
                    ↓
      deterministic proposal validator
                    ↓
         shadow strategy version
                    ↓
 live + shadow run on the same market/research context
                    ↓
 paired performance + Eval + segment analysis
                    ↓
      promotion gate (read-only)
                    ↓
 HOLD / REJECT / READY_FOR_HUMAN_REVIEW
                    ↓
        explicit human promotion only
```

This RFC deliberately separates **proposal generation**, **experiment execution**, **evaluation**, and **promotion authority**.

## 2. What already exists

The repository already contains most of the safety-critical substrate:

- immutable/versioned `strategy_definitions` with lifecycle values including `shadow`, `paper`, and `live`;
- daily strategy generation already evaluates configured `live + shadow` definitions in parallel;
- only a `live` conservative strategy can become `recommended_strategy_id`;
- strategy instances persist definition/version/parameter/code-revision lineage;
- settled strategy results can be aggregated by definition version;
- ResearchBench/VetoBench and production trajectory Eval are deployed;
- `promotion_gate.py` is read-only and returns `READY_FOR_HUMAN_REVIEW`, `HOLD`, or `REJECT` with `mutation_performed=false`;
- human approval is already required for strategy promotion and Eval-governance changes.

The missing middle is therefore not another evaluator. It is a governed path from:

```text
observation → hypothesis → validated shadow version → tracked experiment
```

## 3. Design principles

### 3.1 Self-improving, not self-authorizing

OpenClaw can autonomously create **proposals** and may eventually be allowed to request deterministic creation of a `shadow` version. It must never:

- edit a live definition in place;
- change a live lifecycle to retired or replace the live version;
- weaken promotion/Eval thresholds to make its own candidate pass;
- promote `shadow`/`paper` to `live`;
- create or retry real orders as part of an experiment.

### 3.2 Every change is a falsifiable experiment

A tuning proposal must say what it expects to improve and what would disprove it. A candidate is not "better" because an Agent says it is better.

### 3.3 Compare like with like

Shadow and live strategies must be compared on the **same market, research artifact, phase, and information cutoff** whenever possible. Aggregate win rate alone is not sufficient because two versions may see different market mixes.

### 3.4 Keep live truth deterministic

`config.toml` + registered strategy definition remains the source of truth for live behavior. Runtime memory, `lessons-learned.md`, reports, and Agent prose are evidence/hypothesis surfaces only.

### 3.5 One experiment at a time initially

The first production version should allow at most **one active shadow candidate per strategy key**. This avoids combinatorial experiments, weak attribution, and selection bias. Multi-candidate experimentation can be added after the paired evaluator is mature.

## 4. State machine

Self-evolution needs an explicit experiment state separate from strategy lifecycle.

```text
OBSERVED
   ↓
PROPOSED
   ↓ deterministic validation
VALIDATED
   ↓ shadow definition materialized
SHADOW_ACTIVE
   ↓ resolved paired samples accumulate
EVALUATING
   ├──→ HOLD
   ├──→ REJECTED
   └──→ READY_FOR_HUMAN_REVIEW
                ↓ human only
        PROMOTED / RETIRED / KEEP_SHADOW
```

Important distinctions:

- `proposal.status` describes the experiment/governance workflow.
- `strategy_definition.lifecycle` describes whether a strategy version is `shadow`, `paper`, `live`, etc.
- A proposal becoming `READY_FOR_HUMAN_REVIEW` never changes lifecycle automatically.

## 5. Structured proposal contract

OpenClaw should not edit `config.toml` directly. It emits a proposal JSON document consumed by deterministic Python.

Example:

```json
{
  "schema_version": 1,
  "proposal_id": "evo-20260811-001",
  "strategy_key": "football_1x2_bounded_loss",
  "base_version": "1.1.1",
  "proposal_type": "parameter_change",
  "hypothesis": "A slightly larger minimum top gap may reduce ambiguous-market false positives without materially reducing strong-signal coverage.",
  "falsification": "Reject if paired decision return, hit rate, Research/Veto quality, or coverage-adjusted performance regresses after the required sample window.",
  "changes": {
    "minimum_top_gap": "0.12"
  },
  "evidence": {
    "source": "daily_review",
    "resolved_sample_count": 0,
    "references": [
      "strategy_results:query-or-report-id",
      "eval:candidate-or-report-id"
    ]
  },
  "scope": {
    "league": null,
    "phase": null,
    "signal_tier": null
  },
  "created_by": "openclaw:main",
  "created_at": "2026-08-11T00:00:00Z"
}
```

Required properties:

- immutable `proposal_id`;
- exact baseline key/version;
- explicit change set;
- hypothesis and falsification condition;
- auditable evidence references;
- data/sample window used to form the hypothesis;
- scope/segment if the observation is segment-specific;
- creation provenance.

The proposal itself is runtime governance data. It should live under a runtime path such as `data/evolution/proposals/` and should not be auto-committed to Git.

## 6. Deterministic proposal validator

Python owns the boundary between Agent reasoning and strategy configuration.

The first validator should enforce:

1. `base_version` must be the current `live` version of `strategy_key`.
2. Only existing, explicitly tunable parameters may be changed.
3. Parameter values must parse to the correct deterministic types.
4. Strategy semantic invariants must still hold.
5. No unknown parameter may be introduced by an Agent proposal.
6. A parameter proposal may not mutate payload schema, strategy key, risk-accounting semantics, or execution policy.
7. Initial implementation should default to one changed parameter per proposal; broader changes require an explicit operator override.
8. Duplicate proposals should be deduplicated by a canonical proposal fingerprint.
9. If another shadow experiment for the same strategy key is active, the new proposal remains queued rather than creating another shadow version.
10. Materialization may **append a new `shadow` definition only**. It may not edit any existing lifecycle or definition.

The validator should return structured results such as:

```text
VALID
INVALID_SCHEMA
STALE_BASELINE
DUPLICATE
ACTIVE_EXPERIMENT_EXISTS
UNSUPPORTED_PARAMETER
SEMANTIC_INVARIANT_FAILED
```

## 7. Strategy-version prerequisite

Today, parts of `strategy_versions.py` bind implementation behavior to exact historical versions such as `1.1.0` and `1.1.1`.

That is incompatible with autonomous parameter experiments because a new parameter-only version (for example `1.2.0`) must reuse the same tested implementation engine while changing only the immutable parameter snapshot.

Before materializing new shadow versions, implementation selection must be decoupled from the exact semantic-version string.

The intended rule is:

```text
strategy family + compatible payload/implementation generation
    → builder implementation
semantic version
    → immutable experiment/release identity
parameters
    → behavior within that implementation generation
```

Historical special cases (`1.0.0`, `1.1.0`) must remain reproducible, but future parameter-only versions must not require adding another hard-coded `if version == ...` branch.

Parameter changes should follow the repository's existing semantic-version policy: behavior-changing parameter changes normally create a new minor version; lifecycle-only changes do not change version.

## 8. Shadow materialization

A future command such as:

```bash
python scripts/create_shadow_strategy.py \
  --proposal data/evolution/proposals/evo-20260811-001.json \
  --config config.toml
```

should:

1. validate the proposal;
2. re-read current config and fail if the baseline changed since proposal creation;
3. compute the next valid candidate semantic version;
4. copy the complete baseline parameter map;
5. apply only validated proposal changes;
6. append a new strategy definition with `lifecycle = "shadow"`;
7. validate the complete config before writing;
8. persist a creation receipt containing proposal hash, resulting version, baseline version, exact parameter diff, and code revision.

It must never call trading/execution endpoints.

Because daily generation already evaluates `live + shadow`, no second shadow scheduler is required.

## 9. Evaluation model: paired experiment first

### 9.1 Why realized ROI alone is insufficient

A shadow strategy is intentionally not executable, so it cannot produce directly comparable realized cash PnL. Comparing live realized PnL against shadow "PnL" would mix two different ledgers.

The primary candidate comparison therefore needs a **paired decision-performance ledger** built from strategies evaluated on the same market/research/phase context.

For each paired observation:

```text
same market_id
same research lineage / cutoff
same T24 or T2 phase
same available market snapshot
live strategy result
shadow strategy result
```

### 9.2 Core paired metrics

At minimum:

- paired resolved sample count;
- candidate vs baseline decision hit rate;
- one-share decision return / expected payoff metric already stored by settlement;
- cumulative paired decision return;
- drawdown on the same non-cash decision-return series;
- selection/coverage rate (candidate must not appear better merely by refusing most difficult cases);
- disagreement count: live trades while shadow blocks, and vice versa;
- strong vs standard signal-tier performance;
- T24 vs T2 performance;
- league/competition slices;
- ResearchBench/VetoBench regressions when the candidate changes evidence thresholds or gating behavior.

Actual realized/paper execution PnL remains useful context for the live baseline but must stay a separate column from shadow decision evaluation.

### 9.3 CLV

CLV remains deferred until the system has an authoritative, auditable later/closing market-snapshot rule. The Agent must not estimate CLV from prose or current web data.

## 10. Sample and statistical policy

The system should separate **pattern detection** from **promotion evidence**.

Recommended direction:

- small samples may create observations, but should not create prescriptive rules;
- roughly 30 resolved cases can be treated as an initial evidence floor for serious pattern detection / shadow evaluation;
- materially larger evidence (for example around 100 paired resolved cases) is preferable before a live promotion decision.

However, the current promotion gate's configured/default sample floor is governance policy. This RFC does **not** silently change it. Any change to the live-promotion sample floor must go through explicit human Eval-governance approval.

A later statistical layer may add confidence intervals or sequential testing, but it should not be required for the first safe implementation.

## 11. Promotion and retirement

The existing promotion gate remains read-only.

Candidate progression:

```text
SHADOW_ACTIVE
    ↓
paired evaluator + ResearchBench/VetoBench + production Eval
    ↓
promotion gate
    ├── HOLD   → continue collecting evidence; no separate human ping
    ├── REJECT → record reason; do not touch live
    └── READY_FOR_HUMAN_REVIEW
                 ↓
          human decision only
```

Human choices should be:

- `PROMOTE` — explicit lifecycle operation makes candidate live and retires previous live version;
- `KEEP_SHADOW` — continue experiment;
- `RETIRE_CANDIDATE` — stop generating the shadow version.

Promotion must produce an auditable record containing baseline/candidate versions, proposal ID, evidence window, paired metrics, Eval/Veto evidence, decision-maker, and resulting config commit/revision.

## 12. OpenClaw orchestration

OpenClaw should own hypothesis generation, not deterministic mutation.

Recommended runtime cadence:

### Daily review

- update observations and lessons;
- report active shadow experiment progress;
- surface safety/Eval regressions;
- do **not** create a new shadow every day.

### Evolution review

A separate evolution step (initially on-demand or low-frequency) should:

1. aggregate DB-backed performance and Eval evidence;
2. identify persistent failure/opportunity patterns;
3. decide whether evidence is strong enough to formulate a proposal;
4. emit the structured proposal JSON;
5. call the deterministic validator/materializer only if autonomous shadow creation is enabled;
6. never promote live.

This keeps ordinary operational review separate from strategy mutation requests.

## 13. Storage and audit

Suggested runtime layout:

```text
data/evolution/
  proposals/
  receipts/
  evaluations/
  promotion-reviews/
```

Runtime files should follow the same retention philosophy as Eval artifacts. Durable, human-approved strategy definitions and sanitized benchmark requirements belong in Git; high-volume experiment telemetry does not.

Each experiment should have a stable `experiment_id` linking:

```text
proposal
→ shadow strategy_definition
→ generated strategies
→ paired evaluation reports
→ promotion gate result
→ final human disposition
```

## 14. Failure modes and safeguards

The system must fail closed when:

- proposal baseline no longer matches current live version;
- proposal attempts a non-tunable/unknown parameter;
- resulting config is invalid;
- implementation generation cannot execute the new semantic version;
- candidate lacks reproducible strategy/research/market lineage;
- paired evaluator cannot establish comparable baseline/candidate contexts;
- candidate hard Eval fails;
- promotion evidence is missing;
- any autonomous step attempts a live lifecycle mutation.

A failed evolution experiment must never stop or alter the current live trading strategy. It should fail independently and appear in the daily/evolution report.

## 15. Delivery plan

This RFC should be implemented in small PRs.

### PR 1 — RFC only (this PR)

- agree on architecture, autonomy boundary, paired-evaluation semantics, and rollout sequence;
- no trading/runtime behavior changes.

### PR 2 — Proposal + shadow materialization foundation

- add proposal schema and deterministic validator;
- add proposal fingerprint/idempotency;
- decouple strategy implementation generation from exact semantic-version strings;
- add `create_shadow_strategy.py`;
- enforce append-only shadow creation and one-active-shadow-per-key;
- tests proving live config cannot be mutated through this path.

### PR 3 — Paired shadow evaluator

- build baseline/candidate pairs from persisted lineage;
- add decision return, drawdown, coverage, signal-tier, phase, and league metrics;
- produce version-specific Eval evidence usable by the promotion gate;
- keep realized cash PnL separate.

### PR 4 — OpenClaw evolution orchestration

- add versioned evolution-review prompt/policy;
- produce structured proposals from DB/Eval evidence;
- optionally enable automatic validated shadow creation;
- report active experiment progress;
- no automatic live promotion.

### PR 5 — Human promotion workflow hardening

- produce the final `READY_FOR_HUMAN_REVIEW` packet;
- require explicit human choice;
- write promotion audit receipt;
- validate rollback/recovery and disaster-recovery config.

## 16. Acceptance criteria for issue #22

Issue #22 can close when all of the following are true:

1. OpenClaw cannot directly mutate live parameters.
2. A structured, auditable proposal can deterministically create a new shadow version.
3. A shadow version runs automatically beside live on the same research context and remains non-executable/non-recommended.
4. Candidate evaluation is paired and version-specific rather than only aggregate win rate.
5. ResearchBench/VetoBench and hard production Eval regressions block promotion.
6. Promotion Gate remains read-only and produces `READY_FOR_HUMAN_REVIEW` only with sufficient evidence.
7. Live promotion requires an explicit human action.
8. Every proposal, experiment, evaluation, and promotion decision is reproducible from persisted IDs/revisions.
9. Full regression tests pass and trading critical-path semantics remain unchanged.

## 17. Explicit non-goals

This design does not introduce:

- arbitrary self-modifying code;
- Agent-authored Python strategy code deployed automatically;
- automatic Gold/Eval threshold changes;
- automatic live promotion;
- automatic risk-limit increases;
- automatic real-order retries;
- unbounded parallel strategy experiments;
- CLV based on non-authoritative market data.

The first self-evolution system is deliberately a **governed experiment factory**, not an autonomous portfolio manager.
