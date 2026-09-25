# V3-04V1 daily-review sidecar durable occurrence/checkpoint foundation

Status: **Merged in PR #327; Codex independent review PASS; all required CI green**

Merge record (2026-09-24): PR #327 merged to `v3` at
`204bddd20941524bd21283e490be6e902c92b30c` from exact reviewed head
`a5344987f1faca1006ed91b26ce3bb952e351eb9`. The required self-hosted
`v3-characterization`, `focused-tests`, and `full-suite` checks all passed in
run `36009256695`.

Codex review record (2026-09-24): the first implementation at `bd1d3f8`
was rejected on four blocking findings: pair-scoped replay lacked an
occurrence binding, new append did not revalidate the stored parent
fingerprint, a running final authorized attempt was incorrectly fenced, and
the domain types did not enforce the frozen exact-class contract. Claude Code
implemented the requested corrections in `8d30ca8`. Codex then reviewed the
exact diff and independently reproduced the focused sidecar suite on Windows
and Linux (72 passed on each), packaging/error-taxonomy boundaries (71
passed), the complete V3 selection (3639 passed, 10 skipped), Linux
characterization (15 passed), Linux focused CI selection (468 passed), Ruff,
and the fixture-only Agent smoke harness (5/5). No production database,
provider, remote write, or trading path was used.

Amendment R1 (2026-09-24, after independent review of the first
implementation): three clauses were internally inconsistent with the
schema/replay contract this document itself freezes and are corrected
here. (a) `SidecarCheckpointCommand` now carries an exact bounded
nonblank `occurrence_id` — the schema and §6 promise replay uniqueness
by `(occurrence_id, idempotency_key)`, which a command lacking the
occurrence binding could never resolve; every append/replay decision
is scoped inside that occurrence and the identifier participates in
the semantic fingerprint. (b) A new append strictly revalidates the
stored registration fingerprint against the current immutable parent
projection (typed corruption, never a coexisting wrong fingerprint).
(c) "Exhausted attempts" in §11 fences attempt *consumption*
(claim/reclaim), not a parent already `RUNNING` on its final
authorized attempt: `attempt_count == max_attempts` while running
remains valid checkpoint authority.

Date: 2026-09-24

Baseline: `c0fcdb9c28a0d722de12ff5e5d5fd6acf86142b0` (PR #326)

Branch: `codex/v3-04v1-daily-review-sidecar-foundation`; one PR targeting
**v3 only**

Umbrella: issues [#143](https://github.com/longerian/auto-polymarket-trader/issues/143)
and [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)

Incident fixtures: #142, #226, #238, #255, #260, and #322

## 1. Decision and owned authority boundary

V3-04V1 owns exactly one new authority boundary: an already persisted,
occurrence-scoped V3 `DomainJob` may be registered once as a
`daily_review.sidecar` occurrence, and that occurrence may append a strict,
hash-bound checkpoint chain for the four deterministic boundaries:

```text
prepare intent -> prepare completed
spawn intent   -> spawn completed
collect intent -> collect completed
finalize intent -> finalize completed
```

The parent `DomainJob` remains the sole owner of operational scheduling,
deadline, attempt, lease, reclaim, and terminal status. The new append-only
ledger owns only durable sidecar phase intent/completion facts and their opaque
evidence bindings. Neither replaces the other.

Behavior change: **yes** — additive isolated V3 domain and persistence
capability. Production behavior change: **no**. V2 remains production
authority until V3-10.

This slice does not execute any phase. It does not call an Agent backend,
reconcile completeness, authorize delivery, select routing/fallback, schedule a
runtime, or expose Product Control. Those are later V3-04V sub-slices.

## 2. One parent DomainJob, not four phase jobs

The frozen decomposition is **one occurrence-scoped parent `DomainJob` plus an
append-only checkpoint/evidence ledger**.

The parent job must have:

- `job_type == "daily_review.sidecar"`;
- `subject_type == JobSubjectType.OCCURRENCE`;
- `subject_id` equal to the sidecar `occurrence_id`;
- the ordinary V3 `DomainJob` input ref/hash, deadline, bounded attempts, lease,
  reclaim, transition-event, replay, and corruption rules unchanged.

This choice is required by the contracts that exist at the baseline:

1. `DomainJob` already provides one durable occurrence owner, a hard deadline,
   bounded attempts, lease renewal/reclaim, exact transition replay, and an
   immutable event chain.
2. The four sidecar phases are continuation checkpoints inside one occurrence;
   they do not have independent scheduling/deadline policy in this slice.
3. Four jobs would require a new parent/child dependency aggregate, atomic DAG
   release, sibling terminality, and cross-job completion policy. None exists in
   V3-02, and inventing it here would cross a second authority boundary.
4. Cognitive child calls already have their own `AgentTask`, acceptance receipt,
   and immutable-publication evidence boundaries. A phase job per call would
   duplicate rather than clarify that authority.

The tradeoff is explicit: one long-lived job may span asynchronous waiting and
therefore relies on the existing lease renew/reclaim protocol. The checkpoint
chain survives requeue/reclaim and tells the replacement owner exactly which
phase boundary is durable. If later evidence proves independently scheduled
phase work is required, that is a new ADR and migration; V3-04V1 does not
pre-authorize it.

## 3. Allowed implementation surface

- a pure sidecar occurrence/checkpoint contract module under `trader/jobs/`;
- a canonical sidecar checkpoint codec/value module and a private repository
  under `trader/persistence/`;
- additive `CandidateStore.sidecar_repository()` construction from the same
  already validated isolated V3 connection;
- additive typed, fixed-text persistence/domain failures and public immutable
  handoff values;
- isolated V3 schema generation 9 and a genuine frozen v8 schema fixture;
- incident fixtures, focused hermetic tests, and updates to V3 architecture
  documents that record the delivered boundary.

Only the standard library and existing isolated V3 jobs/persistence contracts
may be used. Necessary mechanical current-schema expectation updates in existing
V3 tests are allowed; their prior phase semantics must remain unchanged.

## 4. Explicitly forbidden surface

This PR must not add or change:

- Prefect, another scheduler/runtime, or any runtime adapter;
- a real OpenClaw transport, `AgentGateway.run`, Agent spawning, session polling,
  transcript collection, or model invocation;
- production prompts, cron, OpenClaw configuration, routing configuration, or
  deployed jobs;
- V2 `Storage`, `data/trader.db`, production paths, production imports, or V2
  behavior;
- the completeness reconciler/auditor, delivery manifest/gate/publisher, or
  routing/fallback policy implementation;
- Product Control request/read models, snapshots, CLI, Web, HTTP, or console
  wiring;
- Candidate lifecycle, strategy, research schema/regime, calibration, sizing,
  risk, approval, execution, settlement, or live-capital semantics;
- filesystem artifact creation/promotion, network/subprocess IO, or credentials;
- retry/backoff/fairness/capacity policy or any generic `DomainJob` behavior.

No refactor or cleanup outside the files required by this one boundary is part
of the PR.

## 5. Pure domain contract

The domain module freezes these exact concepts (final Python names may vary only
for normal repository naming consistency; wire/store values may not):

```text
DAILY_REVIEW_SIDECAR_JOB_TYPE = "daily_review.sidecar"
SIDECAR_OCCURRENCE_SCHEMA_VERSION = 1
SIDECAR_CHECKPOINT_SCHEMA_VERSION = 1

SidecarPhase = prepare | spawn | collect | finalize
SidecarCheckpointKind = intent | completed

SidecarEvidenceRef
  ref / sha256

SidecarCheckpointCommand
  occurrence_id               # identity/binding to the registered occurrence
  phase / kind
  idempotency_key
  operation_key
  expected_attempt_count
  occurred_at
  claim_token                 # capability input; never persisted/rendered
  predecessor_checkpoint_id  # null only for prepare intent
  evidence: non-empty ordered tuple[SidecarEvidenceRef]

SidecarCheckpointRecord
  checkpoint_id / schema_version
  occurrence_id / parent_job_id
  sequence (1..8)
  phase / kind
  idempotency_key / operation_key
  semantic_fingerprint
  authorized_attempt_count
  occurred_at / recorded_at
  predecessor_checkpoint_id / predecessor_fingerprint
  evidence

DailyReviewSidecarOccurrence
  occurrence_id
  occurrence_schema_version
  parent_job
  parent_job_fingerprint
  registered_at
  checkpoints: ordered tuple[SidecarCheckpointRecord]
```

Values are frozen/slotted, strict, and non-coercing. Enums require exact enum
members; integers reject bool; times require exact UTC-aware `datetime`; hashes
are lowercase SHA-256; identifiers/refs are bounded nonblank strings; evidence
is an exact tuple with no duplicate or conflicting ref; nested objects require
their exact class. Rejections use fixed secret-safe text and suppress
value-bearing exception chains.

The claim token is an ownership capability only. It is excluded from repr and
every persisted payload/fingerprint/record. No public read value exposes it.

### 5.1 Parent-job fingerprint

Occurrence registration fingerprints every immutable parent-job field:

- complete `JobIdentity`;
- scheduled/deadline/created timestamps;
- `max_attempts`;
- input ref/hash.

Status, current attempt, lease, runtime ref, output/error evidence, started time,
and completed time are intentionally excluded because the job lifecycle changes
them. Every occurrence read strictly validates the full parent job transition
chain and recomputes the immutable fingerprint. A mutated parent projection or
event chain is corruption, never a new occurrence truth.

### 5.2 Fixed checkpoint order and lineage

The only valid sequence is:

| Sequence | Phase | Kind | Predecessor |
|---:|---|---|---|
| 1 | prepare | intent | none |
| 2 | prepare | completed | #1 |
| 3 | spawn | intent | #2 |
| 4 | spawn | completed | #3 |
| 5 | collect | intent | #4 |
| 6 | collect | completed | #5 |
| 7 | finalize | intent | #6 |
| 8 | finalize | completed | #7 |

No skip, reorder, duplicate phase/kind, alternate edge, update, delete, replace,
or repair API exists. Every row after sequence 1 binds the immediately preceding
checkpoint by both id and semantic fingerprint. `completed` carries the same
`operation_key` as its phase's `intent`; a later phase must use a distinct
operation key.

The semantic fingerprint is SHA-256 over a domain-separated, versioned canonical
payload containing occurrence/job identity, sequence, phase/kind, operation key,
authorized attempt, occurred time, predecessor id/fingerprint, and the complete
ordered evidence tuple. It excludes checkpoint id, command idempotency key, and
store-observed `recorded_at`. The opaque deterministic checkpoint id is derived
from a separate domain-separated canonical tuple of occurrence id, command key,
and semantic fingerprint; delimiter concatenation is forbidden.

## 6. Repository contract

The repository is private and constructible only through the validated current
V3 store capability. Its public method set is exactly:

```text
register(parent_job: DomainJob) -> DailyReviewSidecarOccurrence
get(occurrence_id: str) -> DailyReviewSidecarOccurrence | None
get_by_job_id(job_id: str) -> DailyReviewSidecarOccurrence | None
append_checkpoint(command: SidecarCheckpointCommand)
    -> SidecarCheckpointRecord
```

`register` reloads and strictly proves the exact stored parent job and complete
job event chain inside `BEGIN IMMEDIATE`. A new registration requires the
initially reachable scheduled attempt-zero snapshot and the exact sidecar job
type/occurrence subject contract. It inserts one immutable occurrence row.
Exact replay returns the original registration, including `registered_at`;
the same occurrence with another job, the same job with another occurrence, or
any changed immutable parent semantics is a typed conflict.

Every `get` uses one read transaction and strictly decodes:

1. the occurrence registration;
2. the parent job and complete job transition chain;
3. all checkpoint rows in sequence order;
4. every duplicated column, canonical evidence payload, fingerprint, derived id,
   predecessor link, phase order, operation-key rule, and parent attempt bound.

Present-but-invalid data raises typed fixed-text corruption. It never becomes
absence, a shorter prefix, a normalized value, or a repair.

`append_checkpoint` uses one `BEGIN IMMEDIATE` transaction. Before any replay or
write it validates the complete occurrence, parent job chain, and checkpoint
chain. Every decision is resolved strictly inside the occurrence the command's
`occurrence_id` names: an unregistered occurrence is a typed rejection, the
stored registration fingerprint is revalidated against the current immutable
parent projection (a mismatch is typed corruption, never a coexisting wrong
fingerprint), and corruption in an unrelated occurrence can never block a
healthy occurrence's append.

- An existing `(occurrence, idempotency_key)` is exact replay only when every
  incoming semantic field reconstructs the same fingerprint. It returns the
  original record even if the parent later advanced; no current lease is needed
  because replay grants no new write or side effect.
- Same key/different semantics is a typed conflict.
- A new key must be the exact next row in the fixed chain. A different key
  colliding with an existing phase/kind is a conflict even if its payload would
  otherwise match.
- A new write requires the parent job currently `RUNNING`, the command's exact
  current positive attempt count, the exact current claim token, and
  `scheduled_at <= occurred_at < lease_until <= deadline_at`. A stale owner after
  requeue/reclaim cannot append. A parent already `RUNNING` on its final
  authorized attempt (`attempt_count == max_attempts`) remains valid checkpoint
  authority: the attempt budget fences claim/reclaim consumption, never a
  running authorized owner recording durable facts.
- `authorized_attempt_count` may increase across a phase intent/completion when
  a replacement owner proves and completes an earlier durable intent. It can
  never decrease or exceed the parent job's current attempt count.
- The transaction appends exactly one row and returns only after commit. Lock,
  decode, write, or commit failure returns no record; best-effort rollback never
  replaces the primary fixed-text failure.

The repository records facts. It never decides whether to retry, respawn,
recollect, finalize, deliver, fail, requeue, or complete the parent job.

## 7. Why intent and completed are separate

One completed-only row would leave the critical ambiguity “side effect happened,
process died before checkpoint.” The intent/completed pair makes every crash
window explicit while leaving side-effect-specific proof to later slices.

| Window | Durable facts | V3-04V1 result |
|---|---|---|
| Parent job committed, occurrence registration absent | unbound generic job | no sidecar write authority; exact registration retry is safe |
| Before intent commit | prior checkpoint prefix only | no phase side effect is authorized |
| Intent commit uncertain | intent may or may not exist | no success returned; exact key replay/read decides |
| Intent committed, before side effect | durable stable operation key/input evidence | replacement owner resumes from the same intent |
| Side effect happened, before completed row | intent only plus external evidence not yet accepted | ambiguous/incomplete; later reconciler proves it or fails closed; never infer success or silently issue a new operation identity |
| Completed insert before commit | transaction-local row | rollback leaves no completion |
| Completed commit uncertain | row may exist | no success returned; exact replay/read decides |
| Completed committed, before next intent | exact durable prefix | resume at the next fixed boundary |
| Finalize completed, parent still running | semantic checkpoint prefix complete; operational job incomplete | safe; later adapter may complete the parent idempotently |
| Parent operationally completed with missing checkpoints | job status says completed; checkpoint chain is incomplete | never GREEN and never auto-repaired; L-015 keeps the two truths separate |

V3-04V1 does not claim that an intent alone makes a remote call idempotent. Later
spawn/collect adapters must use the persisted `operation_key` and the existing
Agent acceptance/publication identities, then provide proof to the completion
append. If remote state cannot be proven, the occurrence remains incomplete.

## 8. Lease expiry, reclaim, and restart

The existing V3-02 job lifecycle remains unchanged:

1. owner A claims and starts the parent;
2. A appends an intent;
3. A exits or loses its session;
4. after the exact lease boundary, owner B uses the existing `reclaim` edge,
   which rotates the token and increments the attempt;
5. B starts the reclaimed job, reloads the occurrence/checkpoint prefix, and
   either proves the intent's side effect and appends completion or leaves it
   incomplete/fails closed;
6. A's old token and stale attempt cannot append any new row.

Exact replay of a row A already committed remains readable to A or B because it
creates no new fact. A new completion or later checkpoint always requires B's
current ownership. Reclaim exhaustion, hard deadline, corrupted evidence, or an
unprovable ambiguous side effect never advances the chain.

## 9. Schema generation 9

The isolated store advances exactly to:

```text
(9, "daily-review-sidecar-checkpoints-v1")
```

Generation 9 owns only:

1. `daily_review_sidecar_occurrences` — one immutable registration row per
   occurrence and per parent job, with exact schema version, parent immutable
   fingerprint, registered time, primary/unique/FK constraints;
2. `daily_review_sidecar_checkpoints` — the append-only sequence ledger, with
   exact schema version, derived id, command replay key, phase/kind, sequence,
   operation key, fingerprint, authorized attempt, occurrence/recording times,
   predecessor link, and canonical evidence JSON.

Required unique edges are occurrence id, parent job id, checkpoint id,
`(occurrence_id, sequence)`, `(occurrence_id, phase, kind)`, and
`(occurrence_id, idempotency_key)`. Foreign keys bind registration to `jobs` and
checkpoints to registration. CHECK constraints fence exact versions, enums,
positive/exact integers, paired predecessor fields, and lowercase digests;
domain reconstruction remains the final authority.

Fresh initialization creates cumulative v1..v9 schema and ledger atomically. An
exact v8 store upgrades under the existing registered `BEGIN IMMEDIATE`
algorithm with both tables and the v9 ledger row committing together. The
pre-v9 store fixture must be a frozen `tests/fixtures/v3_schema_v8.sql` copied
from baseline `c0fcdb9c`, never current-v9 DDL followed by dropping tables or
deleting ledger rows.

Migration acceptance requires:

- fresh v9 initialize and exact-current no-op reopen;
- genuine frozen v8 -> v9 upgrade preserving representative rows from every
  pre-v9 surface, including a committed C2b publication;
- injected migration failure rolling back both tables and ledger row;
- concurrent exact-v8 opens producing one exact v9 generation;
- v8 ledger plus either/both v9 tables, malformed/gapped/duplicated/unknown
  history, future v10 ledger, and partial v9 shapes all fail closed unchanged;
- an older-binary v8 view rejects a v9 store;
- live V2 path/symlink alias, V2-shaped, mixed-marker, foreign application id,
  and disabled integrity checks remain rejected.

## 10. Incident regression fixtures

Add one test-owned, non-production fixture catalog mapping the historical
failure shapes to exact checkpoint prefixes. It contains no prompt, transcript,
credential, production path, or mutable production artifact.

| Source | Fixture prefix | Required assertion |
|---|---|---|
| #226 / #255 zero spawn | prepare completed; spawn intent; no spawn completion | never a complete occurrence; next durable boundary remains spawn completion |
| #142 spawn then executor exit | spawn completed; collect absent | restart begins at collect intent; no session wakeup assumption |
| #142/#226 collect/finalize missing | collect intent or completed prefix; finalize absent | missing boundary remains visible and cannot be inferred from process status |
| #322 timeout | an incomplete intent plus parent lease expiry/deadline transition | checkpoint prefix survives; stale owner is fenced; no completion fabricated |
| #226/#322 ad-hoc shell failure | prepare intent without completion plus failed/requeued parent evidence | operational failure does not create semantic phase success |

The fixture tests are characterization/regression evidence only. They do not
import V2 implementation, run shell, invoke OpenClaw, or claim production
trajectory proof.

## 11. Acceptance and adversarial matrix

1. Exact sidecar parent registration succeeds once; wrong type/subject,
   unpersisted/non-initial parent, second job for the occurrence, second
   occurrence for the job, and changed immutable semantics fail closed.
2. All eight boundaries append in the one exact order and reconstruct after
   close/reopen. Every prefix from zero through eight records is valid and
   exposes only its actual durable facts.
3. Same key/same semantics returns the original row/timestamp with no second
   insert; same key/different semantics conflicts; a different key cannot alias
   an already occupied phase/kind.
4. Genuine separate-connection races cover registration and append with
   same/different semantics; at most one row wins and no sequence gap appears.
5. Failure injection covers before insert, after insert/before commit, commit
   uncertainty, SQLite lock, and rollback failure. No callable success record is
   returned unless a row committed; exact replay resolves uncertainty.
6. Claim token, attempt, lease and deadline boundaries are exact. Equality at
   lease expiry cannot append under the old owner; reclaim/start with a rotated
   token can resume. Old owner, stale attempt, claimed-not-running parent,
   terminal parent, and at/after deadline fail closed. "Exhausted attempts"
   fences attempt consumption — a parent with no unconsumed attempt left to
   claim can never newly reach running ownership — while a parent already
   running on its final authorized attempt (`attempt_count == max_attempts`)
   can still record its checkpoints; impossible over-budget stored data is
   rejected by strict reconstruction.
7. Reclaim after an intent preserves that exact intent; replacement completion
   may bind it with the newer attempt. Conflicting operation/evidence cannot
   replace it. Unprovable post-effect/pre-completion state stays incomplete.
8. Corrupt every registration/checkpoint column, enum, version, integer,
   timestamp, digest, id/fingerprint, canonical evidence payload, predecessor,
   sequence, attempt, operation key, unique/FK relationship, parent projection,
   and job event chain. Reads reject the entire occurrence without repair,
   truncation, fallback, or leaked value.
9. The #142/#226/#255/#322 fixture prefixes reconstruct exactly and never report
   nonexistent spawn/collect/finalize completion. #238 and #260 remain recorded
   as later routing/completeness/delivery requirements, not accidentally
   implemented here.
10. AST/import/API tests prove no V2/live data, Agent invocation, OpenClaw,
    network/subprocess/filesystem, Prefect/runtime, Product Control expansion,
    prompt/cron/config, Candidate transition, strategy/risk/approval/execution,
    completeness, delivery, or routing authority.
11. Existing Candidate, DomainJob, acceptance/publication, Product Control, and
    characterization contracts remain unchanged apart from mechanical schema-9
    awareness.
12. Run focused new tests; all V3 tests; packaging; Windows-compatible
    characterization; project Agent fixture smoke because this is future Agent
    orchestration foundation; then the full suite. Smoke is fixture harness
    evidence only, never production trajectory proof.
13. Exact PR-head self-hosted checks `v3-characterization`, `focused-tests`, and
    `full-suite` must all be green before merge.

No test may read, move, rename, replace, or mutate `data/` or
`data/trader.db`. All databases and roots are `tmp_path`/explicit isolated test
paths. No real key, token, passphrase, credential, network, or Agent backend is
used.

## 12. Compatibility and rollback

V3-02 `DomainJob`, transition, lease, reclaim, due-selection, and error-taxonomy
contracts remain byte/behavior compatible. V3-03 Agent task/gateway/receipt/
publication contracts and V3-04A-C Product Control contract version 1 remain
unchanged. Product Control does not read the new tables in this slice.

There is no V2 migration, backfill, production observation, or production
composition. Schema 9 is isolated V3-only. Before any later consumer, rollback
is code rollback plus opening a retained v8 snapshot with the prior binary, or
discarding a disposable isolated v9 dev/test store. A prior binary must reject,
not partially open, v9. There is no destructive down migration. Once a later
slice references these rows, rollback retains the v9 store read-only and is
owned by that later slice's ADR.

## 13. Semantic-port accounting

- **#142/#226:** durable checkpoint continuation replaces session yield/wakeup
  assumptions and makes zero-spawn/non-finalize prefixes explicit.
- **#255:** in-band self-check is not treated as authority; V1 persists facts
  required by the later out-of-band reconciler.
- **#260:** spawn-count reconciliation remains V3-04V2 or later; V1 supplies the
  durable occurrence/checkpoint anchor only.
- **#322:** timeout and ad-hoc-shell failures become explicit incomplete prefixes
  plus parent-job operational evidence; no shell execution is ported.
- **#238:** centrally owned routing/fallback remains a later sub-slice. V1 does
  not add a call site that could bypass policy.
- **#181 L-001:** partially consumed for durable continuation and exact replay;
  completeness reconciliation and final delivery remain pending.
- **#181 L-008:** consumed for this slice through hermetic isolated-store tests,
  frozen-v8 migration evidence, concurrency, corruption, and crash injection.
- **#181 L-010:** consumed for current-owner checkpoint append and stale-owner
  fencing; ownership capabilities remain absent from read models.
- **#181 L-012/L-013:** applied to strict corruption-versus-absence behavior and
  complete-chain validation before returning a read value; Product Control is
  not extended.
- **#181 L-015:** partially consumed by preserving separate parent operational
  status and checkpoint facts. This slice deliberately does not freeze the
  future semantic health vocabulary or call any prefix GREEN.

No V2 prompt, cron recipe, shell command, path layout, transcript collector,
delivery implementation, or current dual-judge orchestration code becomes V3
authority.

## 14. Implementation and independent review gate

Codex owns this contract, the authority boundary, acceptance criteria, and final
review decision. When the operator resumes implementation, local Claude Code
implements only this frozen scope and returns a concise summary, changed-file
list, and test conclusions rather than complete files or logs.

Codex then reviews the exact head adversarially. Any finding goes back to Claude
Code for correction. Repeat until Codex records explicit **PASS**. The PR body
must state:

```text
Behavior change: yes (additive isolated V3 capability only)
Production behavior change: no
```

Only after exact-head local evidence and all three required self-hosted checks
are green may Codex update #143/#181, merge the single PR into `v3`, and clean
the feature branch/worktree.
