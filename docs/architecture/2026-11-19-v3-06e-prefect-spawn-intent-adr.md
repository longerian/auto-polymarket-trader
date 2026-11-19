# V3-06E — Prefect spawn-intent vertical slice

- Date: 2026-11-19
- Base: `v3` at `72cb879a8ce4f3c89031206c859c880974b4985a` (PR #538 merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only vertical slice; no production behavior change
- Status: approved scope unchanged; implemented, independent Codex
  review and authorized validation pending

## Decision and boundary

Authorize one test-only Prefect vertical slice that extends the
06A/06B/06C/06D boundary from proof-gated PREPARE completion to the C4A
durable sequence-3 SPAWN `INTENT`, on the existing application services
only. A dedicated fixture Prefect flow
(`daily-review-sidecar-spawn-intent`) calls a single task that invokes
exactly one typed port and nothing else.

Within that one task's process, the complete real predecessor chain and
the issuance run without crossing Prefect parameters, results, or
state: the existing real 06C C3B verifier mints the genuine
prepare-effect proof over the isolated durable reads exactly as in
06C/06D; the exact in-memory minted proof and the ownership/time
capability go directly to the existing real C3C
`SidecarPrepareCompletionService.complete_prepare` — exactly one call,
the genuine prerequisite sequence-2 PREPARE `COMPLETED` write; one
further strict repository read observes the resulting legal sequence-2
checkpoint as the C4A precondition/baseline (failing closed unless the
durable prefix is exactly that committed completion); and the exact
ORIGINAL completion object the C3C call returned — never a
serialization, copy, clone, or reconstruction — is passed directly into
the existing real C4A `SidecarSpawnIntentIssuanceService.
issue_spawn_intent` through one `IssueSidecarSpawnIntentRequest` built
only from the request's attempt count and claim token plus one
occurrence time. Six values cannot cross Prefect parameters, results,
or state payloads: the minted proof, the proof's private verifier
capability, the `CompleteSidecarPrepareRequest`, the original
completion object and its one-object capability, the
`IssueSidecarSpawnIntentRequest`, and the full C4A result object. The
fixed safe classification/identifier tuple (the C4A typed disposition
value plus, for the committed disposition only, the committed
sequence-3 checkpoint id and semantic fingerprint; fixed empty literals
for every zero-write disposition) is the permitted bounded task/flow
result: the dedicated 06E flow persists exactly that tuple through the
same explicit `persist_result=True` rationale as the 06C/06D flows, and
the test-owned executor may read that persisted tuple back. The V3
store remains the sole authority, and Prefect `COMPLETED`/`FAILED`
state is operational evidence only.

The lease-fence row derives the C4A occurrence time inside the port
from the strictly read durable `baseline.parent_job.lease_until`
(failing closed when the parent holds no lease) instead of trusting the
request file's `occurred_at`, while the preceding C3C call always keeps
the request's valid leased instant — so the sequence-2 prerequisite
write always commits and equality at the lease boundary is guaranteed
against durable truth for the C4A fence alone; the success row keeps
the request's occurrence time for both calls.

## Planned two cases

| Case | Authoritative V3 result |
|---|---|
| Success | Exactly one legal sequence-3 SPAWN `INTENT` checkpoint append on the genuine C3C-produced prefix-2+manifest baseline, proven by a fresh independent strict reader: identity/fingerprint, the sequence-2 predecessor binding, the manifest/evidence ordered binding, and the descriptor derivation contract; the sequence-2 row is the separate prerequisite C3C write; the DomainJob keeps its identity, attempt count, and lease; the semantic outcome stays absent/UNKNOWN (never GREEN); the continuation projection is exactly the deterministic prefix-3 cell with no sequence-4 or later row ever created. |
| Existing C4A ownership/time fence at `occurred_at == lease_until` | The same real C3B→C3C prefix-2+manifest baseline is first established and strictly observed (sequence-2 is the preceding C3C write); the C4A issuance alone then returns the existing `ownership_or_time_fence_rejected` disposition (equality at the boundary, no grace window) with zero writes by C4A; manifest, DomainJob, semantics, and the prefix-2 continuation projection stand unchanged as the C4A baseline. |

## Explicit exclusions

- Spawn execution, child `DomainJob` creation, sequence-4 `COMPLETED`,
  and any later phase; Agent/Gateway/OpenClaw surfaces; PREPARE external
  effects; production wiring, cadence, credentials, or authority
  changes (V3-10 remains the sole cutover gate); no semantic GREEN and
  no strategy/risk/research behavior.

## Validation and gate

Codex review and authorized Linux validation of the exact reviewed head
are pending at the time of this record; this ADR records evidence only
and authorizes no production authority change.
