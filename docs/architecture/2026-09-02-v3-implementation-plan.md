# V3 architecture implementation plan

Status: approved implementation plan; V3 development gate passed

Date: 2026-09-02

Integration branch: `v3`

Baseline commit: `cc5a5cd3a5198a9529f86d7e89cdbc4d22dc01cc`

Primary RFC: [issue #143](https://github.com/longerian/auto-polymarket-trader/issues/143)

Amendment 2026-09-18 (branch `codex/v3-plan-alignment-l014-l015`, base `v3`
@ `52e68530f108748c559906d74e575a89805eb970`): plan/contract alignment with
the latest owner guidance on #143/#181 — the V3-04V vertical bridge, the
L-015 operational/semantic duality invariant, L-001 amendments, L-003
timing provenance, L-005/L-006 governance, and the L-014 decision
evidence/replay architecture. This alignment is documentation/contract only.
Behavior change: no. Production behavior change: no. It changes no code,
schema, prompt, cron, config, database, runtime, V2, strategy, research
regime, risk, approval, or execution behavior, and it does not implement
L-014 or L-015. Production authority remains V2 until V3-10. All completed
V3-01 through V3-04C history, names, and contracts are preserved exactly:
nothing completed is renumbered, rewritten, or reinterpreted.

Amendment 2026-12-09 (branch `codex/v3-runtime-harness-roadmap`, base `v3`
@ `581055d23f3b107801f7446e6411f212ce504da5`, the PR #649 merge):
documentation-only alignment with the owner decisions recorded in #143 §8
(2026-12-02), #613, and #614, and with the 2026-12-02–2026-12-09 `master`
first-parent sample observed at tip `b29ce0b8e408`. It fixes the
runtime-backend evaluation order and the Harness² research-lab boundary
(section 4.5.1), records #181 semantic-port dispositions for the sampled
master work (section 3.2), corrects the superseded V3-08 PydanticAI
ordering (sections 1, 4, 4.5, and 9), and restates the current sequencing
and delivered status (section 9.2). Behavior change: no. Production
behavior change: no. It changes no code, test, schema, prompt, cron,
config, database, runtime, V2, strategy, research regime, risk, approval,
or execution behavior; it renames or renumbers no completed phase, merged
commit, or #181 ledger entry; it runs no backfill, moves no
auto-backup/memory data, and performs no master merge or cherry-pick.
Production authority remains V2 until V3-10.

## 1. Decision and two-gate model

`master` remains the stable V2 architecture line. V3 work branches from and merges
back into `v3`; a V3 feature PR must not target `master`. Production
hotfixes made on `master` must be deliberately backported to `v3`
with their original tests and operational evidence. V3 changes do not flow back
to `master` merely because they have merged into the V3 integration branch.

The branch topology is deliberately simple:

```text
master                         # V2 production/stability line
└── v3                         # long-lived V3 integration line
    ├── codex/v3-00-architecture
    ├── codex/v3-01-candidate-state
    ├── codex/v3-02-domain-jobs
    ├── codex/v3-03-agent-gateway
    ├── codex/v3-04-control-api
    ├── codex/v3-05-prefect-sidecar
    ├── codex/v3-06-web-console
    ├── codex/v3-07-scheduler-migration
    ├── codex/rt-00-runtime-feasibility
    ├── codex/v3-08-runtime-evaluation (optional/deferred)
    ├── codex/v3-09a-decision-evidence
    ├── codex/v3-09-cutover-hardening
    └── codex/v3-10-explicit-cutover
```

Phase branch names are illustrative. The merged V3-07A–O series on `v3` is
Prefect/scheduling fixture evidence and the merged V3-08A fixture branch
`codex/v3-08a-pydanticai-shadow-fixture` (#648) keep their exact historical
names; the `V3-7`/`V3-07A–F` runtime labels in #143/#614 are issue-backlog
aliases only, not names for the existing V3-07A–O Git history (section 9
numbering note, section 4.5.1). RT-00 is a separate feasibility task, not a
numbered runtime phase. The illustrative V3-08 evaluation branch is optional
and independently owner-gated; neither it nor Harness² is a predecessor of
V3-09A or V3-10.

Each work branch starts from the latest reviewed `v3` and its PR targets `v3`.
The reviewed V3-00 merge is the development baseline. Do not keep the architecture
lines synchronized with recurring bidirectional merges. A V2 P0/P1 correctness,
security, or data-safety fix is brought into `v3` deliberately, with the source
issue/PR, applicability analysis, and a decision to backport or reimplement
against the new authority boundary.

This document is V3-0: an implementation plan only. It changes no production
behavior, database schema, cron job, prompt, trading rule, strategy definition,
risk limit, or approval path.

The original single Start Gate is replaced by two independent gates.

### 1.1 V3 development gate — passed

V3-00 architecture foundation and characterization has been reviewed and merged
into the isolated `v3` integration branch. V3 implementation may proceed without
waiting for #142, #131, a quiet V2 P0/P1 observation window, or row-by-row V2/V3
runtime equivalence. Those V2 reliability issues remain independently owned by
`master`; only necessary correctness, security, fund-safety, or data-safety fixes
are deliberately backported or reimplemented in V3.

Development permission does not grant production cron, database, or live
execution authority. Before V3-10, V3 may consume only immutable read-only
production exports/snapshots for non-authoritative comparison. V3 code never
opens or writes the live V2 database, never registers/replaces/disables a V2
production cron, and persists all shadow evidence in an isolated V3/test data
root. Each phase remains isolated, hermetic, reviewed, and behavior-preserving at
the strategy/research/risk/approval/execution boundaries.

### 1.2 Production cutover gate — required for V3-10

Production remains on V2 until a separate Go/No-Go review proves:

1. candidate, job, control, agent, and runtime invariants through unit, property,
   characterization, migration, chaos, concurrency, and end-to-end tests;
2. exact-head Linux full-suite success and applicable Agent eval evidence;
3. no refactor-induced strategy, research regime, calibration, sizing, risk,
   approval, or live-execution semantic change;
4. the phase-defined paper/shadow or deterministic-equivalence observations,
   using recorded inputs or immutable read-only exports and an isolated V3 data
   root before cutover;
5. restorable production DB, memory, deployed cron, and prompt backups;
6. no unresolved remote ambiguity, account-trust halt, or financial
   reconciliation gap;
7. fail-closed behavior under runtime/backend outage, worker crash, duplicate
   delivery, DB lock, deadline, and capacity pressure; and
8. a rehearsed migration and rollback path retaining `master`/V2.

“No production behavior change” remains an acceptance criterion, not a
best-effort intention.

## 2. Inputs reviewed

The plan is based on the current code at the baseline commit, not only on the
target diagram in #143. The review covered:

- #143 and its Product Control API/Web Console amendment;
- failure and recovery history in #54, #55, #92, #94, #96, #99, #108, #112,
  #119, #120, #121, #127, #130, #131, #132, #135, #138, and #142;
- rollout and future-work context in #90, #107, #110, and #126;
- `README.md`, `DESIGN.md`, `docs/automation.md`, `docs/scheduling.md`,
  `docs/evals/*`, `docs/evolution/*`, `docs/TODO.md`, and the 2026-08-09
  OpenClaw takeover review;
- the current workflow, scheduler, retry, research, execution, approval,
  settlement, storage, migration, diagnostics, and reporting modules under
  `trader/`;
- the deployed-job mirror in `openclaw/cron/cron-manifest.yaml` and all current
  Polymarket prompts under `openclaw/prompts/`;
- the loopback Web Console server, Pydantic read models, SQLite projections,
  and static client under `trader/dashboard_*`.

The 2026-08-09 takeover review is useful history but is superseded where #143
assigns deterministic orchestration authority to Python/SQLite and limits
OpenClaw to northbound conversation and a southbound cognitive backend.

## 3. Architectural invariants

These rules hold before, during, and after migration:

> **It is forbidden to change strategy behavior, risk parameters, the research
> regime, or live execution semantics on the grounds of “refactoring.”**

Architecture work must not contain opportunistic predictor, calibration, lambda,
sizing, research-output, scheduling-policy, approval, or execution optimization.
If such a change is ever desired, it requires its own post-V3 issue, evidence,
review, and rollout; it is not part of #143.

1. Python owns deterministic transitions, validation, idempotency, deadlines,
   leases, retry classification, and execution gates.
2. `trader.db` is the business/domain source of truth. Prefect state, OpenClaw
   sessions, prompt transcripts, and filesystem artifacts are evidence or
   operational state, never competing business truth.
3. A candidate is the aggregate root. A daily workflow/occurrence groups work
   for audit and scheduling but never decides another candidate's state.
4. Live-capital authority remains human unless the already-configured narrow
   automatic policy applies. V3 does not expand that policy.
5. The exact approval snapshot, strategy definition/version, market snapshot,
   and execution idempotency key remain immutable and fail closed.
6. LLM output is untrusted typed input. An agent may decide what evidence to
   investigate, but cannot choose control flow, retry policy, file destination,
   state transition, shell command, or capital action.
7. Production isolation is enforced physically and in code. Tests never move,
   rename, replace, open, or mutate `data/trader.db`.
8. Migration is additive and reversible at the code-routing boundary. There is
   no destructive down migration and no indefinite dual source of truth.
9. The Web Console remains loopback-only and read-only until a separately
   reviewed command surface is implemented through the same typed application
   service used by the conversational console.
10. Strategy, sizing, risk, supported competitions, and 90-minute market scope
    are frozen throughout the architecture migration.
11. Operational/runtime completion is orthogonal to semantic/domain health
    (L-015). A process exit 0 or a Prefect `COMPLETED` state is operational
    evidence only and is never sufficient for a GREEN semantic outcome.
    A GREEN claim requires machine-readable semantic outcome evidence,
    independently verified, with the expected source/provider/candidate
    coverage actually met; outcomes must distinguish truthfully among
    success, degraded, partial, no-op, and unknown (the exact public type
    names are a later contract, not these words). Stale or missing evidence
    resolves to unknown and fails closed. An evaluation/reference baseline
    may be advanced only after an independently verified GREEN outcome.
    Future Product Control status/runtime/failure reads must expose the
    operational and semantic dimensions separately rather than collapse
    them into one bit.

### 3.1 Owner-lesson amendments (issue #181)

These amendments extend lessons already partially consumed by V3-03C1
(L-001, L-008, L-009) and L-012 by the 04A–C reads. They are binding plan
guidance for every later slice; none of them is implemented by this
alignment.

- **L-001 amendments (durable continuation and delivery):**
  - a session yield (`sessions_yield` or any equivalent conversational
    hand-back) is not durable continuation — continuation across process,
    session, or agent restarts must be owned by durable DomainJob/runtime
    state, never by an in-memory Agent wakeup or a prompt-loop promise;
  - an in-band self-check cannot cover runtime non-execution — the runtime
    that did not execute cannot report that it did not execute, so
    completeness must be provable without trusting the absent executor;
  - critical side-effect completeness (spawns, artifacts, deliveries) must
    be reconstructable by an out-of-band deterministic reconciler from
    durable evidence alone (#142/#226);
  - delivery authorization covers every path at the final publish boundary
    — a gate that verifies only one of several delivery paths authorizes
    nothing (#255/#260);
  - caller parameters cannot bypass the approved backend routing/fallback
    policy (#238) — the policy is owned where it is approved, and call
    sites select among approved options at most.
- **L-003 (decision-time scope provenance):** season, competition, and
  provider scope is decision-time/config-time provenance — deterministically
  derived (for example an in-progress season computed from the competition
  calendar) or explicitly supplied — with boundary tests at the rollover
  edges; a stale literal season must never survive as a permanent default
  (#223).
- **L-005/L-006 (research-regime governance):** predictor-visible lesson
  injection remains a Research Regime Promotion Gate change even when the
  injected material is labeled `reference_only`; post-settlement RAW lesson
  emission alone does not change the research regime; and the
  strategy-definition code-revision bump enforcement and research-regime
  promotion are distinct gates — one may be satisfied while the other is
  not, and neither implies the other.
- **L-014 and L-015** are recorded as architecture sections rather than
  ledger bullets: decision evidence/replay in section 4.7, and the
  operational/semantic duality as invariant 11 above.

### 3.2 Bounded master semantic-port review (#181)

This disposition is based on the verified `master` first-parent history from
2026-12-02 through the observed tip `b29ce0b8e408` on 2026-12-09. It records
semantic candidates for V3; it does not synchronize implementation history,
merge or cherry-pick `master`, or copy operational data. In particular, the
auto-backup commits and memory/run payloads are not migration inputs.

| Source and observed master evidence | V3 disposition and landing zone |
|---|---|
| [#650](https://github.com/longerian/auto-polymarket-trader/issues/650), [commit `625e89be`](https://github.com/longerian/auto-polymarket-trader/commit/625e89be837e3563ba479991e6866826cc22d0d9) | First high-priority semantic absorption candidate: a small V3-native synthetic `FIXTURE`/`CONTRACT` for artifact type/schema version, candidate/producer/source identity, exactly attributable per-candidate result, and agreement between candidate truth and workflow projection. A valid output must not disappear silently when the producer's strategy lifecycle changes; consumer compatibility is tested independently of producer lifecycle. Keep the V2 read-side fallback and `scripts/t24_v2_research_backfill.py` in V2. Do not port or run the backfill. This fixture is architecture-decoupled from L-014 write-once persistence. |
| [#651](https://github.com/longerian/auto-polymarket-trader/issues/651), [#652](https://github.com/longerian/auto-polymarket-trader/pull/652), [commit `4125cbf5`](https://github.com/longerian/auto-polymarket-trader/commit/4125cbf5041891c9b4214da93195161869f4dcae), [#492](https://github.com/longerian/auto-polymarket-trader/issues/492), [#636](https://github.com/longerian/auto-polymarket-trader/pull/636) | Carry only small, reproducible evidence rules into V3-09A/B fixtures and offline evaluation: freeze point-in-time inputs at the decision cutoff and exclude outcomes not yet knowable; keep recent-form data within the same season; represent missing sources and short/empty windows honestly; bind inputs to a manifest; retain the archived negative conclusion `V1S_DOES_NOT_BEAT_MARKET` as a negative control. Do not port the retired v1s experiment line or present this as reviving pure prediction. |
| [#639](https://github.com/longerian/auto-polymarket-trader/pull/639), [#640](https://github.com/longerian/auto-polymarket-trader/pull/640), [#181 L-016 record](https://github.com/longerian/auto-polymarket-trader/issues/181#issuecomment-7432179280) | Add truncation/missing-structure as a fail-closed backup-acceptance fixture and integrity constraint under the existing L-016 backup acceptance work. L-016 already has a synthetic second-copy fixture; this is additional failure coverage, not a new ledger ID or a claim of production restore. Do not port the master backup script or prompt. |
| [#603](https://github.com/longerian/auto-polymarket-trader/issues/603), [owner status note](https://github.com/longerian/auto-polymarket-trader/issues/603#issuecomment-7400876610), first-parent UI commits [`c1fbc27f`](https://github.com/longerian/auto-polymarket-trader/commit/c1fbc27fa1ad16afc2e534be97b0960a1e91772b) and [`bec9a67a`](https://github.com/longerian/auto-polymarket-trader/commit/bec9a67aa81c5a9fd081593bc36e2f4ae7cb9be5) | Keep a PIT snapshot contract or read-only console DTO as explicit V3 backlog. A lineup observation is eligible only when `observed_at < decision_at`; missing data stays null, and post-match `team_stats` stay outside pre-match input. Under the documented T-24/T-2 decision timing, actual lineups are expected to be absent. The lifecycle UI commits expose workflow/candidate state; they do not deliver #603 snapshot consumption. Preserve the pre-match/post-match boundary and append-only historical snapshots. |
| [#195](https://github.com/longerian/auto-polymarket-trader/issues/195), first-parent follow-up [`104f0906`](https://github.com/longerian/auto-polymarket-trader/commit/104f09063799cf561d9da4fab3d5bf964063b336), [06W ADR](2026-12-02-v3-06w-judge-evidence-semantic-port-adr.md) | The follow-up is an OpenClaw-version-specific SQLite trajectory fallback for SpawnAudit. Keep that compatibility backend-specific under the 06W V2-only disposition; do not infer a generic V3 evidence adapter. Revisit a separate adapter only if a selected, versioned V3 backend has a concrete need and isolated fixtures. No OpenClaw `agent.sqlite` reader or live trace claim is added to V3 here. |

The proposed acceptance/regression work above is semantic guidance only. Each
implementation remains a separately scoped, reviewed V3 change; no ledger ID,
historical artifact, strategy meaning, research regime, or production authority
is created or changed by this plan update.

## 4. Target boundaries

```text
OpenClaw conversational console        Web Console
             |                              |
             +------ Product Control API ---+
                             |
                     Application services
            queries / commands / risk classification
                             |
       +---------------------+----------------------+
       |                     |                      |
Candidate aggregates    Durable jobs          Trading boundary
events + projection     leases + attempts     approval + execution
       |                     |                      |
       +---------------------+----------------------+
                             |
                    SQLite business SSOT

Prefect ---- operational adapter only: schedule, task runtime, timeout, logs
AgentGateway ---- typed cognitive boundary
                   +-- OpenClawBackend (default/reference; production first)
                   +-- OpenCodeBackend / PiBackend / CodexBackend
                   |     offline evaluation candidates, in that order ([#614](https://github.com/longerian/auto-polymarket-trader/issues/614))
                   +-- PydanticAIBackend (deferred, optional, last)
```

### 4.1 Domain layer

Proposed package: `trader/domain/`.

- `candidate.py`: `Candidate`, `CandidateState`, immutable identity, current
  version, terminal reason, and transition methods.
- `candidate_events.py`: typed event payloads and event versioning.
- `transitions.py`: transition table, prerequisites, terminal-state rules, and
  candidate-local invariants.
- `candidate_actions.py`: pure candidate-local `required_action` projection
  onto the exact V2 vocabulary (V3-01C).
- `occurrence_projection.py`: pure read-only workflow occurrence audit
  roll-up delegating required actions candidate-locally (V3-01D).
- `errors.py`: `ErrorClass`, `ErrorScope`, and safe public error envelopes.
- Existing market, research, strategy, approval, order, settlement, and result
  models remain in place initially; they move only when a PR can preserve their
  serialized contracts exactly.

The candidate identity ADR must settle the stable key before schema work. The
default proposal is `(workflow_id, candidate_key)` for legacy rows plus a new
opaque `candidate_id` for V3 references. Market ID alone is insufficient because
one market can have multiple prepared lineages; strategy ID is too late because
no-trade candidates may never produce a strategy.

### 4.2 Application layer and Product Control API

Proposed package: `trader/application/`.

- `candidate_service.py`: candidate commands and transition orchestration.
- `job_service.py`: create, claim, renew, finish, retry, and expire durable jobs.
- `control_api.py`: transport-neutral query/command facade.
- `queries.py` and `commands.py`: frozen Pydantic request/response contracts.
- `risk.py`: `READ_ONLY`, `OPERATIONAL`, `TRADING_POLICY`, and `LIVE_CAPITAL`
  classification plus authorization requirements.
- `audit.py`: actor, transport, request ID, risk class, target, result, and
  evidence reference for every command.

Required queries from #143:

- `system_status`
- `list_candidates`, `get_candidate`, `explain_candidate`
- `list_jobs`, `get_runtime_health`, `list_failures`
- `get_performance`, `get_daily_report`

Required command families, introduced only in later PRs:

- operational: pause/resume, safe-job retry, refresh research, acknowledge alert;
- policy: set runtime policy;
- live capital: approve the exact current action.

Sequencing amendment (2026-09-18): further horizontal Product Control
expansion is explicitly deferred until the V3-04V vertical bridge
(section 4.6.1) has established the semantic/runtime truth these surfaces
must report. Deferred: `system_status`, `get_runtime_health`,
`list_failures`, `get_performance`, `get_daily_report`, the northbound
transports (HTTP/console adapters), and the command families above. The
completed V3-04A/04B/04C reads remain valid and unchanged — their
candidate/job/accepted-agent-activity list, get, and explanation contracts
keep their published semantics — and the deferred surfaces return as
separately contracted slices over the same boundary. Per invariant 11
(L-015), the future status/runtime/failure reads must expose operational
completion and semantic health as separate dimensions.

The API is initially an in-process Python interface. HTTP is a transport adapter,
not the domain boundary. This avoids making URL handlers or OpenClaw prompts the
new orchestration layer.

### 4.3 Candidate aggregate

The canonical state vocabulary is:

```text
DISCOVERED
T24_RESEARCH_PENDING
T24_RESEARCH_VALID
T24_FINALIZED
T2_SCHEDULED
T2_RESEARCH_PENDING
T2_FINALIZED
NO_TRADE | TRADE_ELIGIBLE
EXECUTION_PENDING
EXECUTED | REJECTED | REMOTE_UNKNOWN
SETTLED
REVIEWED
```

Not every candidate reaches every state. `NO_TRADE` and `REJECTED` are terminal
for capital action but may still advance through result/review bookkeeping when
the required evidence exists. `REMOTE_UNKNOWN` is a fail-closed trust state, not
a retry invitation. Expiry and deterministic invalidity are recorded as typed
terminal reasons rather than invented strategies or workflow-wide failure.

Each transition must atomically persist:

- expected prior state and aggregate version;
- event type and schema version;
- input fingerprint and idempotency key;
- evidence/artifact references and their hashes;
- originating job/attempt and occurrence IDs;
- error class/scope when applicable;
- actor/producer and timestamps;
- resulting state, terminal reason, and aggregate version.

A transition uses optimistic version checking inside `BEGIN IMMEDIATE`. Replaying
the same idempotency key returns the recorded result; the same key with different
semantic input is a storage conflict.

V3-01C implements the candidate-local `required_action` portion of this phase
as a pure projection in `trader/domain/candidate_actions.py`:
`project_candidate_required_action(candidate)` maps every `CandidateState`
onto the exact V2 `required_action` vocabulary through an exhaustive
state-keyed table, fails closed on non-Candidate input, and only
`TRADE_ELIGIBLE` can project `approve_trade`; `NO_TRADE` stays `none` even
when an unrelated sibling is trade-eligible, because the projection accepts
no workflow/sibling, clock, filesystem, database, config, or service input.
`T24_RESEARCH_VALID` and `T2_FINALIZED` re-run their deterministic command as
compat entries without fabricating research evidence or approving early. The
projection is not wired into `trader/operations.py`, the CLI, automation,
persistence, or the dashboard, and no V2 production module imports it; the
workflow occurrence projection (V3-01D, below) and legacy V2 reads remain
later V3-01 work.

V3-01D implements the workflow occurrence portion of this phase as
`project_workflow_occurrence(workflow_id, candidates)` in
`trader/domain/occurrence_projection.py`: a pure, immutable audit projection
that materializes the candidate snapshot exactly once and returns
deterministic `OccurrenceCandidateView` records sorted by
`(candidate_key, candidate_id)`, each copying the candidate's evidence
exactly and carrying a `required_action` delegated to
`project_candidate_required_action` for that candidate only. Exhaustive
immutable `CandidateStateCount`/`CandidateActionCount` buckets (declaration
order, zeros included) total the occurrence, and the frozen records fail
closed on direct construction: count fields must be real non-negative
integers (`bool` and non-integer numerics are rejected) and every state and
action bucket must exactly match the candidate views, so a forged record
cannot redistribute counts behind a correct total. There is deliberately no
workflow-level `required_action`, pending action, stage, or candidate
selector — #130/#132 proved a shared workflow advertisement leaks one
sibling's decision onto another (a terminal `NO_TRADE` candidate was
advertised as `approve_trade`). The projection performs no legacy V2 reads,
persistence, or wiring (deferred to V3-01E), no V2 production module imports
it, and production authority remains V2 until V3-10.

V3-01E1 implements the export-parsing half of the legacy V2 read path as
`parse_v2_candidate_export(payload, expected_sha256)` in a new isolated
`trader/compat/` package: a pure bytes-in/DTO-out parser with no path,
file, database, environment, config, artifact, or service access. It
requires real bytes and the exact caller-supplied lowercase SHA-256
digest, rejects malformed UTF-8/JSON, duplicate JSON object keys,
unknown/missing keys at every structured level, wrong `$schema`
constants, and noncanonical envelope UTC timestamps, rebuilds each
`legacy` record as the existing `LegacyCandidateExport`, verifies
`snapshot_hash` against `legacy_semantic_fingerprint` (an invariant each
`V2CandidateObservation` also enforces on direct construction),
preserves the exact verified payload digest as immutable
`payload_sha256` provenance on the parsed export so the V3-01E2b
comparison can bind its evidence to the exact export bytes, and rejects
duplicate `source_ref` and duplicate proven nonblank
`(workflow_id, candidate_key)` pairs. Known-valid states, terminal
reasons, and canonical timestamps become existing domain types while
nullable or invalid scalar evidence is preserved verbatim for later
`legacy_unresolved` classification — nothing is inferred or repaired —
and `observed_required_action` is carried as a string or null without
interpretation. The parser's only trader imports are the exact
`trader.domain.candidate`, `trader.persistence.legacy_import`, and
`trader.persistence.serialization` modules — no repository, store, or
other persistence module. The deterministic V2/V3 comparison (below)
and any repository import wiring stayed pending at this phase: this
phase performs no database read/write, routing, or authority change,
and no V2 production module imports `trader/compat`.

V3-01E2a is the behavior-preserving prerequisite for that comparison,
split out because implementation review found a correct comparison must
reuse the exact legacy identity/state proof rules or malformed legacy
snapshots could be reported as matches. The `Candidate` snapshot
invariant body is extracted into the pure `validate_candidate_snapshot`
validator that `Candidate.__post_init__` delegates to (unchanged check
order and messages); the pure `legacy_identity_problem` and
`legacy_state_problem` proofs in `trader.persistence.legacy_import`
become the single legacy-proof source of truth, the state proof reusing
the shared validator without constructing any aggregate; and the
isolated V3 repository import classification delegates to them with
unchanged precedence — trade authority, snapshot hash, identity, state —
and reason strings. No comparator, routing, database schema, authority,
strategy, research, risk, approval, execution, scheduler, API, or
production V2 behavior changes in this phase. E2a passed review, local
validation, and CI and merged in #153; the comparison was then split
once more into the V3-01E2b1 result contracts (below) and the
V3-01E2b2 engine (also below).

V3-01E2b1 implements the contract half of the comparison on top of
reviewed E2a: the typed `V2ComparisonStatus`
(`match`/`mismatch`/`unresolved`) and `V2ComparisonReason` enums and the
frozen/slots `V2ComparisonEntry`, `V2ComparisonStatusCount`, and
`V2ComparisonResult` records in `trader/compat/v2_comparison.py`,
exported from the package `__init__`. The result carries the exact
export provenance (`export_id`, canonical UTC `exported_at`, verified
`payload_sha256`), per-entry evidence sorted by
`(source_ref, candidate_id)` with unique attributions and an exact
`entry_count`, and exhaustive zero-inclusive status counts in
declaration order; each entry keeps `observed_required_action` as the
raw exported string and carries only the typed claims a
fixed-precedence classification establishes. Direct construction fails
closed: every reason belongs to exactly one status, evidence is
required exactly where that precedence establishes it and forbidden
where it does not, match/mismatch reasons must match their stored
compared evidence, and every `v3_state`/`projected_required_action`
pair is revalidated against the immutable `CANDIDATE_REQUIRED_ACTIONS`
mapping — so a forged `NO_TRADE` entry claiming `approve_trade` fails
closed while only `TRADE_ELIGIBLE` can carry it (#130/#132) — and there
is no singular workflow action, stage, pending action, or candidate
selector. The phase shipped no engine: no pairing, candidate iterable
materialization, export traversal, or classification run, and no
`Candidate` import or construction. b1 passed review, local validation,
and CI and merged in #154.

V3-01E2b2 implements the comparison engine half on top of reviewed b1:
`compare_v2_export_with_candidates(export, candidates)` in
`trader/compat/v2_comparison.py`, exported from the package `__init__`,
a pure observation-only comparison of one already-parsed
`V2CandidateExport` against an independent iterable of V3 `Candidate`
snapshots, materialized exactly once. It touches no path, file,
database, environment, config, artifact, or service; it never
constructs, imports, or transitions a `Candidate` — including
transitively: the shared state proof it reuses validates through the
same pure `validate_candidate_snapshot` validator the `Candidate`
constructor delegates to, without instantiating any aggregate — and
never mutates its inputs. It rejects a wrong export type,
non-iterable/text candidates, non-`Candidate` items, duplicate
`candidate_id`, and duplicate exact `(workflow_id, candidate_key)`
values. Pairing is proven-and-exact only — identity proven by the
shared V3-01B rules (the pure `legacy_identity_problem`/
`legacy_state_problem` validators in `trader.persistence.legacy_import`,
to which the repository import also delegates; never a comparator-local
copy) with both legacy coordinates exactly equal to the candidate's
key, never trimmed, inferred, repaired, or fallen back. Classification
uses typed `match`/`mismatch`/`unresolved` statuses with typed
deterministic reasons and a fixed precedence (identity proof,
counterpart existence, V2 state proof, V2 action proof, then the field
comparison): a pair matches only when the V2 legacy state is proven by
the same shared full-snapshot rules — a superficial `CandidateState`
enum value is not state proof — and equals the V3 state, and the V2
`observed_required_action` is an exact `CandidateRequiredAction` value
equal to the candidate's reused `project_candidate_required_action`
projection; valid differences classify as state/action/both mismatch;
unproven V2 identity, state, or action, a missing V3 counterpart, and a
V3 candidate without a V2 observation are unresolved, with every
unproven V2 record kept as a distinct `source_ref`-attributed entry and
every unpaired V3 candidate a distinct `candidate_id`-attributed one
(#130/#132). The module's trader imports are its own
`trader.compat.v2_export`, `trader.domain.candidate`,
`trader.domain.candidate_actions`, and the pure
`trader.persistence.legacy_import`/`serialization` modules. Repository
import wiring stays pending: this phase performs no database
read/write, routing, or authority change, and no V2 production module
imports `trader/compat`.

### 4.4 Durable jobs and failures

Proposed package: `trader/jobs/`.

`DurableJob` is candidate-scoped unless its declared subject is an occurrence,
provider, or system. Its minimum contract is:

- `job_id`, `job_type`, `subject_type`, `subject_id`;
- `scheduled_at`, `deadline_at`, `status`;
- `attempt_count`, `max_attempts`, lease owner/claim token/expiry;
- input/output hashes and idempotency key;
- `ErrorClass` and `ErrorScope`;
- created/started/completed timestamps and runtime reference.

Error classes: `TRANSIENT`, `DETERMINISTIC`, `INVALID_OUTPUT`,
`DEADLINE_EXPIRED`, `REMOTE_STATE_UNKNOWN`, `AUTH`, `QUOTA`, and
`INTERNAL_INVARIANT`.

Error scopes: `TASK`, `CANDIDATE`, `OCCURRENCE`, `PROVIDER`, and `SYSTEM`.

The classification is based on known side effects and recovery authority, not
only on Python exception class. The execution taxonomy from #127 remains the
hard boundary: pre-submission deterministic failure cannot open a system halt;
ambiguous remote submission or remote-confirmed/local-failed persistence can.

V3-02A implements the taxonomy half of this phase as the isolated
`trader/jobs/` package: the exact typed `ErrorClass`/`ErrorScope`
StrEnums with the lower-case values above and the minimal frozen/slots
`ErrorClassification` value object pairing one actual member of each.
Direct construction fails closed on non-members (raw strings are never
coerced, both fields are required) and there is no error
message/detail/`last_error` field in this phase. The pair is
descriptive evidence only — no retry/halt/backoff/terminal property,
scheduler action, exception or text classifier, or execution command —
and no class/scope combination is forbidden:
`REMOTE_STATE_UNKNOWN` + `SYSTEM` is representable #127 evidence, yet
the taxonomy itself can never open or close the account-trust halt.
The historical boundaries hold: persisted error text is never a retry
control signal (#120), only the protected execution boundary
establishes remote-side-effect certainty and account trust (#127),
and capacity/fairness/deadline scheduling is never inferred from an
error class (#131). The package imports only the standard library, is
imported by no V2 production module, and changes no production
behavior; the pure DomainJob aggregate/lifecycle remains pending
(V3-02B), then isolated job persistence (V3-02C, decomposed into the
C1 job-store substrate, C2 atomic transition/event persistence, and C3
lease/deadline authority), before any read-only V2 Base/T-2/recovery
mapping slice.

V3-02B1 implements the immutable snapshot half of V3-02B in the same
isolated `trader/jobs/` package: the exact `JobStatus`
(scheduled/claimed/running/completed/failed/expired) and
`JobSubjectType` (candidate/occurrence/provider/system) StrEnums, the
frozen/slots `JobIdentity` (`job_id`, opaque non-empty `job_type`,
`subject_type`, `subject_id`, `idempotency_key`), and the frozen/slots
`DomainJob` snapshot with UTC `scheduled_at`/`deadline_at`,
`attempt_count`/`max_attempts`, the current lease owner/claim
token/expiry, the required immutable `input_ref`/`input_hash`, the
paired optional `output_ref`/`output_hash`, optional
`ErrorClassification` evidence, an optional `runtime_ref` (operational
provenance, not status-gated evidence), and the UTC
`created_at`/`started_at`/`completed_at` timestamps. Construction is
strict and non-coercing (actual enum members, non-empty text, real
ints with `bool` rejected, lowercase 64-character SHA-256 hex digests,
UTC-aware datetimes, `deadline_at >= scheduled_at`, no timestamp
preceding `created_at`, `completed_at` not preceding `started_at`),
lease fields and output fields are each all-present-or-all-absent, and
each status admits exactly its own evidence shape — `scheduled`
carries no lease/start/completion/output/error evidence, `claimed`
adds an active lease, `running` adds `started_at`, and terminal
`completed`/`failed`/`expired` drop the lease and require
`completed_at`, with `completed` requiring output evidence and
forbidding error evidence while `failed`/`expired` require terminal
error evidence. `runtime_ref` is optional operational provenance that
no status requires or forbids. `job_type` deliberately stays opaque
non-empty text
until the later mapping PRs prove a vocabulary; rejection messages are
fixed safe text that never echoes the rejected value. B1 adds no
transition, state-advancing constructor, persistence, claim/reclaim,
deadline evaluation, retry/halt/capacity/fairness policy, scheduler
action, or execution command: the pure lifecycle transition kernel is
V3-02B2 (below), then the isolated job snapshot store (V3-02C1) with
atomic transition/event persistence (V3-02C2) and lease/deadline
concurrency (V3-02C3) to follow. The package stays stdlib-only, imports
no V2 production
module, is imported by none, and changes no production behavior.

V3-02B2 implements the pure lifecycle transition kernel half in the
same isolated `trader/jobs/` package (`job_transitions.py`): the
exact `JobTransitionKind` StrEnum
(claim/start/requeue/complete/fail/expire), the frozen/slots
`JobTransition` command (kind, non-empty per-command
`idempotency_key` distinct from the job-level
`JobIdentity.idempotency_key`, the exact current
`expected_attempt_count` stale guard, the UTC `occurred_at`, and only
the kind-specific lease/output/error/runtime evidence), the
frozen/slots `JobTransitionResult` evidence record (the new immutable
`DomainJob` snapshot plus prior/result status, prior/result attempt
count, command idempotency key, occurrence time, and explicit
output/error/runtime evidence; no event persistence), the one pure
`apply_job_transition(job, command)` function, and the typed
secret-safe domain rejections for stale attempt
(`StaleAttemptRejection`), illegal edge (`IllegalEdgeRejection`), and
invariant/evidence violations (`TransitionInvariantRejection`). The
closed transition table is exactly claim scheduled→claimed, start
claimed→running, requeue claimed|running→scheduled, complete
running→completed, fail claimed|running→failed, expire
scheduled|claimed|running→expired; every other kind/status pair,
every same-state transition, and every transition out of a terminal
status fails closed, and no edge is ever chosen from an exception
class, elapsed time, attempt count, Prefect state, scheduler state,
or historical error. Only `claim` increments `attempt_count`, exactly
once, requiring an unconsumed attempt and a complete new
lease/token/expiry triple ending strictly after `occurred_at` and no
later than `deadline_at`; because claim is also the sole entrance to
claimed/running, a claimed/running source at attempt zero is
unreachable lifecycle evidence and fails closed on apply and on direct
result construction alike (scheduled attempt zero, including
scheduled->expire, and scheduled-after-requeue counts stay valid);
start/requeue/complete/fail are
attempt-owned commands that must carry the exact current claim token
(a pure snapshot precondition) with `occurred_at` before the active
`lease_until`; `start` preserves the lease, sets
`started_at = occurred_at`, and may attach one optional `runtime_ref`;
`requeue` is an explicit caller decision clearing the lease and all
current-attempt evidence while preserving the consumed attempt count
and failing closed when no future attempt remains (its optional
classification is audit evidence on the result only, never a current
retry signal, #120); `complete` requires paired output evidence and
forbids error evidence; `fail` requires caller-supplied
`ErrorClassification` and may carry paired partial-output evidence;
`expire` needs no attempt-owner token and requires a classification
whose class is exactly `DEADLINE_EXPIRED`. Identity, job type/subject,
job-level idempotency key, scheduled/deadline/created times, max
attempts, and input ref/hash are immutable across every transition.
The timestamp boundary is clock-free and deterministic (no transition
before `scheduled_at`/`created_at`; non-expire kinds strictly before
`deadline_at`, `expire` at or after it; completion never precedes a
preserved `started_at`), and the idempotency boundary carries the
per-command key with deterministic equality but performs no lookup,
replay, deduplication, conflict check, transaction, compare-and-swap,
or event write — V3-02C owns same-key replay and conflict behavior,
atomic claim/reclaim, lease extension, repository fencing,
deadline-enforcement authority, and the isolated job
persistence/event store. Error evidence stays descriptive only, with
no retry/halt/capacity/fairness property and no
sibling/lane/priority/capacity selection (#127/#131). The module
stays stdlib + own-package only, is imported by no V2 production
module, and changes no production behavior.

Codex adversarial review of the V3-02B2 implementation records LOCAL
REVIEW PASS. Three review blocker families were fixed by Claude before
PASS: forged `JobTransitionResult` occurrence timestamps, result-shape
runtime/started provenance reachability, and impossible claimed/running
`attempt_count=0` sources/results, now fail-closed by the B2
result-record occurrence-time and reachability proofs. Local
validation at PASS: focused jobs 657 passed / 7 skipped; all V3 1353
passed / 7 skipped; Windows characterization 15 passed with the four
known fcntl collection blockers excluded; changed-file Ruff and
`git diff --check` clean. The phase changes no production authority or
behavior; B2 was accepted and merged in #159 (`06807ae`), and V3-02C
was decomposed into the three sequentially reviewable slices C1/C2/C3
before implementation began.

V3-02C1 implements the isolated job snapshot store substrate in
`trader/persistence/`: the isolated store's schema moves to v2 with the
exact `(2, "job-store-v1")` ledger entry and one `jobs`
current-projection table carrying every `DomainJob` field as
typed/indexable columns (`job_id` primary key, globally unique
job-level idempotency key, fail-closed CHECK constraints on status/
subject/error vocabularies, attempt bounds, lease and output pairing,
and per-status evidence shapes, plus only subject-identity and
status/deadline indexes). Fresh stores initialize the cumulative
schema and both ledger rows in one transaction; an exact v1 store
upgrades to v2 additively under `BEGIN IMMEDIATE` with DDL and ledger
committing together and existing candidate/event/import rows preserved
field-for-field; exact v2 reopen is a no-op; missing, gapped,
duplicated, unknown, newer, partial, or foreign/mixed ledger or shape
history fails closed without repair. The narrow `JobRepository` is
exposed only through `CandidateStore.job_repository()` behind the
private-capability/foreign-key-enabled construction pattern, and its
C1 API is exactly `create` (initially reachable scheduled snapshots
only — actual `scheduled` status, `attempt_count == 0`, no
lease/start/completion/output/error/runtime evidence — inserting the
supplied immutable snapshot verbatim with exact replay returning the
stored snapshot and typed secret-safe conflicts on either collision
key) plus `get`/`get_by_idempotency_key` reconstructing the exact
immutable domain value fail-closed on corruption. No update,
transition application, event persistence, claim/reclaim, lease
extension, deadline operation, compare-and-swap, command-level replay,
scheduler query, delete, or import/backfill exists in C1, and no V2
production module imports or calls the repository. Behavior change:
yes — isolated pre-cutover V3 storage gains scheduled-job create/read
persistence; production behavior change: no.

Codex adversarial review of the V3-02C1 implementation records LOCAL
REVIEW PASS. Two review rounds found seven blocker families, all fixed
by Claude Code and re-verified: a malformed v1 ledger file was mutated
before rejection, two concurrent exact-v1 opens raced the migration,
stored non-UTC offsets were silently normalized, SQLite INTEGER
affinity admitted non-integer counters, dropped/reshaped/partial
lookup indexes were accepted on reopen, a repository-construction
rejection leaked the open connection, and corrupt stored values leaked
through the chained decoder exception in tracebacks. Final local
evidence at PASS: job-store 35 passed; focused jobs/persistence +
packaging 750 passed / 7 skipped; the `tests/test_v3*.py` set 1388
passed / 7 skipped, and that set plus `tests/test_packaging.py` 1395
passed / 7 skipped; Windows characterization 15 passed with the four
known
fcntl collection blockers excluded; changed-file Ruff and
`git diff --check` clean. Merge and GitHub CI remain explicitly
pending until Codex records them after the GitHub checks run.
V3-02C2 must start as a new single-PR Codex task from the latest
reviewed `v3` and own only the atomic transition/event persistence
boundary: transactional application of the accepted B2 commands,
immutable transition events with the semantic fingerprint and
replayable result evidence, same-command replay vs semantic conflict,
projection/event atomicity, and repository ownership fencing.

V3-02C2 implements that slice in the same isolated store
(`trader/persistence/`): schema v3
(`job-transition-events-v1`) adds the append-only
`job_transition_events` ledger — integer primary key, foreign key to
`jobs`, positive event schema version, per-job sequence from 1,
command idempotency key, lowercase SHA-256 semantic fingerprint,
canonical complete prior-snapshot/command/result payloads, typed
prior/result statuses and attempt counts, and UTC `recorded_at`, with
`UNIQUE (job_id, sequence)` as the exact lookup edge and
`UNIQUE (job_id, idempotency_key)` as the replay edge, all validated on
open — plus a fresh cumulative v1/v2/v3 initialization, an exact
transactional concurrent-safe v2 -> v3 migration preserving every row,
a ledger-prefix preflight that rejects a store already carrying any
later-generation table before a lower migration writes anything, a
no-op current reopen, and fail-closed partial/newer/malformed
rejection with every C1 live-path/identity guard kept. The private
`JobRepository` gains `apply_transition(job_id, command)` —
`BEGIN IMMEDIATE`, exact reload/decode and full ordered event
chain/head validation before any replay or conflict decision, same-key
replay returning the validated original result with no write
(different semantics is a typed fixed secret-safe conflict), the pure
kernel, and one atomic event-plus-
projection commit compare-and-swapped on the job id, prior status,
exact attempt count, and null-safe prior claim token with rowcount one
— and `events(job_id)` for deterministic immutable typed reads whose
strict canonical decode recomputes the fingerprint, re-runs the kernel
over prior+command, and proves anchors/identity/adjacency/immutable
fields/head agreement, with typed secret-safe not-found/CAS/corruption
failures and suppressed value-bearing exception chaining. The
fingerprint is schema-tagged canonical JSON over every command field
except the idempotency key; B2 fencing is unchanged and cross-job key
reuse is allowed. No renewal/reclaim, due scan, policy, adapter,
runtime, CLI, API, UI, V2 surface, or order semantics is added. The
full contract and the recorded review evidence live in
`docs/architecture/v3-contracts.md` (V3-02C2 section).

V3-02C3a implements the first separately contracted V3-02C3 slice —
owned lease renewal only — across the same isolated packages:
`trader/jobs/job_transitions.py` gains exactly the `renew` kind and
the two owned-lease same-status edges (claimed -> claimed, running ->
running, the sole same-state transitions in the closed table), with a
command carrying exactly the existing idempotency key, exact expected
attempt count, occurrence time, and owner/token/expiry triple and no
other evidence; requiring the exact current owner, token, and
attempt, occurrence strictly before the current lease expiry and the
hard deadline, a new lease strictly beyond the current one and no
later than the deadline (occurrence at either boundary rejects, an
equal new lease rejects, a new lease exactly at the deadline is
allowed), changing exactly `lease_until` on success, proving the same
occurrence-time and provenance evidence on direct result
construction, and never inferring any retry from an error class or
history. Persistence flows through the unchanged C2
`apply_transition`/event authority — one full prior/command/result
event plus the projection swap atomically, structural event schema
stayed at v1, exact replay/conflict semantics unchanged — while the
SQL compare-and-swap is strengthened to bind the exact prior status,
attempt count, null-safe owner, token, and lease expiry: `BEGIN
IMMEDIATE` serialization keeps a later distinct-key renewal reloading
the committed head and strictly extending the current lease, and the
strengthened binding is defense-in-depth that fails closed and rolls
back atomically on any unexpected projection mutation between the
validated read and the swap. The isolated store ledger
bumps to exactly `(4, "job-lease-renewal-v1")` as an atomic
capability-marker migration owning no table and changing no DDL
shape: fresh cumulative v1-v4 initialization, exact transactional
v3 -> v4 upgrade preserving every row, no-op v4 reopen, concurrent
upgrade safety, and newer-ledger fencing of older binaries, with all
C1/C2 isolation and corruption guards kept. The full contract lives
in `docs/architecture/v3-contracts.md` (V3-02C3a section); no
reclaim, expired-lease recovery, due/deadline scan or selection,
scheduler/runtime, adapter, CLI/API/UI, worker policy, order or
execution semantics, or V2 surface is added.

V3-02C3b implements the second separately contracted V3-02C3 slice —
atomically reclaiming one explicitly identified expired-lease job —
across the same isolated packages: `trader/jobs/job_transitions.py`
gains exactly the `reclaim` kind and its two edges (claimed ->
claimed, running -> claimed, always returning to `claimed` so a
replacement worker issues the existing `start` separately), with a
command carrying exactly the existing idempotency key, exact expected
attempt count, occurrence time, and the complete new
owner/token/expiry triple — and no prior-owner credential,
runtime/output evidence, or error classification. The kernel
requires the exact current claimed/running snapshot with a positive
attempt count and an unconsumed attempt, `occurred_at` at or after
the expired `lease_until` and strictly before the hard `deadline_at`,
a new lease strictly after the occurrence and no later than the
deadline, and a rotated claim token while the owner may stay the
same logical worker (the rotated token plus incremented attempt is
the stale-process fence); success increments the attempt exactly
once, replaces the lease triple, sets status to `claimed`, and
clears the prior attempt's `started_at`/`runtime_ref`, with no
output/error/completion evidence created and recovery never an
action authorized by the expired owner or inferred from an error
class or history. Old-owner commands are fenced twice after a
reclaim (stale expected attempt plus superseded token), and reusing
the prior token for a reclaim is itself rejected. Persistence flows
through the unchanged C2 `apply_transition`/event authority — one
full prior/command/result event plus the projection swap atomically,
structural event schema stayed at v1, exact replay/conflict semantics
unchanged, no reclaim scan/list/query API — while the existing
projection CAS binds the exact prior status, attempt, null-safe
owner, token, and lease-until: two same-time distinct-key competing
reclaims cannot both win (the loser reloads the fresh active lease
and new attempt and fails closed; a genuinely later command reclaims
only after that newer lease also expires and another attempt
remains), and the prior-lease expiry plus token rotation are proven
by reapplying the pure kernel to the frozen prior snapshot + command
in the event chain. The isolated store ledger
bumps to exactly `(5, "job-expired-lease-reclaim-v1")` as an atomic
capability-marker migration owning no table and changing no DDL
shape: fresh cumulative v1-v5 initialization, exact transactional
v4 -> v5 upgrade preserving every row byte-for-byte, no-op v5 reopen,
concurrent upgrade safety, and newer-ledger fencing of older binaries
(a v5 store fences a pre-C3b binary), with all C1/C2/C3a isolation
and corruption guards kept and production V2 storage untouched. The
full contract lives
in `docs/architecture/v3-contracts.md` (V3-02C3b section); no C3c
deadline/due scan or cross-row atomic selection, scheduler/runtime,
adapter, CLI/API/UI, worker policy, generic retry policy, order or
execution semantics, or V2 surface is added.

V3-02C3c implements the third separately contracted V3-02C3 slice —
the deadline/due read scan and idempotent cross-row atomic selection —
in the same isolated packages: `trader/persistence/` adds the strict
frozen `JobDueSelectionRequest` (a global selection key, the exact UTC
`occurred_at`, the explicit claim lease triple, and an explicit
classification whose class is exactly `DEADLINE_EXPIRED`), the
canonical request codec with its schema-tagged semantic fingerprint,
the pure eligibility predicate and `(deadline_at, scheduled_at,
job_id)` total order over decoded Python UTC datetimes, and two
store/repository-only APIs: read-only `due_jobs(occurred_at)` (every
persisted row strictly reconstructed before eligibility — no SQL time
predicate can hide a corrupt row — chains of every returned row
validated, no mutation, no ownership) and one-`BEGIN IMMEDIATE`
`select_due(request)` (an overdue winner applies the existing
tokenless `expire`, a due scheduled winner the existing `claim`, both
built with the request key as the per-job command key and the selected
snapshot's current attempt count; event, projection, and selection
outcome commit atomically together, or one durable `none` outcome
commits for an exact empty scan; an earliest-winner lease mismatch
fails closed without substituting a later row; `DomainJob`, the
transition vocabulary, and every C3a/C3b edge stay unchanged). The
selection idempotency key is globally unique with same-key/same-request
replay returning the originally recorded result — including the
original `None`, before or after later advancement — and any semantic
difference a typed secret-safe conflict; a non-empty outcome references
exactly one existing transition event and replay strictly re-proves
the request, both fingerprints, the selected job's full chain/head,
and the outcome/event binding, while corruption, forged bindings,
noncanonical payloads, and drift fail closed without repair. The
isolated store ledger bumps to exactly `(6, "job-deadline-due-selection-v1")`
with the minimal append-only `job_due_selections` ledger (globally
unique selection key, request fingerprint, canonical request payload,
exact outcome, unique nullable event foreign key with the outcome/
reference pairing CHECK, UTC `recorded_at`): fresh cumulative v1-v6
initialization, exact transactional v5 -> v6 upgrade preserving every
row byte-for-byte, no-op v6 reopen, concurrent upgrade safety, and
newer-ledger fencing of older binaries (a v6 store fences a pre-C3c
binary), with all C1/C2/C3a/C3b isolation and corruption guards kept
and production V2 storage untouched. The full contract lives in
`docs/architecture/v3-contracts.md` (V3-02C3c section); no
scheduler/runtime/Prefect/OpenClaw wiring, adapter, V2 mapping,
CLI/API/UI, lane/batch/capacity/fairness/retry/backoff policy (#158
capacity mechanisms remain later scheduler/application work — this
slice supplies only the generic deadline-ordered repository
primitive), order or execution semantics, or V2 surface is added.

### 4.5 Agent boundary

Proposed package: `trader/agents/`.

- `contracts.py`: versioned `AgentTask`, `AgentResult`, artifact references,
  provenance, tool policy, cutoff, deadline, and schema identity.
- `gateway.py`: submit/poll/cancel semantics and typed validation.
- `backends/openclaw.py`: the first production adapter, built from current K3
  dispatch/session/provenance logic.
- Candidate runtime adapters are evaluated offline in the order OpenCode,
  Pi, then Codex, only after RT-00 feasibility and separate owner approval
  ([#143 §8](https://github.com/longerian/auto-polymarket-trader/issues/143),
  [#614](https://github.com/longerian/auto-polymarket-trader/issues/614)). This is an evaluation order, not a performance ranking or
  production switch.
- `backends/pydantic_ai.py`: deferred optional adapter, last and only if a
  demonstrated need remains ([#143 §8](https://github.com/longerian/auto-polymarket-trader/issues/143),
  [#614](https://github.com/longerian/auto-polymarket-trader/issues/614)); never a prerequisite for T-2,
  V3-09A, V3-10, or live execution. The merged V3-08A fixture (#648) is local
  synthetic evidence only; it does not complete this adapter, prove model
  benefit, or demonstrate production wiring.

`AgentTask` includes task type, subject, requested model/capability, immutable
input references and hashes, knowledge cutoff, deadline, tool policy, output
schema name/version/hash, and provenance requirements. `AgentResult` includes
effective provider/model, fallback path, status, validated output, artifact
references, usage/latency, and validation errors.

The northbound OpenClaw conversational console and southbound
`OpenClawBackend` are different principals with separate permissions. The
console may call Product Control API operations allowed to the operator. The
backend can only fulfill a typed cognitive task and cannot call control commands.

### 4.5.1 Runtime choice and Harness² research lab (#143, #613, #614)

**Runtime is an independently evaluated backend variable.** OpenClaw remains
the default and reference baseline. After a read-only RT-00 feasibility review
and a separate owner decision, the candidate order is OpenCode, Pi, Codex, then
PydanticAI only if needed. This is a development priority, not a quality
conclusion. Every candidate must preserve the typed AgentTask/AgentResult
boundary, centrally approved routing, independent evidence/schema validation,
and the existing authority gates. No candidate is selected merely to satisfy a
dependency or complete a numbered phase.

The `V3-7` / `V3-07A–F` runtime labels in the older #143/#614 planning text are
backlog aliases. The current V3-07A–O commits are Prefect, scheduler, and
time-window evidence; they are not runtime backend implementations and keep
their existing names. The aliases neither rename nor renumber that Git history.
RT-00 is feasibility only: it may assess the real transport, isolation,
permissions, data availability, model identity, and cost bounds, but it does not
authorize a new runtime, benchmark, model call, route, or production change.

**Harness² is a separate Research Lab optimizer, not a runtime or a business
Harness.** Keep the four variables distinct:

| Variable | Meaning | Comparison discipline |
|---|---|---|
| Model | Effective model and version | Record requested and effective identity; hold fixed when measuring runtime or optimizer effects. |
| Runtime | OpenClaw, OpenCode, Pi, Codex, or (last/optional) PydanticAI | OpenClaw is the reference; compare one approved candidate at a time with the same task, model, business Harness, tools, and evidence contract. |
| Business Harness | The project's research prompts, schemas, instructions, and approved tools | Version and hash the candidate; change only the approved surface for a paired comparison. |
| Optimizer | Harness² proposing and evaluating business-Harness candidates | Treat as an independent offline research experiment; it does not become an AgentGateway runtime or a production authority. |

Master already contains the project's harness proposal/evolution and lineage
foundation (`trader/harness_evolution.py`,
`docs/evolution/self-evolution-runbook.md`, and closed issue
[#107](https://github.com/longerian/auto-polymarket-trader/issues/107)). That
path records proposals, evaluations, content identity, and evolution events;
the default static paired evaluator consumes supplied scores and does not
itself prove a candidate rollout. Preserve the boundary between harness
evolution and strategy-parameter evolution.

Issue [#613](https://github.com/longerian/auto-polymarket-trader/issues/613)
remains **PLANNED / HOLD**: Google Harness² upstream adaptation is not an active
or completed integration. Preserve its option A—fixed upstream PPC and
experience library with an OpenClaw adapter—and #614's independently testable
OpenCode substrate as an alternative. Do not silently replace one with the
other or treat either as selected.

If separately authorized, the first proposed step is H2-00 feasibility audit
and ADR. H2-00 must inspect upstream/version compatibility, existing V2/V3
evidence seams, real transport and isolation options, input coverage, output
contracts, valid effective-model identity, permissions, budget, and exit
criteria. No H2-00 has been performed by this plan update. Until explicit owner
approval, do not install or run Harness² or a new runtime, request an external
model, use online or live match data, or start an experiment.

Any later approved offline experiment must use immutable point-in-time inputs
and a fixed information cutoff, with no result, settlement, or other future
information in the optimizer's input or candidate execution context. Validate
versioned input/output schemas and effective model identity; isolate each run,
workspace, session, and output root; and bind traces and outputs to a manifest.
For a paired comparison, hold runtime, model, business Harness inputs, tools,
and evaluator constant except for the single variable being tested. Use an
untouched holdout set for independent evaluation and preserve lineage for every
candidate, rejection, source, and decision. Harness² may emit recommendations
or candidate artifacts only. An independent evaluation and explicit human
promotion are required; it receives no production routing, research-semantic,
strategy, control-plane, trading, approval, or safeguard authority.

V3-03A implements the contract half of this boundary as the isolated
`trader/agents/` package — exactly `contracts.py` (the immutable,
versioned `AgentTask`/`AgentResult` envelopes plus their nested frozen
records and typed vocabularies over envelope contract version 1, with
strict non-coercing fail-closed construction and fixed secret-safe
rejection text) and `backend.py` (the one-method `AgentBackend`
Protocol; no concrete backend, submit/poll/cancel/retry surface) —
per the Codex-approved exact data contract in
`docs/architecture/v3-03a-agent-contract-plan.md`, with the code
mapping recorded in the V3-03A section of `v3-contracts.md`. Standard
library only, no V2 imports/wiring, no gateway/backend implementation,
codec, session, network, tool, file, persistence, scheduler, or CLI
surface: behavior change is the new isolated contract API alone, and
production behavior is unchanged.

V3-03B implements the deterministic acceptance kernel of this boundary
as `trader/agents/gateway.py` — `AgentGateway` over six explicitly
injected dependencies (the backend plus the trusted `ArtifactSource`,
`SchemaSource`, `ExecutionEvidenceVerifier`, `OutputValidator`, and
`GatewayClock` ports), the closed `GatewayReason` vocabulary, and the
strict frozen `ArtifactContent`/`ValidatedBundle`/`GatewayOutcome`
records — per the Codex-approved contract in
`docs/architecture/v3-03b-agent-validation-plan.md`, with the code
mapping recorded in the V3-03B section of `v3-contracts.md`. The
kernel is deterministic and in-memory only: it accepts one
invocation's untrusted result into an immutable validated bundle and
never promotes, stages, persists, schedules, retries, or trades. The
`gateway.py: submit/poll/cancel` sketch above predates the approved
contract; there is deliberately no submit/poll/cancel surface, no
promotion port, and no concrete transport — those stay separately
contracted (03B2/03C, then 03C's OpenClaw adapter). Standard library
only, no V2 imports/wiring: behavior change is the new isolated
application API alone, and production behavior is unchanged.

V3-03C1 implements the first concrete backend adapter while preserving that
kernel boundary: `trader/agents/backends/openclaw.py` renders an immutable
`AgentTask` into a versioned bounded canonical OpenClaw request, invokes one
exact injected typed transport/session-runner port exactly once, and strictly
decodes its untrusted response into the existing `AgentResult`. It returns only
opaque transport-staged output/evidence references; it performs no artifact
read/write/move/promotion, persistence, replay, retry, scheduling, domain
transition, or trading action. The real CLI/network/session/filesystem
transport and production composition root remain absent; hermetic fakes prove
the minimal `AgentTask -> OpenClawBackend -> AgentGateway` accepted/rejected
vertical. The exact contract and incident/L-001/L-008/L-009 mapping live in
`v3-03c1-openclaw-backend-plan.md`. Behavior change is additive isolated API;
production behavior remains unchanged before V3-10.

### 4.6 Runtime adapter

Proposed package: `trader/runtime/` with `prefect_adapter.py` and flow modules.

Prefect owns operational schedule, task execution, timeout, retry invocation,
and logs. It does not store candidate truth, choose transitions, classify live
risk, or replace SQLite leases/idempotency. `trader.db` stores only opaque
Prefect deployment/flow/task references needed for audit.

Prefect has a separate database and credentials from production business state.
Its first POC is the post-delivery daily-review sidecar from #142, whose
deterministic mechanics are owned first by V3-04V (section 4.6.1): the V3-05
POC proves the operational adapter around those mechanics and never redefines
them. Migration order after acceptance is sidecar, core daily review, recovery
dispatcher, base scan, and T-2 last. T-2 cannot migrate until dense-cohort,
duplicate-invocation, deadline, lease-loss, and restart tests are green.

### 4.6.1 Near-term visible vertical bridge (V3-04V)

V3-04V is the explicit near-term visible-vertical/convergence bridge
interposed before the V3-05 Prefect POC. It is not a Product Control phase:
the completed Product Control work (V3-04A–C) remains historical with its
names and contracts unchanged, and the remaining horizontal Product Control
expansion stays deferred behind the bridge. It reconciles the #143 umbrella
narrative (whose original V3-4/V3-5 wording predates the completed Product
Control slices) with repository history: the next authority to build is the
deterministic vertical the deferred horizontal reads depend on. V3-04V owns
the deterministic daily-review-sidecar mechanics, as isolated
Python/V3-store authority over recorded inputs and fixtures:

- **Durable prepare/spawn/collect/finalize continuation.** The sidecar
  occurrence is represented by one or more DomainJobs plus durable
  checkpoint/evidence state in the isolated V3 store; every continuation
  boundary across prepare/spawn/collect/finalize is durable and
  runtime/job-owned. The exact one-job-versus-multiple-job decomposition is
  decided by the V3-04V implementation contract/ADR, not by this plan.
  V3-04V1 has now frozen that decision as one occurrence-scoped parent
  `DomainJob` plus an append-only intent/completed checkpoint/evidence chain;
  see `v3-04v1-daily-review-sidecar-foundation-plan.md`. The contract is
  landed and the V3-04V1 foundation (pure sidecar contracts, private
  repository, and schema generation 9) is implemented; phase execution,
  completeness reconciliation, delivery, and Product Control
  exposure remain later sub-slices. V3-04V2a has additionally landed the
  centrally owned routing/fallback policy contracts
  (`trader/agents/routing.py`; see
  `v3-04v2a-central-agent-routing-policy-plan.md`) — the immutable approved
  route registry, deterministic route fingerprints, and the override-free
  central `route_agent_task` factory that closes the #238 call-site
  override shape; V3-04V2b has additionally landed the route-aware
  backend binding as the isolated pre-cutover facade
  `trader/agents/backends/openclaw_route.py` (see
  `v3-04v2b-route-aware-openclaw-backend-binding-plan.md`) — only a
  genuine current routed task may bind, the approved snapshot's exact
  dedicated profile must be proven from strict read-only runtime
  profile evidence before the transport is called, the outbound
  request has no explicit model/provider/fallback override, and the
  complete route/profile proof rides inside the hashed execution
  evidence through unchanged gateway/C2a/C2b acceptance.
  V3-04V3a has additionally landed the pure deterministic continuation
  projection, V3-04V3b1 the durable one-step next-intent issuance, and
  V3-04V3b2a/b2b the COLLECT effect-proof foundation and its
  proof-gated completion. V3-04V3c1 status/handoff: the isolated
  durable PREPARE manifest foundation is implemented on branch
  `codex/v3-04v3c1-prepare-manifest` from the exact v3 baseline
  `f081ac9` and has passed local Codex exact-head adversarial review
  (see
  `2026-09-29-v3-04v3c1-durable-prepare-manifest-foundation-plan.md`).
  It provides exactly one immutable, content-addressed daily-review
  PREPARE manifest fact per occurrence and per bound sequence-1
  prepare intent — ordered inputs, one content-addressed work plan,
  ordered work items/tasks with route and blind-packet bindings, and
  ordered output expectations — accepted and strictly read through the
  V3-04V1 repository under schema generation 10. The stored manifest is
  effect-output registration only: it proves no prepare work executed
  and appends no checkpoint. The deterministic PREPARE producer, the
  PREPARE effect proof/completion, SPAWN, #260 completeness, #229
  fairness, and production composition remain future separately
  reviewed slices, and merge remains gated on all three required
  self-hosted checks (`v3-characterization`, `focused-tests`,
  `full-suite`) being green.
  V3-04V3c2a status/handoff: the pure deterministic PREPARE assembler
  is implemented on branch `codex/v3-04v3c2a-prepare-assembler` from
  the exact v3 baseline `084e36a` under the frozen ADR
  `2026-09-30-v3-04v3c2a-deterministic-prepare-assembler-plan.md`
  (plan-only commit `dff7a01`). It accepts one exact sequence-1
  PREPARE INTENT occurrence, one closed content-addressed prepare fact
  set, and the current ownership/time inputs, consumes the V3-04V2a
  central route factory for the two fixed Judge A/B roles, and
  deterministically mints the canonical work-plan bytes/digest, the
  exact V3-04V3c1 manifest, and the exact C1 acceptance command
  through the single-sourced C1 builder extraction — performing no
  persistence, no Agent/backend call, and no checkpoint, proof,
  completion, SPAWN, fairness, capacity, or delivery authority. The
  upstream validated-fact producer, the c2b persistence application,
  PREPARE effect proof/completion, and production composition remain
  future separately reviewed slices, and merge remains gated on all
  three required self-hosted checks being green plus Codex exact-head
  review PASS.
  V3-04V3c2b status/handoff: the one-step PREPARE persistence
  application is implemented on branch
  `codex/v3-04v3c2b-prepare-persistence` from the exact v3 baseline
  `3d5afe0` under the frozen ADR
  `2026-09-30-v3-04v3c2b-prepare-persistence-application-plan.md`
  (plan-only commit `e609a5c`; implementation `121d7e5`; correction
  `38ad217`). The narrow
  `SidecarPreparePersistenceService` accepts only an exact genuine
  V3-04V3c2a assembly result — revalidated by the module-private
  genuine-result handoff before any port call — reads the named
  occurrence once, submits the result's exact existing C1 acceptance
  command by identity at most once to the byte/behavior unchanged
  V3-04V3c1 transaction (schema generation 10 untouched), returns the
  exact strictly reconstructed C1 record, and resolves an unknown store
  outcome with at most one strict manifest read that proves success
  only by the exact content-addressed c2a manifest, failing closed as
  `SidecarPrepareCommitUnknown` otherwise. It adds no second
  persistence truth, row, table, schema, checkpoint, or disposition,
  and grants no proof, completion, SPAWN, fairness, capacity, or
  production authority. The upstream validated-fact producer, PREPARE
  effect proof/completion, SPAWN, and production composition remain
  future separately reviewed slices. Codex exact-head adversarial
  review has recorded PASS at implementation head `38ad217`; merge
  remains gated on the three required self-hosted checks
  (`v3-characterization`, `focused-tests`, `full-suite`) being green on
  remote CI.
  V3-04V3c3a status/handoff: the validated PREPARE fact producer is
  implemented on branch `codex/v3-04v3c3a-prepare-fact-producer` from
  the exact v3 baseline `abfa50e` under the frozen ADR
  `2026-10-02-v3-04v3c3a-validated-prepare-fact-producer-plan.md`
  (plan-only commit `c2654a0`). The one pure typed operation
  `produce_daily_review_prepare_facts` accepts an explicitly injected
  immutable bounded source inventory, the matching captured bytes, and
  one exact durable sequence-1 PREPARE INTENT scene; authenticates
  every capture against its declared digest with exact one-capture
  inventory coverage; enforces the strict UTF-8/unique-key JSON
  envelope schema and exact scene lineage; rejects the frozen
  hindsight/settlement key names anywhere in the captured JSON; and
  derives the canonical cutoff-filtered decision-source bytes and the
  two role-bound Judge A/B blind-packet bytes whose digests become the
  `PrepareSourceFact`/`PrepareBlindPacketFact` identities c2a consumes
  — so every c2a-consumed digest addresses derived cutoff-safe forward
  bytes rather than raw captures. It privately mints one genuine
  content-addressed `DailyReviewPrepareFactSet` whose
  repr/compare-excluded `_capability` binds exactly one object and its
  complete semantics; the module-private
  `_validate_genuine_prepare_fact_set` handoff — called at the start
  of `assemble_sidecar_prepare_manifest` and exported nowhere — is the
  only c2a change, so directly constructed, cloned, replaced, or
  reflectively mutated fact sets reject before any fence, route, or
  result, and c2a semantics stay byte-for-byte unchanged for the same
  genuine fact semantics. Behavior change: yes, limited to the
  isolated pre-cutover V3 producer capability and the private
  c3a-to-c2a handoff; production behavior change: no. PREPARE effect
  proof/sequence-2 completion, SPAWN, #260 global completeness, #229
  fairness/capacity, Agent/runtime composition, later phases, and all
  production/trading behavior remain unconsumed. Codex exact-head
  adversarial review and the three required self-hosted checks
  (`v3-characterization`, `focused-tests`, `full-suite`) remain the
  merge gates.
  Continuation is never an OpenClaw `sessions_yield`, an in-memory Agent
  wakeup, or any prompt-loop promise (L-001 amendment). A process exit, a
  session loss, or an agent restart resumes from durable job/checkpoint
  state or fails closed — it never silently abandons the run (#142/#226
  zero-spawn and non-finalize failures).
- **Independent deterministic completeness reconciliation/audit.** An
  out-of-band reconciler reconstructs expected versus actual side-effect
  completeness — spawned judges, produced artifacts, deliveries — from
  durable evidence alone. The in-band self-check cannot cover runtime
  non-execution and is never the completeness authority (L-001 amendment).
- **Final delivery manifest/digest gate at the actual publish boundary.**
  Delivery is authorized only by a manifest that covers every delivery path,
  with content digests verified at the moment of publish. A gate over one of
  several paths authorizes nothing (#255/#260).
- **Centrally owned backend routing/fallback policy.** The approved
  routing/fallback policy is owned where it is approved; call sites select
  among approved options at most and their parameters cannot bypass it
  (#238).

V3-04V is isolated by construction: it takes no production authority, never
registers, replaces, disables, or retires production cron, writes only to the
isolated V3 data root, and cannot affect trading or T-2. It may decompose
into sub-slices (V3-04V1, V3-04V2, …), each still changing at most one
authority boundary. Horizontal Product Control expansion (section 4.2
deferral) waits behind this bridge: the deferred reads report semantic and
runtime truth that only the vertical can establish. V3-04V is not a Prefect
slice — the V3-05 POC schedules these mechanics later.

### 4.7 Decision evidence and replay (L-014)

L-014 adds a Decision Evidence / Replay architecture as a later-phase
delivery plan. It is recorded here as target architecture only: nothing in
it is implemented by this alignment, and it is explicitly not part of the
V3-04V vertical bridge — its implementation lands in the later
replay/evaluation/data-continuity/cutover-hardening slices (V3-09A/V3-09B in
section 9).

- **Capture at the consumption point.** Decision-time inputs are captured
  where they are consumed: repository/code revision is captured as an
  identity (the repo SHA / code revision), while configuration, prompt,
  schema, and the producer/retrieval inputs are captured as exact bytes
  plus hashes as applicable — together with the requested/effective model
  and fallback path, session/delegation evidence, market snapshot, feature
  snapshot, retrieval/web evidence bytes, raw producer output, validated
  output, strategy definition/config/calibration identity, and the
  gate/risk/sizing/account state actually used, each as applicable to the
  decision kind. Missing decision-time inputs may not later be
  reconstructed and presented as exact.
- **Capture failure downgrades, never rewrites.** A capture failure may
  only truthfully downgrade replay readiness to PARTIAL or NON_REPLAYABLE
  as appropriate; it must not change the original trading/decision
  outcome.
- **Two replay modes, never conflated.** Deterministic strategy replay
  (frozen inputs, no LLM, no network) and frozen-context research replay
  (the full producer-visible context, re-runnable offline against a new
  model) are distinct capabilities with distinct completeness requirements;
  the exact V3 enum/type names that encode the distinction are deferred to
  V3-09A.
- **Verifier-derived readiness.** Replay readiness is computed by an
  independent verifier from bound observable facts and is never a producer
  self-report. The plan-level readiness vocabulary is exactly
  FULL/PARTIAL/NON_REPLAYABLE; exact V3 enum/type names are deferred to
  V3-09A.
- **Hindsight exclusion.** Settlement and hindsight labels are append-only
  and physically excluded from replay inputs; suspected leakage downgrades
  readiness rather than being repaired away.
- **Write-once, content-addressed evidence.** Decision evidence is stored
  write-once and content-addressed with exact lineage binding. The same
  identity with different content is a conflict that poisons the identity:
  the conflicting evidence is quarantined, never silently replaced, repaired,
  or averaged into validity.
- **Backup acceptance.** A backup is accepted only with an online-consistent
  backup (never a mid-write copy), a recorded manifest with content hashes,
  independent verification of a second copy, a scratch restore plus
  `quick_check`, and reference-safe retention — backups are
  manifest-referenced evidence and never an authority that can shadow live
  truth.

The existing V2 replay work (#236 PR-A on `master`: replay-readiness SSOT,
`ReplayBundleV1`, audit CLI) is semantic precedent and a fixture source,
not vocabulary or implementation authority.
Current V2 paths, cron, Feishu delivery, and pipeline glue must not become
V3 authority by relabeling: V3 implements its own evidence/replay slices
inside its isolated boundary, and any reuse is a deliberate, reviewed
reimplementation decision. Baseline advancement under replay evidence
remains governed by invariant 11 (L-015): only an independently verified
GREEN outcome advances a baseline.

## 5. Current-to-target code map

| Current code or artifact | Current authority/problem | V3 owner and disposition |
|---|---|---|
| `trader/operations.py` | Large workflow service; shared stage dispatch plus candidate-specific repairs | Split transition logic into candidate application service. Retain a compatibility facade until all callers move. |
| `trader/operations_models.py` | Workflow-wide stage/status vocabulary | Keep occurrence/audit DTOs; candidate next-action truth moves to candidate aggregate. |
| `trader/operations_storage.py` | Stage attempts and shared-row progress/error repair | Becomes legacy projector/adapter; candidate events and versions become transition authority. |
| `trader/automation.py` | Durable T-2 rows, leases, capacity, claim fencing, reconciliation | Preserve proven algorithms; generalize behind job repository without changing T-2 policy. Migrate T-2 last. |
| `trader/net_recovery.py`, `trader/recovery_dispatch.py` | Separate durable network retry authority; base owns claims while T-2 uses passive gates | Map rows to typed jobs/errors after candidate/job core is proven; preserve ownership split. |
| `trader/daily.py` | Deterministic run directories, manifests, fingerprints, research briefs, finalization, strategy artifacts | Keep as deterministic domain services; replace filesystem control decisions with explicit command results and event references. |
| `trader/k3_dispatch.py`, delegation ledger/context modules | Deterministic OpenClaw spawn, staging, validation, promotion, provenance and fallback evidence | Extract versioned AgentGateway/OpenClawBackend contracts while preserving staging and effective-model checks from #99/#108/#112. |
| `trader/execution.py` | Preflight, remote submission, reconciliation, side-effect-aware failure taxonomy | Remains a protected trading boundary behind application commands; no generic job retry may call execution. |
| `trader/approvals.py`, `trader/auto_execution.py` | Exact snapshot approval, narrow auto policy, halt semantics | Remain authoritative. Product Control API delegates; it never duplicates approval logic. |
| `trader/storage.py`, `trader/schema.sql`, `trader/migrations.py` | SQLite domain store; current schema version 5; additive migrations and live DB guard | Add repositories/tables through numbered migrations; retain immutable strategy and execution tables. V3 candidate truth rehearses in the isolated `trader/persistence/` store (V3-01B: own SQLite file, `application_id`, and migration ledger, never `trader.db`) until the V3-10 cutover; this row's V2 machinery stays untouched before that. |
| `trader/cli.py` | Composition root plus very large command/application facade | Shrink to transport/composition adapter. Preserve command names, JSON envelopes, and exit behavior during compatibility window. |
| `trader/dashboard_read.py`, `dashboard_models.py` | Hand-written read projections over current tables | Move behind Product Control API query handlers/read models; retain existing response shapes until versioned replacement exists. |
| `trader/dashboard_server.py` | Loopback-only GET server; non-GET returns 405 | Retain unchanged through read-only V3 console phases. Add commands only in a separately secured transport PR. |
| `trader/dashboard_static/*` | Three read-only views: match day, assets/performance, diagnostics/recovery | Evolve to #143's seven product views using shared API DTOs and `DESIGN.md`; no duplicated state logic in JavaScript. |
| `openclaw/prompts/scan-12h.md` | Prompt currently branches and loops over deterministic work | Reduce to typed console invocation once Python flow owns branching/checkpointing. |
| `openclaw/prompts/t2-dispatch.md` | Prompt interprets required actions and continues a session loop | Replace with thin worker trigger only after durable job migration; T-2 is last. |
| `openclaw/prompts/recovery-dispatch.md` | Thin but still interprets dispatcher output | Replace after recovery job adapter is proven. |
| `openclaw/prompts/daily-review.md` | Cognition, mechanics, delivery, eval, judging, evolution, SQL and backup coupled in one sampled program | #142 defines the core/sidecar boundary this decomposition follows, but its production convergence does not block development. Deterministic mechanics move to Python and cognitive steps become AgentTasks; production prompt replacement stays behind V3-10. |
| `openclaw/cron/cron-manifest.yaml` | Repository mirror of deployed schedules, not runtime truth | Initially unchanged. Later generated/validated deployment manifest; deployed runtime remains explicitly observable. |

## 6. Database migration strategy

Decision-time evidence continuity (L-014, section 4.7) is part of this
strategy: the V3-09A/V3-09B slices extend the same additive, isolated, and
reversible discipline to decision evidence, replay readiness, and backup
acceptance.

### 6.1 Additive V3 schema

Exact names are finalized by ADR and migration review, but the proposed tables
are:

- `candidates`: current projection, identity, occurrence/market references,
  state, terminal reason, version, and timestamps;
- `candidate_events`: immutable transition log with schema version,
  idempotency key, evidence hashes, job/attempt reference, and prior/resulting
  versions;
- `durable_jobs`: generic scheduling, lease, deadline, subject, status, and
  latest error fields;
- `job_attempts`: immutable attempt history and runtime references;
- `agent_tasks`, `agent_attempts`, and `agent_results`: typed cognitive work and
  provenance without using prompt/session state as truth;
- `control_command_audit`: northbound actor, risk class, request fingerprint,
  authorization evidence, outcome, and target version;
- optional `runtime_refs`: opaque Prefect identifiers only.

Foreign keys point to existing market, workflow, strategy, approval, and order
rows where those entities exist. JSON is reserved for versioned payloads and
external evidence; state, identity, deadlines, leases, hashes, and classifications
remain indexed columns.

V3-01B implements the Candidate portion of this strategy in an isolated store:
`trader/persistence/` owns a dedicated V3-only SQLite file with its own
`PRAGMA application_id` (`0x56334331`) and `v3_schema_migrations` ledger,
opened only through an explicit caller-supplied path (no production default,
no `AUTO_POLYMARKET_DB_PATH` fallback) with fail-closed rejection of the live
V2 database — including symlink aliases — in every mode, and of V2-shaped,
foreign-application, mixed-marker, malformed, or newer-schema files. It is
pre-cutover rehearsal infrastructure: `trader/schema.sql`,
`trader/migrations.py`, `CURRENT_SCHEMA_VERSION`, and the existing V2
`Storage` are unchanged, and no production routing or authority changes.

### 6.2 Expand, backfill, compare, switch, contract

Steps 1–6 are implemented and rehearsed before V3-10 only against isolated V3
stores, copied fixtures, or immutable V2 exports. They do not expand or write the
live V2 database and do not route production commands. V3-10 repeats the
rehearsed import into the new production V3 store and performs the only production
authority switch.

1. **Expand:** add tables/indexes with `CREATE ... IF NOT EXISTS`; increment
   `CURRENT_SCHEMA_VERSION`; reject binaries older than the database as today.
2. **Backfill:** deterministically project legacy candidates from manifests,
   `workflow_stage_attempts.candidate_key`, strategies, approvals, orders,
   settlements, and terminal evidence. Never infer a favorable state from a
   shared workflow stage alone.
3. **Quarantine ambiguity:** rows with conflicting/missing lineage become
   `legacy_unresolved` import records and fail closed. They are not silently
   promoted to `TRADE_ELIGIBLE`.
4. **Shadow compare:** recorded V2 operations remain the reference while the V3
   projector independently computes state/next action in an isolated store.
   Comparison results are persisted outside V2 production authority and require
   zero unexplained mismatches over fixtures and the defined observation window.
5. **Switch authority in the isolated V3 runtime:** one reviewed routing flag
   changes V3 candidate commands to the V3 repository. In the same PR, legacy
   workflow fields become compatibility projections written from committed
   candidate events, not a second decision engine. This machinery is not enabled
   for production until V3-10.
6. **Contract later:** remove obsolete workflow decision branches only after all
   CLI, cron, console, recovery, and reporting consumers use the new service and
   rollback evidence has expired. Historical tables and events are retained.

There is no open-ended semantic dual write. In pre-cutover rehearsal, recorded V2
state is the reference and V3 is an isolated shadow; after the isolated V3 switch,
V3 is truth only inside that isolated runtime and legacy fields are one-way
compatibility projections. Production V2 remains sole authority until V3-10.

### 6.3 Backup and rollback

- Run a WAL-consistent backup and restore drill before the V3-10 production
  import/authority switch. No pre-V3-10 phase expands the live V2 schema.
- Backup acceptance (L-014) requires an online-consistent backup (never a
  mid-write file copy), a recorded manifest with content hashes, independent
  verification of a second copy, a scratch restore plus `quick_check`,
  and reference-safe retention — backups are manifest-referenced evidence,
  never an authority that can shadow live truth.
- Run migration/backfill against a copied fixture or a DB selected through
  `AUTO_POLYMARKET_DB_PATH`; never relocate `data/` to isolate a test.
- A pre-switch rollback is a code rollback because new tables are additive.
- A post-switch rollback uses a compatibility build that reads the V3 tables and
  maintains the old CLI/API shapes. It never deletes V3 rows or runs a destructive
  down migration.
- If a transition is remotely ambiguous, rollback cannot clear the account trust
  gate. Normal reconciliation and explicit operator resolution remain required.

## 7. Compatibility layer

Compatibility is explicit and time-bounded:

- `DailyOperationsService` keeps its public methods while delegating to the new
  application services one command at a time.
- Existing CLI command names, required flags, JSON top-level envelopes,
  `required_action` values, and process exit semantics remain stable until a
  versioned CLI contract is announced.
- Current run-directory names, research staging/authoritative paths, manifest
  schemas, hashes, and strategy-plan artifacts remain readable and writable.
- Existing `/api/meta`, `/api/overview`, `/api/performance`,
  `/api/diagnostics`, workflow, and order-timeline GET endpoints remain available
  during the console migration.
- Existing OpenClaw cron prompts may invoke the compatibility CLI, but new
  branching/retry logic cannot be added to prompts after the deterministic
  Python equivalent exists.
- Existing strategy definitions, payload snapshots, approval fingerprints,
  order idempotency keys, risk limits, and settlement records are not rewritten.

Every compatibility adapter has an owner, metrics, and a deletion PR. It cannot
contain independent business rules; it translates shapes and delegates.

## 8. Web Console plan

The existing console is retained. Its current safety posture—loopback-only,
SQLite read-only connection, GET-only routes, no credential loading, and no
mutation controls—remains until command authorization is separately delivered.

The views evolve in this order:

1. overview/system status using Product Control API read models;
2. candidate board and candidate explanation/event timeline;
3. jobs/scheduler with attempts, leases, deadlines, and error scope;
4. agent activity with requested/effective model and validation provenance;
5. trading/execution with existing exact approval and reconciliation evidence;
6. performance/review with cash P&L kept distinct from decision evaluation;
7. operations commands, only after risk classification, authentication,
   authorization, CSRF/origin protection, idempotency, and command audit exist.

All UI work follows `DESIGN.md`: warm-cream surfaces, the single `#e60023`
accent only where permitted, documented semantic colors, 16/32/pill radii, no
decorative shadows or external assets, documented type hierarchy, keyboard
focus, and accessible status text. JavaScript renders API decisions; it does not
derive candidate state or action eligibility.

## 9. PR sequence

Every PR below is based on and targets `v3`. #143 is the architecture umbrella,
not an implementation PR. The default Codex task unit is exactly one phase PR.
If a phase still crosses more than one authority boundary or cannot be reviewed
and reverted independently, split it into sequential sub-PRs without pulling
later-phase scope forward.

Numbering note (2026-09-18): the #143 umbrella body still narrates an older
V3-4/V3-5 sequence. Repository history is authoritative: V3-04A–C are
completed and unchanged Product Control phases, and V3-04V is an interposed
visible-vertical/convergence bridge — not a Product Control phase — before
V3-05; the remaining Product Control work is deferred behind it (section
4.2). No completed phase is renumbered or reinterpreted.

| PR | Scope | Dependency and exit gate |
|---|---|---|
| V3-00 | Architecture foundation and characterization: ADRs, module/dependency map, typed contract drafts, current-behavior characterization tests, compatibility/migration/rollback plan, and SSOT boundaries | No schema authority, cron, research output, risk, or execution change. Architecture review is the gate for V3-01. |
| V3-01 | Candidate-scoped domain truth: aggregate/lifecycle, candidate `required_action`, workflow occurrence projection, legacy V2 reads, and #130/#132 fixtures | Do not rewrite scheduler or add Prefect. Execution semantics remain equivalent. Shadow/backfill/authority-switch machinery may be sequential sub-PRs but runs only in isolated V3 stores; production routing remains V2 until V3-10. |
| V3-02 | Durable DomainJob and error taxonomy: claim, lease, deadline, idempotency, `ErrorClass`/`ErrorScope`, and Base/T-2/recovery/eval adapters | Generic jobs must not absorb order submission or remote-ambiguity semantics. No execution-authority change. |
| V3-03 | Agent Gateway and `OpenClawBackend`: `AgentBackend`, typed `AgentTask`/`AgentResult`, requested/effective model, fallback, provenance, validation, staging, and deterministic promotion | Production-compatible OpenClaw backend first. No PydanticAI production path and no agent scheduler/domain authority. |
| V3-03C2a | Durable Agent acceptance receipt and replay fencing | Split from filesystem promotion: only a proven `AgentGateway` success can enter the isolated V3 SQLite receipt ledger; complete semantics are canonical and replay/conflict fenced. No filesystem publication or domain/trading authority. See `v3-03c2a-agent-acceptance-plan.md`. |
| V3-03C2b | Prepared intent, immutable filesystem publication and crash recovery | Must consume only a C2a receipt and close the SQLite/filesystem crash windows without overwrite, repair, guessing, or false success. Separate reviewed PR. |
| V3-04A | Product Control read boundary: one typed transport-neutral read-only in-process application contract — injected `ProductControlReadPort` snapshot plus deterministic `ProductControlReadFacade` for candidate/job/accepted-agent-activity list/get reads with typed cursors and fail-closed failures | Split from V3-04: no store/repository adapter (the real V3-store snapshot adapter is separately reviewable 04B), no commands, authorization, idempotency or audit plane, and no HTTP/Web UI/CLI/OpenClaw change. |
| V3-04B | Real read-only Product Control V3-store snapshot adapter implementing the 04A port with one atomic cross-resource SQLite snapshot, deterministic snapshot ids, and bounded in-process exact-replay cache | Explicit already-validated isolated CandidateStore only; strict all-row/domain reconstruction and corrupt/unavailable/snapshot-unavailable mapping; no schema migration, durable snapshot authority, transport, production composition, mutation, policy, or V2 behavior. |
| V3-04C | Product Control candidate explanation read: the additive `explain_candidate` query over the same 04A contract and 04B snapshot — typed timeline evidence derived in the existing one-transaction capture plus strict origin/timeline/safe-event read models with bounded event pagination | Contract version stays 1 and every existing 04A/04B request, response, ordering, cursor, and snapshot identity semantic is unchanged; complete strictly validated history before any page is sliced, safe event projection omits idempotency key/actor/evidence refs/row id, present-candidate-without-complete-timeline is corruption, and no action/transition policy is duplicated. No schema/migration, repository/domain, durable snapshot, transport, production composition, or V2 change. |
| V3-04 | Product Control API: one typed northbound boundary for OpenClaw Console and Web Console, command risk classes, authorization, idempotency, and audit | UI/LLM cannot bypass Kernel authority. Start read-only; privileged commands remain behind existing gates. Horizontal remainder (`system_status`, `get_runtime_health`, `list_failures`, `get_performance`, `get_daily_report`, northbound transports, command families) is deferred behind V3-04V; completed 04A–C stay valid and unchanged. |
| V3-04V | Interposed visible-vertical/convergence bridge (not a Product Control phase): deterministic daily-review-sidecar mechanics in the isolated V3 runtime — durable prepare/spawn/collect/finalize continuation over one or more DomainJobs plus durable checkpoint/evidence state (never `sessions_yield`/in-memory wakeup; one-vs-multiple-job decomposition decided by the V3-04V contract/ADR), independent out-of-band completeness reconciliation/audit, final delivery manifest/digest gate at the actual publish boundary, and centrally owned backend routing/fallback policy call sites cannot override | Precedes V3-05. Isolated only: no production authority, no production cron registration/replacement/disable/retire, no trading or T-2 effect; runs against recorded inputs/fixtures and writes only to the isolated V3 data root. Sub-slices V3-04V1… allowed, one authority boundary each. Deferred horizontal Product Control reads wait behind it (section 4.2). |
| V3-05 | Isolated Prefect POC for `daily-review-sidecar` only | May be developed independently of #142 production convergence; it schedules the V3-04V mechanics and never owns or redefines them. Prove schedule, retry, timeout, crash/restart, history, observability, separate runtime store, and failure isolation. POC can be removed without changing Kernel design; production takeover remains gated. |
| V3-06 | Web Console V3 read models and UI: candidate, job, agent, runtime, risk/execution, review/eval/performance views | Preserve existing console and `DESIGN.md`. Prefer read-only; any safe operation uses V3-04 and a separate authorization review. |
| V3-07 | Historical scheduler/runtime rehearsal evidence only: Prefect isolation, scheduler behavior, and time-window fixtures from V3-07A–O | These merged records do not prove production migration, a real Agent transport, or production readiness. Preserve their names and numbering. Any future scheduler migration stays isolated and separately gated; V3-10 is the only production authority switch. |
| V3-08 | Deferred optional runtime comparison, if RT-00 and a separate owner decision justify it: OpenClaw baseline, then OpenCode → Pi → Codex → PydanticAI only if needed | No fixed duration, sample, external model call, or runtime installation is authorized by this plan. Each experiment has its own cost/permission approval and may stop early. It is not a predecessor or hard gate for V3-09A or V3-10. The merged V3-08A (#648) remains a local opt-in synthetic fixture only. |
| V3-09A | Decision evidence capture and deterministic replay (L-014): decision-time inputs captured at each consumption point (repo/code-revision identity plus config/prompt/schema/model/fallback/session/market/feature/retrieval/raw-producer/validated-output/strategy/gate-risk-sizing bytes and hashes, as applicable), write-once/content-addressed evidence with conflict poisoning and exact lineage, hindsight exclusion, and verifier-derived readiness (FULL/PARTIAL/NON_REPLAYABLE; exact V3 enum/type names are this slice's deliverable) | Current next architecture phase. Later than V3-04V, not part of it. No current V2 path, cron, Feishu delivery, or pipeline glue becomes V3 authority; V2 #236 PR-A work is semantic precedent/fixtures only. Isolated evidence stores only; no production routing, research regime, strategy, risk, approval, or execution change. The #650 synthetic acceptance contract is a separate small semantic candidate and neither replaces nor gates L-014 write-once persistence. |
| V3-09B | Replay-backed evaluation, data continuity, and backup acceptance (L-014/L-015): replay-invariant evaluation and baseline advancement only after independently verified GREEN, decision-evidence continuity tiers, online-consistent backup with manifest/hash, independent second-copy verification, scratch restore plus `quick_check`, and reference-safe retention | Depends on V3-09A. Cutover-hardening preparation only: does not switch production cron, DB authority, or live execution, and does not change the research regime or any gate semantics. |
| V3-09 | Production hardening and cutover preparation: physical isolation, backup/restore and DB migration rehearsals, failure injection, unavailable-runtime fail-closed behavior, paper shadow, console consistency, and rollback runbook | Preparation only. It does not switch production cron, DB authority, or live execution. Backup/restore rehearsals absorb the V3-09A/V3-09B acceptance evidence. |
| V3-10 | Explicit production cutover | Separate formal Go/No-Go after all required evidence and observation. Freeze V2 baseline, back up state, explicitly migrate runtime, and preserve the `master`/V2 rollback path. Never automatic; no runtime benchmark or Harness² result is an implicit prerequisite or substitute for this gate. |

PR numbers are sequencing gates, not permission to merge concurrently. A phase
may use suffixes such as V3-01A/01B/01C when needed, but each sub-PR still changes at
most one core authority boundary. A PR that mixes schema migration, scheduler
migration, agent backend, and UI is invalid by construction. Temporary adapter
duplication is preferable to a big-bang DRY rewrite when it improves review and
rollback.

### 9.2 Current progress and next work

- Candidate, DomainJob, and AgentGateway isolation foundations are present on
  `v3`; they are isolated architecture/API evidence, not production authority.
- V3-07 contributes Prefect/scheduler and time-window evidence only. The merged
  [V3-08A fixture PR #648](https://github.com/longerian/auto-polymarket-trader/pull/648)
  is an opt-in local synthetic fixture; it is not a production transport, a
  measured model benefit, or completion of V3-08.
- [V3-09A1 PR #649](https://github.com/longerian/auto-polymarket-trader/pull/649)
  merged as `6422ee4be285075d04fc0f0f9374811f8cf85937` (merge
  `581055d23f3b107801f7446e6411f212ce504da5`). It adds synthetic evidence
  envelope binding only. The recorded 1,399 local tests and all three Linux
  checks in run `47592724335` passed on that head; this does not complete
  L-014 or V3-09A.
- Candidate/Job/Gateway foundations do not yet deliver L-014 persistence,
  deterministic replay, or verifier-derived readiness; L-015 operational /
  semantic outcome enforcement and the real transport are also outstanding.
  Formal production Go/No-Go has not occurred; production authority remains V2.
- Current next work is V3-09A/L-014 and a separate RT-00 feasibility assessment.
  They are architecture-decoupled. Runtime comparison and Harness² remain
  optional, separately approved work and are not hard prerequisites for either
  V3-09A or V3-10.

### 9.1 Codex execution protocol

Before starting any V3 phase, Codex must:

1. read the latest #143 body and owner amendments;
2. synchronize the latest reviewed `v3` and verify the work branch base;
3. verify the phase predecessor and V3 Development Gate; no phase before V3-10
   may take over production cron, database authority, or live execution.
   Pre-cutover observation consumes only immutable read-only exports/snapshots,
   writes evidence only to isolated V3/test storage, and cannot register,
   replace, disable, or retire V2 cron. V3-10 verifies the complete Production
   Cutover Gate and performs the only production switch;
4. submit a phase-level implementation plan naming touched modules, tests,
   migration impact, compatibility behavior, observation, and rollback;
5. implement only that phase and stop after its PR is ready.

Every V3 PR body must state `Behavior change: yes/no`. “Yes” is allowed only for
the architecture behavior explicitly approved for that phase; it never permits
strategy, predictor, research regime, calibration, lambda, sizing, risk,
approval, or live-execution changes. Each PR requires unit plus
characterization/regression coverage and an exact-head full-suite result.

## 10. Test strategy

### 10.1 Test layers

1. **Domain unit tests:** every legal and illegal candidate transition, terminal
   state, error class/scope, and version conflict.
2. **Property/state-machine tests:** arbitrary duplicate delivery, reordering,
   retry, lease expiry, and restart sequences never cause state regression,
   sibling interference, duplicate execution, or approval reuse.
3. **Migration golden tests:** empty DB, each historical schema version, realistic
   copied/anonymized row shapes, interrupted backfill, rerun, newer-schema reject,
   and ambiguous lineage quarantine.
4. **Compatibility contract tests:** frozen CLI JSON, artifacts, dashboard JSON,
   prompts' expected command envelopes, and strategy/approval fingerprints.
5. **Repository concurrency tests:** two claimers, lost leases, stale claim tokens,
   database lock, worker crash before/after commit, and idempotent replay.
6. **Agent contract tests:** timeout, invalid JSON/schema, partial artifact,
   unauthorized path, requested/effective model mismatch, quota/auth failure,
   fallback provenance, and duplicate callback.
7. **Runtime adapter tests:** Prefect restart, task replay, timeout and duplicate
   invocation with SQLite truth unchanged; no real credentials or live database.
   The V3-04V sidecar mechanics — durable continuation, out-of-band
   reconciliation, delivery gate, routing/fallback policy — are proven
   deterministically before and independently of the Prefect POC.
8. **Web tests:** read-model snapshots, route/method safety, content-security
   headers, keyboard/focus/accessibility, stale/unavailable evidence, and no
   client-side business-rule derivation.
9. **Execution safety tests:** pre-submit rejection, remote unknown,
   remote-confirmed/local-failed, auto halt reconciliation, exact approval
   invalidation, minimum size, stale price, geography, balance, allowance, daily
   caps, and idempotency.
10. **Agent evals:** for any prompt/agent change, run targeted unit tests and
    `python scripts/run_agent_evals.py trace --cases evals/datasets/smoke.json --traces evals/fixtures/smoke_traces.json`.
    Fixture smoke proves harness wiring only; production trajectory evidence is
    collected separately and never blocks the T-2 critical path.
11. **Canary/observation:** shadow reads first, then one flow at a time; compare
    candidate state, next action, artifacts, delivery, scheduling, and execution
    gates before increasing scope.

All tests use `tmp_path` or `AUTO_POLYMARKET_DB_PATH`. Subprocesses inherit the
override. Tests fail immediately if the resolved path is the live DB, including
through canonical aliases or symlinks. Prefect tests use an independent ephemeral
store and fake workers/providers.

### 10.2 Historical incident acceptance matrix

| Incident family | Required regression proof |
|---|---|
| #142 | Sidecar/eval failure cannot suppress or delay the one authoritative daily report; delivery verification is deterministic. |
| #130/#132 | Candidate terminal no-trade is never reclaimed and stale workflow rows cannot reintroduce approval. |
| #131 | More eligible T-2 candidates than worker lanes are served fairly before cutoff or receive truthful capacity outcomes. |
| #120/#121 | Historical errors do not request current retry; sanctioned producers can recover old incomplete artifacts without relaxing validation. |
| #96/#99/#108/#112 | Delegation is deterministic, writes staging only, validates the complete schema, and proves effective provider/model/fallback. |
| #92/#94 | Paper orders never reconcile as live remote orders; deterministic rejection never opens the global halt. |
| #127 | Side-effect-aware execution outcomes, claim-token fencing, and account trust halt/unhalt remain exact. |
| #119 | No test or dev path can touch, relocate, or replace the live database. |
| #54/#55 | Bounded T-24 batches and fixed durable T-2 dispatch survive timeout/restart without dynamic one-shot jobs. |
| #142/#226 (async continuation) | Sidecar prepare/spawn/collect/finalize continuation is durable (DomainJob/runtime-owned over one or more jobs plus checkpoint/evidence state, never `sessions_yield` or in-memory wakeup); process exit or session loss resumes from durable state or fails closed. |
| #142/#226 (zero-spawn/non-finalize) | A run that spawned nothing or never finalized cannot report success: the out-of-band deterministic reconciler reconstructs completeness from durable evidence and the run degrades/fails closed (L-001/L-015). |
| #233/#247 (operational-complete, semantic-degraded) | Operational completion (exit 0 / job completed) is never semantic GREEN: stale or missing machine-readable outcome evidence resolves to unknown and fails closed (L-015). |
| #233/#247 (stale/missing outcome, source-set shrink) | Outcome verification checks the expected source/provider/candidate coverage; a shrunk or stale expected set cannot requalify as coverage, and the outcome is reported as degraded/partial truthfully. |
| #236 (frozen replay bytes/readiness/tamper/restore) | Decision evidence is frozen at consumption; readiness is verifier-derived; hash/tamper divergence poisons the evidence; restore plus `quick_check` proves the backup before acceptance (L-014). |
| #238 (fallback bypass) | Call-site parameters cannot bypass the approved backend routing/fallback policy; an out-of-policy fallback is a fail-closed violation, never a success. |
| #255/#260 (out-of-band completeness/delivery gate) | Delivery authorization covers every path at the actual publish boundary through the manifest/digest gate; partial-path verification authorizes nothing. |
| #223 (season rollover) | Season/competition/provider scope is decision-time/config-time provenance, deterministically derived or explicitly supplied with rollover boundary tests — never a stale literal default (L-003). |

### 10.3 Merge and rollout gates

Each implementation PR requires:

- targeted tests and full-suite result on the exact head;
- schema/contract diff reviewed explicitly;
- production-behavior comparison or a reason it is structurally impossible to
  affect production;
- migration backup/restore evidence when schema changes;
- compatibility snapshot results;
- failure-injection result appropriate to the changed boundary;
- rollback instructions and an owner;
- no unexplained P0/P1 diagnostics.

Runtime-changing PRs additionally require an observation plan with a fixed
duration/sample requirement. T-2 and execution changes require explicit operator
approval and fail closed when evidence is incomplete.

## 11. ADRs required before implementation

V3-0 should record the following decisions before their dependent PR begins:

1. Candidate identity and legacy lineage import.
2. Event log plus current projection versus current-row-only persistence.
   Recommended: immutable transition events plus transactional current projection,
   not full generic event sourcing.
3. DurableJob relationship to `automation_runs` and `network_retries`.
   Recommended: shadow/import first, then one-way compatibility projections.
4. Product Control API transport and versioning. Recommended: in-process typed
   facade first; HTTP only as a console adapter.
5. Northbound operator and southbound agent permission model.
6. Prefect deployment/storage topology and production isolation.
7. Read-model versioning and Web Console compatibility lifetime.
8. Command authentication/threat model before any console mutation.
9. Decision evidence capture and replay topology (L-014): what identity and
   which exact bytes-plus-hashes are captured at each consumption point, the
   write-once/content-addressed evidence store with conflict poisoning and
   exact lineage binding, the hindsight-exclusion boundary, and the
   verifier-derived FULL/PARTIAL/NON_REPLAYABLE readiness classification
   with its exact V3 enum/type names. Recommended: treat #236 PR-A as
   semantic precedent and a fixture source — not vocabulary authority — and
   implement V3-owned V3-09A/V3-09B slices.
10. Operational versus semantic outcome duality (L-015): the public typed
    outcome vocabulary (success/degraded/partial/no-op/unknown — exact names
    are this ADR's deliverable) and the dual-dimension Product Control
    status/runtime/failure read models.
11. Daily-review-sidecar deterministic mechanics ownership (V3-04V): the
    DomainJob continuation model, the out-of-band completeness reconciler,
    the delivery manifest/digest gate, and the non-overridable
    routing/fallback policy as the pre-Prefect vertical.

## 12. Completion criteria

V3 is architecture-stable only when:

- candidate truth is candidate-scoped and no shared workflow field controls a
  sibling candidate;
- all scheduled work has typed job, attempt, lease, deadline, and error evidence;
- prompts contain cognition contracts rather than workflow programs;
- Prefect can be unavailable or replay a task without corrupting business truth;
- both OpenClaw console and Web Console use the same typed application service;
- OpenClawBackend can be replaced in shadow without changing orchestration;
- CLI/artifact/dashboard compatibility is either preserved or deliberately
  versioned and migrated;
- the historical incident matrix, chaos suite, full tests, evals, migration
  restore drill, and production canaries are green;
- live execution, approval, strategy, risk, and 90-minute market behavior are
  demonstrably unchanged;
- no operational completion — process exit 0 or Prefect `COMPLETED` — is ever
  reported as semantic GREEN without machine-readable, independently verified
  outcome evidence and expected source/provider/candidate coverage, and
  baselines advance only after independently verified GREEN (L-015);
- decision-time evidence is captured at the consumption point, replay
  readiness is verifier-derived with hindsight physically excluded, and
  evidence is write-once/content-addressed with conflict poisoning (L-014);
- delivery is authorized only through the final publish-boundary
  manifest/digest gate covering every path (L-001 amendment); and
- obsolete compatibility writers and prompt control flow are removed only after
  their consumers and rollback windows are exhausted.

Until all of these are true, `v3` is the V3 integration line, not a
replacement production line.
