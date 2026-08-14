# Governed Self-Evolution Architecture

**Status:** Final / implemented architecture  
**Parent issue:** #22  
**Original RFC:** PR #38  
**Implementation:** #39 / PR #43, #40 / PR #44, #41 / PR #46, #42 / PR #48  
**Original design date:** 2026-08-11  
**Finalized:** 2026-08-14

## 1. Executive summary

The system is designed to improve itself without granting the Agent authority to change live trading behavior by itself.

The governing rule is:

> OpenClaw may observe, reason, form falsifiable hypotheses, and coordinate experiments. Deterministic Python validates proposals, materializes shadow strategy versions, evaluates evidence, and enforces lifecycle invariants. Only an explicit human action may cross the `shadow/paper -> live` boundary.

The final loop is:

```text
production observations / settlements / Eval / ResearchBench
                         |
                         v
               OpenClaw evidence review
                         |
                         v
               falsifiable proposal
                         |
                         v
          deterministic Python validator
                         |
                         v
               shadow strategy version
                         |
                         v
        live + shadow on the same decision contexts
                         |
                         v
      paired evaluator + version-bound Eval + RB state
                         |
                         v
              read-only Promotion Gate
                  /       |       \
               HOLD     REJECT    READY_FOR_HUMAN_REVIEW
                                    |
                                    v
                              explicit human action
                         /            |            \
                     PROMOTE     KEEP_SHADOW      RETIRE
                         |
                         v
          deterministic lifecycle mutation + audit
```

This architecture deliberately separates five concerns:

1. **reasoning** — OpenClaw decides whether an experiment is worth proposing;
2. **validation/materialization** — deterministic Python decides whether the proposal may become a shadow candidate;
3. **measurement** — deterministic evaluation compares live and shadow on authoritative persisted lineage;
4. **governance** — the Promotion Gate decides whether the evidence is even eligible for human review;
5. **authority** — a human explicitly chooses whether lifecycle may change.

The result is a governed experiment factory, not an autonomous portfolio manager.

---

## 2. Why this architecture exists

Issue #22 was opened because direct auto-tuning of live parameters creates a structural overfitting and governance risk:

```text
small sample
   -> Agent sees pattern
   -> Agent edits live parameters
   -> future capital immediately uses the new behavior
```

That loop collapses observation, hypothesis, experimentation, evaluation, and deployment into one step. It provides weak attribution and makes a short streak capable of changing real trading behavior.

The replacement architecture makes every change an immutable experiment:

```text
observation
   -> hypothesis
   -> validated proposal
   -> new shadow version
   -> paired evidence
   -> promotion gate
   -> explicit human decision
```

The current live version is therefore never an experimentation surface.

---

## 3. Trust and authority model

### 3.1 OpenClaw: hypothesis generator and experiment coordinator

OpenClaw may:

- read authoritative settled performance and machine-readable Eval evidence;
- detect persistent failure/opportunity patterns;
- formulate a falsifiable hypothesis;
- propose a small bounded parameter change;
- submit the proposal to deterministic Python;
- track the resulting experiment;
- invoke read-only evaluation at material evidence milestones;
- notify a human when the gate reaches `READY_FOR_HUMAN_REVIEW`.

OpenClaw may not:

- edit the current live strategy definition in place;
- edit `config.toml` directly to force an experiment;
- choose or force lifecycle `live`;
- bypass the one-active-shadow policy;
- alter risk limits, trading mode, execution policy, account/geo checks, or idempotency rules;
- weaken Eval/ResearchBench/promotion thresholds to make its own candidate pass;
- auto-promote a candidate;
- retry or manufacture a live order to validate an experiment.

### 3.2 Deterministic Python: governance boundary

Python owns all state-changing boundaries:

- proposal schema validation;
- allowlisted parameter validation;
- semantic invariants;
- implementation-generation resolution;
- candidate semantic version generation;
- shadow materialization;
- paired evaluation;
- evidence normalization and hashing;
- promotion-gate evaluation;
- stale-review checks;
- lifecycle mutation;
- audit and crash recovery.

An Agent can request an operation. It cannot bypass the deterministic contract.

### 3.3 Human: live-deployment authority

The human is required only at the intentional governance boundary:

```text
READY_FOR_HUMAN_REVIEW
          |
          v
PROMOTE | KEEP_SHADOW | RETIRE
```

A generic acknowledgment such as `looks good` is not a promotion command. Promotion requires an explicit structured action that Python independently validates.

---

## 4. Sources of truth

The architecture distinguishes configuration truth, evidence truth, and orchestration state.

### 4.1 Live strategy truth

`config.toml` plus registered `strategy_definitions` is the authoritative source of strategy lifecycle and parameter truth.

Runtime prose, review memory, lessons, reports, and Agent messages never override it.

### 4.2 Evidence truth

SQLite and versioned/evaluated artifacts provide authoritative evidence:

- `strategies` and immutable strategy-definition lineage;
- `strategy_results`;
- `market_resolutions`;
- research lineage and market-snapshot identity;
- version-bound Eval evidence;
- ResearchBench/VetoBench state;
- canonical paired-evaluation reports.

### 4.3 Orchestration state

Experiment tracker files describe workflow state, not strategy truth. They may say that an experiment is collecting, holding, rejected, ready, retired, or promoted, but they cannot make a strategy live.

---

## 5. Strategy identity and lifecycle

Strategy identity is separated into three dimensions:

```text
implementation generation
    -> which tested strategy engine runs

semantic strategy version
    -> immutable experiment/release identity

parameter snapshot
    -> behavior within that implementation generation
```

This removes the old need to add exact-version dispatch branches for every parameter experiment.

Historical versions remain reproducible while a parameter-only candidate such as `1.2.0` can reuse the same tested implementation generation as an earlier version.

Lifecycle is explicit:

```text
shadow -> paper -> live -> retired
```

The self-evolution system primarily creates `shadow` candidates. No autonomous path is allowed to create `live`.

---

## 6. Proposal contract

Every experiment begins with a structured, falsifiable proposal.

Conceptually:

```json
{
  "proposal_schema_version": 1,
  "proposal_id": "evo-...",
  "strategy_key": "football_1x2_bounded_loss",
  "base_version": "1.1.1",
  "hypothesis": "...",
  "falsification": "...",
  "changes": {
    "minimum_top_gap": "0.12"
  },
  "evidence": {
    "resolved_sample_count": 30,
    "references": ["..."]
  },
  "created_at": "...",
  "source": "openclaw-evolution-review"
}
```

Required properties include:

- immutable proposal identity;
- exact live baseline identity;
- non-empty hypothesis;
- non-empty falsification condition;
- bounded explicit change set;
- evidence references and sample size;
- creation provenance;
- deterministic proposal fingerprint for deduplication.

Initial mutation policy is deliberately conservative:

- one active shadow per strategy key;
- normally one conceptual change per proposal;
- at most two tightly coupled parameter changes when the coupling is explicit;
- no proposal from a single match or short win/loss streak;
- no tiny-sample league hard rules;
- parameter deltas remain bounded and validated by Python.

---

## 7. Deterministic proposal validation

Before any shadow is created, Python verifies at least:

1. the proposal schema is valid;
2. the strategy key exists;
3. `base_version` is still the current live version;
4. every changed parameter is explicitly allowlisted;
5. values parse to deterministic types;
6. the resulting parameter set satisfies strategy semantic invariants;
7. the proposal does not mutate risk/global/execution configuration;
8. the proposal does not request a lifecycle change;
9. the proposal is not a duplicate;
10. another active shadow for the same key does not already exist;
11. the implementation generation can execute the resulting strategy version.

Invalid or stale proposals fail closed. OpenClaw does not retry by editing files around the validator.

---

## 8. Shadow materialization

A validated proposal may be materialized into a new strategy definition.

The materializer:

1. re-reads current strategy truth;
2. re-validates the live baseline identity;
3. generates the next valid semantic version deterministically;
4. copies the complete baseline parameter snapshot;
5. applies only the validated diff;
6. appends exactly one new `lifecycle = "shadow"` definition;
7. validates the complete resulting config;
8. writes the config atomically;
9. records a receipt containing proposal hash, baseline/candidate identity, parameter diff, implementation generation, code revision, and status.

It may never:

- alter the live definition's parameters;
- retire the live version;
- promote anything;
- place or retry an order.

The materializer and promotion executor share the lifecycle coordination lock so concurrent configuration lifecycle operations cannot race each other.

---

## 9. Experiment state machine

Experiment workflow state is separate from strategy lifecycle.

```text
OBSERVED
   |
   v
PROPOSED
   |
   v
VALIDATED
   |
   v
SHADOW_ACTIVE / COLLECTING
   |
   v
EVALUATING
   |---------------------|----------------------|
   v                     v                      v
 HOLD                 REJECTED        READY_FOR_HUMAN_REVIEW
   |                                            |
   |                                            v
   |                              PROMOTE | KEEP_SHADOW | RETIRE
   |                                  |          |          |
   |                                  v          |          v
   |                              PROMOTED       |       RETIRED
   |                                             |
   +---------------------------------------------+
                 continue collecting
```

`READY_FOR_HUMAN_REVIEW` is only a governance state. It performs zero lifecycle mutation.

---

## 10. Live + shadow experiment execution

Live and shadow versions are generated against the same normal research flow whenever configured for the strategy key.

The important safety distinction is:

- live may be recommended/executed through the existing normal trading path;
- shadow participates in decision generation and evaluation but remains non-live;
- self-evolution adds no special order path.

This gives the system a counterfactual decision ledger without fabricating real fills for the shadow candidate.

---

## 11. Paired evaluation

### 11.1 Why paired evaluation is required

Aggregate win rate can be misleading when versions see different opportunity mixes. Promotion evidence therefore pairs baseline and candidate on the same authoritative decision context.

A usable pair binds:

```text
strategy_key
+ market_id
+ decision_phase (T24/T2)
+ research lineage
+ market_snapshot_id
+ resolved outcome
```

The evaluator fails closed on broken or ambiguous lineage, duplicate pair identities, snapshot mismatches, or inconsistent resolution data.

### 11.2 Paired metrics

The evaluation reports baseline, candidate, and delta for the non-cash decision ledger:

- paired resolved sample count;
- confidence tier (`<30`, `30-99`, `>=100`);
- decision hit rate;
- cumulative one-share decision return;
- mean and median decision return where supported;
- max drawdown on the paired decision-return sequence;
- T24 vs T2 breakdown;
- strong vs standard signal-tier breakdown;
- league/competition slices with sample counts.

Actual live execution metrics are reported separately:

- executed sample count;
- authoritative persisted cost where available;
- realized PnL/ROI context.

Shadow realized cash PnL is never fabricated.

### 11.3 Coverage and no-trade evidence

The current DB does not persist a sufficiently authoritative recommendation/block ledger for a hard coverage/no-trade comparison. The system therefore does not misuse `execution_status` as a proxy.

Coverage/no-trade remains an explicit evidence gap and is currently informational rather than a hard promotion blocker.

### 11.4 CLV

Issue #22 originally requested a CLV-like `entry price vs later market price` metric. The final design intentionally defers CLV until an authoritative and auditable later/closing snapshot rule exists.

The system reports CLV as unavailable/non-authoritative instead of synthesizing it from web data or an inconsistent timestamp.

This is an intentional safety decision, not an omitted calculation.

---

## 12. Eval and ResearchBench evidence

### 12.1 Version-bound Eval

Baseline and candidate Eval evidence must carry matching strategy/version provenance. Wrong-version or unbound Eval cannot be relabeled in memory to make a candidate eligible.

Candidate hard Eval failure rejects the candidate when the evidence is correctly bound.

Eval regression checks may include pass rate and veto-quality metrics when authoritative values are present.

### 12.2 ResearchBench as global safety evidence

ResearchBench data is currently global research-safety state rather than candidate-version-specific data. The implementation represents that honestly instead of attaching a requested candidate version after collection.

Material ResearchBench state is fingerprinted across:

- Silver item content;
- review item content;
- pending-judge-case content.

The global RB manifest participates in the reviewed evidence identity and promotion freshness checks. If RB state changes after human review, the prior approval becomes stale and PROMOTE is denied until evidence is regenerated and reviewed again.

---

## 13. Canonical promotion evidence

Human review and execution-time freshness verification use the same canonical paired-report producer.

The canonical report binds:

- strategy key;
- live baseline version;
- shadow candidate version;
- deterministic pair identities;
- paired metrics and sample window;
- baseline/candidate Eval evidence;
- ResearchBench state where available;
- evidence gaps;
- read-only promotion-gate result.

The normalized evidence hash is an approval identity, not merely a display checksum.

A human approves one immutable evidence state. If material evidence changes, a new review is required.

---

## 14. Read-only Promotion Gate

The Promotion Gate never changes lifecycle.

Its outcomes are:

```text
HOLD
REJECT
READY_FOR_HUMAN_REVIEW
```

Typical semantics:

- insufficient paired samples -> `HOLD`;
- lineage/provenance problems -> `HOLD`;
- missing or unbound candidate Eval -> `HOLD`;
- correctly bound hard candidate Eval failure -> `REJECT`;
- configured paired-performance regression -> `HOLD`;
- sufficient evidence with required checks passing -> `READY_FOR_HUMAN_REVIEW`.

`mutation_performed` remains false.

The default paired sample floor is governance policy; the self-evolution loop cannot silently lower it to make a candidate promotable.

---

## 15. OpenClaw evolution orchestration

OpenClaw coordinates the loop but does not own strategy truth.

### 15.1 Evidence review

The evolution review prioritizes machine-readable evidence:

- settled strategy/version performance;
- paired evaluator outputs;
- version-bound Eval;
- ResearchBench summaries;
- active experiment state;
- review memory only as supporting context.

### 15.2 Proposal frequency

The system avoids daily mutation spam. Proposal generation should require material new evidence, such as:

- a meaningful number of newly resolved observations;
- a persistent Eval/RB pattern with stable evidence;
- a human-requested investigation.

### 15.3 Experiment tracking

Tracker state includes:

- experiment/proposal ID;
- baseline/candidate versions;
- hypothesis/falsification;
- created time;
- paired sample count and tier;
- material metric deltas;
- Eval/RB state;
- gate outcome;
- terminal disposition.

It is reporting state only; it cannot make a candidate live.

### 15.4 Notification policy

Normal `HOLD`/`REJECT` states are reported through normal review flow. Dedicated human notification is reserved for `READY_FOR_HUMAN_REVIEW` or an urgent safety condition.

Repeated unchanged READY state is deduplicated by stable evidence identity so the user is not spammed.

---

## 16. Human promotion protocol

The final lifecycle boundary exposes three explicit actions:

```text
PROMOTE
KEEP_SHADOW
RETIRE
```

### 16.1 PROMOTE

PROMOTE is allowed only if deterministic checks confirm that:

- the experiment is still eligible for human review;
- the baseline identity is still the live baseline;
- the candidate is still `shadow`/`paper`;
- the candidate definition/parameter identity matches what was reviewed;
- the reviewed canonical evidence hash still matches;
- fresh canonical evaluation still agrees with the approved state;
- the gate still returns `READY_FOR_HUMAN_REVIEW`;
- no DB/RB freshness race invalidated the evidence snapshot.

A successful promotion:

- changes candidate -> `live`;
- changes previous live -> `retired`;
- leaves exactly one live strategy definition for the key;
- updates config/registry truth;
- preserves historical strategy/result attribution;
- records an immutable decision/audit entry;
- marks the experiment terminal;
- does **not** place an order.

### 16.2 KEEP_SHADOW

KEEP_SHADOW:

- records the human decision;
- performs zero lifecycle mutation;
- leaves the experiment available for more evidence collection.

### 16.3 RETIRE

RETIRE:

- changes only the candidate to `retired`;
- never changes the live baseline;
- records the decision;
- marks the experiment terminal so a later proposal may create a new shadow.

---

## 17. Approval binding and stale-review protection

The promotion executor treats human approval as approval of one specific immutable snapshot.

The reviewed identity includes, directly or through canonical hashes:

- baseline/candidate version identity;
- candidate parameter snapshot;
- implementation generation / code revision;
- paired evaluation state;
- version-bound Eval state;
- material ResearchBench content;
- promotion-gate outcome.

PROMOTE fails closed if the approved state becomes stale.

---

## 18. DB / ResearchBench snapshot binding

A subtle concurrency requirement is that the evidence evaluated for promotion must be the same evidence state that remains valid at commit time.

The final protocol uses three boundaries:

```text
1. pre-evaluation sample
   - deterministic DB evidence watermark
   - RB manifest

2. fresh canonical evaluation

3. post-evaluation sample
   - DB watermark must equal pre-evaluation watermark
   - RB manifest must equal pre-evaluation manifest

4. BEGIN IMMEDIATE
   - DB current watermark must still equal the pre-evaluation watermark
   - RB current manifest must still equal the pre-evaluation manifest
   - lifecycle/parameter stale-review checks
   - lifecycle mutation
```

The DB watermark hashes actual evidence-row content, not only row counts or `MAX(rowid)`, so in-place `UPDATE` / UPSERT corrections are detectable.

The RB manifest hashes item content, not only file counts, so a changed VETO/review/pending case cannot reuse an earlier human approval.

This closes both `fresh-read -> first-sample` and `fresh-eval -> commit` race windows.

---

## 19. Lifecycle serialization and crash recovery

Filesystem config and SQLite cannot be one native ACID transaction, so promotion uses a crash-consistent protocol instead of pretending they are atomically committed by one database.

The protocol includes:

1. shared lifecycle lock;
2. prepared promotion journal before mutation;
3. full pre-validation;
4. SQLite `BEGIN IMMEDIATE` writer reservation;
5. atomic config replacement;
6. DB lifecycle update and commit;
7. append-only promotion audit;
8. terminal tracker update;
9. prepared-journal removal only after convergence.

If a process crashes between resources, recovery runs under the same lifecycle lock and reconciles config/DB/audit/tracker to the intended terminal state before the journal is removed.

This recovery behavior is distinct from performance rollback.

---

## 20. No automatic rollback

The system deliberately does not auto-revert a promoted strategy because of a short losing streak.

If a live strategy later regresses:

- normal evolution/Eval flow may create a new proposal and shadow experiment;
- urgent safety failures use the existing safety-halt path;
- another lifecycle change requires another explicit human decision.

Crash recovery of an incomplete promotion transaction is allowed; performance-based autonomous rollback is not.

---

## 21. Audit model

Every human action produces a durable promotion decision record containing at least:

- decision ID;
- strategy key;
- baseline version;
- candidate version;
- experiment/proposal identity;
- reviewed evidence identity/hash;
- gate state;
- explicit human action;
- actor/source;
- timestamp;
- optional rationale;
- before/after lifecycle snapshot;
- resulting config hash;
- code revision / parameter identity where relevant.

Records are append-only. Historical strategy instances are not rewritten to pretend they were generated under a later lifecycle.

---

## 22. Runtime artifact topology

Conceptually:

```text
data/evolution/
  proposals/
  receipts/
  experiments/
    tracker/
    <experiment-id>/
      paired-eval-latest.json
  audit/
  lifecycle.lock
```

ResearchBench artifacts remain under their own research-bench runtime tree and are consumed as evidence.

High-volume runtime telemetry is not Git history. Governance schemas, code, prompts, tests, and durable design documents remain versioned.

---

## 23. Failure behavior

The self-evolution path fails closed when, among other conditions:

- the proposal baseline is stale;
- an unknown/disallowed parameter is requested;
- semantic validation fails;
- an active shadow already exists;
- implementation generation is unresolved;
- strategy/research/snapshot lineage is inconsistent;
- candidate Eval is missing or unbound;
- candidate hard Eval fails;
- evidence identity no longer matches human review;
- candidate parameters/lifecycle changed;
- current live baseline changed;
- DB or RB evidence changes during evaluation or before commit;
- a lifecycle/config mutation cannot converge safely.

A failed evolution experiment does not modify or stop the current live strategy.

---

## 24. Implementation sequence and traceability

The original RFC deliberately split implementation into sequential governance layers.

### Stage 1 — Proposal -> Shadow

**Issue:** #39  
**Merged implementation:** PR #43  
**Merge commit:** `ae104887a256f0a36b40358de0f1809286705f82`

Delivered:

- structured proposal model;
- allowlisted deterministic validator;
- proposal fingerprint/idempotency;
- implementation-generation decoupling;
- deterministic candidate version generation;
- append-only shadow materializer;
- one-active-shadow policy;
- atomic config write and receipt;
- no live mutation.

### Stage 2 — Paired live-vs-shadow evaluator

**Issue:** #40  
**Merged implementation:** PR #44  
**Merge commit:** `a122eb1b89c405e41efb74c29d48372adafc5de9`

Delivered:

- authoritative pair identity and lineage checks;
- read-only SQLite evaluation;
- paired decision-return and drawdown metrics;
- subgroup metrics;
- live realized execution context kept separate;
- version-bound Eval provenance;
- read-only paired Promotion Gate;
- explicit CLV/coverage evidence gaps rather than fabricated metrics.

### Stage 3 — OpenClaw orchestration

**Issue:** #41  
**Merged implementation:** PR #46  
**Merge commit:** `9363e3c9923c4cab884660a3e191e670c443d2f8`

Delivered:

- project-scoped evolution evidence collection;
- bounded proposal-generation policy;
- experiment tracker;
- proposal/materializer orchestration;
- canonical conformance/evaluation pipeline;
- notification deduplication;
- READY-only dedicated human notification;
- no config/live/critical-path mutation by OpenClaw.

### Stage 4 — Human promotion and audit

**Issue:** #42  
**Merged implementation:** PR #48  
**Merge commit:** `8f86fd91d9294ca9091fbf4d9aa03c1dc8227ef5`

Delivered:

- explicit `PROMOTE / KEEP_SHADOW / RETIRE` boundary;
- immutable decision record;
- reviewed-parameter/evidence binding;
- current canonical re-evaluation before promotion;
- full ResearchBench material fingerprinting;
- DB UPDATE-sensitive evidence watermarking;
- pre/post-evaluation snapshot binding;
- final transactional freshness check;
- shared lifecycle lock;
- prepared journal and recovery convergence;
- exactly-one-live promotion semantics;
- no order/risk/trading-mode side effects.

---

## 25. Issue #22 acceptance status

The parent goal was to replace direct live auto-tuning with governed shadow strategy evolution.

| #22 objective | Final status |
|---|---|
| Versioned shadow/paper/live lifecycle | Implemented |
| Auto-tuning cannot directly mutate live | Implemented |
| Proposal -> shadow -> evaluation -> explicit promotion | Implemented |
| Paired decision performance / ROI context | Implemented; live realized PnL kept separate from shadow hypothetical return |
| Max drawdown | Implemented on paired decision-return sequence |
| Strong / standard segmentation | Implemented |
| League segmentation | Implemented with sample counts |
| CLV-like later-price metric | Intentionally deferred until authoritative closing/reference snapshots exist |
| `config.toml` + strategy definition as live truth | Implemented |
| Agent prose/rules cannot directly drive live parameters | Implemented |
| Human-controlled promotion | Implemented |
| Reproducible proposal/evidence/audit lineage | Implemented |

The CLV deferral does not reopen the direct-live-mutation risk that #22 was created to eliminate. Reporting a non-authoritative CLV would weaken, rather than strengthen, the governance model.

Once this final architecture document is merged, #22 can be closed as completed, with CLV and authoritative recommendation/coverage persistence treated as future evidence-quality enhancements rather than blockers to the governed self-evolution architecture.

---

## 26. Explicit non-goals

The system does not provide:

- arbitrary self-modifying strategy code;
- Agent-authored Python automatically deployed to live;
- autonomous live promotion;
- autonomous risk-limit increases;
- automatic Eval-governance weakening;
- automatic performance rollback;
- automatic order retry as part of evolution;
- unbounded parallel shadow tournaments;
- fabricated CLV or coverage metrics from non-authoritative data.

Any future expansion of autonomy must preserve the same separation between hypothesis generation, deterministic validation, evidence, and deployment authority.

---

## 27. Operational mental model

The simplest way to reason about the system is:

```text
OpenClaw can ask:
    "Should we test this?"

Python can answer:
    "This proposal is valid; here is a shadow experiment."

Evidence can answer:
    "This candidate is / is not eligible for human review."

Only the human can answer:
    "Make this candidate live."
```

That separation is the central design invariant of issue #22.