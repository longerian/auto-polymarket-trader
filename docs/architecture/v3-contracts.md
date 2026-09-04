# V3 contracts

Status: V3 implementation contract. The Candidate portion is executable in
`trader/domain/`; persistence, projections, and runtime routing remain pending
and isolated from production.

These shapes define boundary ownership. Field names and serialization versions
are finalized in their implementation phase. They do not authorize schema or
runtime changes in V3-00.

## Candidate

```text
Candidate
  candidate_id: opaque stable id
  workflow_id: legacy occurrence lineage
  candidate_key: legacy per-run key
  market_id / event_id
  state: CandidateState
  terminal_reason: optional typed reason
  version: monotonic integer
  strategy_id: optional
  approval_fingerprint: optional
  created_at / updated_at
```

Legacy import identity defaults to `(workflow_id, candidate_key)` and assigns a
new opaque `candidate_id`. Market ID cannot be the aggregate key because one
market may have multiple immutable lineages; strategy ID is unavailable for
normal no-trade candidates.

Candidate transitions use expected-version optimistic concurrency inside a
SQLite transaction. Each transition records an immutable event schema version,
idempotency key, input fingerprint, evidence/artifact hashes, originating
job/attempt, prior/result state, and safe error metadata. Same key/same semantic
input is replay-safe; same key/different input is a conflict.

The main lifecycle is the one approved in #143:

```text
DISCOVERED → T24_RESEARCH_PENDING → T24_RESEARCH_VALID → T24_FINALIZED
→ T2_SCHEDULED → T2_RESEARCH_PENDING → T2_FINALIZED
→ NO_TRADE | TRADE_ELIGIBLE → EXECUTION_PENDING
→ EXECUTED | REJECTED | REMOTE_UNKNOWN → SETTLED → REVIEWED
```

Terminal capital outcomes may still acquire settlement/review evidence. They do
not become trade-eligible again without a new immutable lineage and approved
transition contract.

The executable transition table also makes the fail-closed branches explicit:

- any research/finalization state may become `NO_TRADE` with a typed reason;
  `TRADE_ELIGIBLE` may also fail closed to `NO_TRADE` when the immutable
  candidate becomes invalid before submission (for example stale price,
  failed preflight, or invalidated approval), and then only `REVIEWED`;
- `TRADE_ELIGIBLE` requires an immutable strategy ID;
- `EXECUTION_PENDING` requires the strategy ID and exact approval fingerprint;
- `REJECTED` can only advance to `REVIEWED`;
- `REMOTE_UNKNOWN` cannot return to `EXECUTION_PENDING`; reconciliation may
  resolve it to `EXECUTED` or `REJECTED`, without a second submission;
- `EXECUTED` advances through `SETTLED` to `REVIEWED`.

The V3-01A implementation is a pure domain package. It is not imported by the
V2 CLI, storage, automation, risk, approval, or execution paths. Repository
compare-and-swap and idempotent replay are introduced in the isolated V3 store
phase; production authority remains V2 until V3-10.

## DomainJob

```text
DomainJob
  job_id / job_type
  subject_type / subject_id
  scheduled_at / deadline_at
  status: scheduled | claimed | running | completed | failed | expired
  attempt_count / max_attempts
  lease_owner / claim_token / lease_until
  idempotency_key
  input_ref / input_hash
  output_ref / output_hash
  error_class / error_scope
  runtime_ref
  created_at / started_at / completed_at
```

The domain repository owns claim fencing, deadline semantics and terminality.
Prefect may invoke a safe attempt, but its retry/run state is operational
evidence only. Order submission is not a generic DomainJob.

## Error classification

```text
ErrorClass = TRANSIENT | DETERMINISTIC | INVALID_OUTPUT |
             DEADLINE_EXPIRED | REMOTE_STATE_UNKNOWN |
             AUTH | QUOTA | INTERNAL_INVARIANT

ErrorScope = TASK | CANDIDATE | OCCURRENCE | PROVIDER | SYSTEM
```

Classification considers side-effect certainty and recovery ownership. Only
appropriate system/remote-ambiguity evidence may open the account trust halt.
Historical `last_error` text is never a current retry signal.

## AgentTask and AgentResult

```text
AgentTask
  task_id / task_type / subject_id
  requested_model_or_capability
  immutable input_refs + hashes
  decision_cutoff / deadline
  tool_policy
  output_schema_name / version / hash
  expected provenance

AgentResult
  task_id / status
  effective_provider / effective_model
  fallback layer + reason
  typed output / artifact refs + hashes
  provenance
  usage / latency
  validation status + safe errors
```

Backends cannot write authoritative artifacts, mutate domain state, schedule
work, or decide retry/terminality. The kernel validates and promotes results.

## Product Control API

Queries include system status, candidate list/detail/explanation, jobs, runtime
health, recent failures, performance and daily reports. Commands include bounded
pause/resume/retry/refresh/acknowledgement and, only behind existing strongest
gates, policy or exact live approval actions.

Every command carries actor, transport, request/idempotency key, risk class,
target and expected version, authorization/confirmation evidence, and audit
metadata. Risk classes are:

```text
READ_ONLY < OPERATIONAL < TRADING_POLICY < LIVE_CAPITAL
```

Natural-language intent or a browser button never bypasses the application's
authorization, approval snapshot, risk, preflight, or execution checks.

## Compatibility projection

Existing CLI command names/JSON envelopes, run artifacts, dashboard GET routes,
strategy snapshots, approval fingerprints and order idempotency keys remain
stable during migration. Before an authority switch, V3 projections are
read-only comparisons. After a switch, legacy workflow fields are derived
one-way from V3 truth and contain no independent decision logic.

## Data continuity tiers

V3 is not required to reproduce every V2 workflow, session, or runtime row.
Financial and audit facts—orders, fills, remote IDs, settlements,
reconciliations, immutable strategy snapshots, historical approvals, audit
events, diagnostics, and remote-ambiguity evidence—must be migrated or remain
permanently queryable in a read-only V2 archive.

Candidate, workflow, automation, research, performance, and eval lineage is
imported when its identity and evidence can be proven. Ambiguous imports become
`legacy_unresolved` and can never imply `TRADE_ELIGIBLE`. Prefect history,
unexecuted temporary jobs/leases/retries, Agent sessions/cache, and rebuildable
UI projections may restart at cutover.

A fresh V3 store never means deleting, moving, renaming, or overwriting the V2
live database. The V2 database remains a read-only historical source and the V3
cutover records an explicit timestamp and import manifest.
