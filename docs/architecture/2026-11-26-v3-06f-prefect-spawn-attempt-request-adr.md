# V3-06F — Prefect spawn-attempt-request vertical slice

- Date: 2026-11-26
- Base: `v3` at `e25bdd389ddc851e63954c7f6baa684a3f44d4e7` (PR #539 merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only vertical slice; no production behavior change
- Status: approved scope unchanged; implemented, independent Codex
  review and authorized validation pending

## Decision and boundary

Authorize one test-only Prefect vertical slice that extends the
06A/06B/06C/06D/06E boundary from the C4A durable sequence-3 SPAWN
`INTENT` to the C4B1 durable one-unit `REQUESTED` request fact, on the
existing application services only. A dedicated fixture Prefect flow
(`daily-review-sidecar-spawn-attempt-request`) calls a single task
that invokes exactly one typed port and nothing else.

Within that one task's process, the complete real predecessor chain
and the request run without crossing Prefect parameters, results, or
state: the existing real 06C C3B verifier mints the genuine
prepare-effect proof; the exact in-memory minted proof and the
ownership/time capability go directly to the existing real C3C
`SidecarPrepareCompletionService.complete_prepare` — exactly one call,
the genuine prerequisite sequence-2 `COMPLETED` write; one further
strict repository read observes the resulting legal sequence-2
baseline; the exact ORIGINAL completion object goes directly to the
existing real C4A `SidecarSpawnIntentIssuanceService.
issue_spawn_intent` — exactly one call, the genuine prerequisite
sequence-3 `INTENT` write — and one further strict repository read
observes the resulting legal prefix-3 baseline, failing closed unless
the durable chain ends at exactly the committed sequence-3 row the
C4A result returned and the committed manifest is unchanged. The exact
ORIGINAL C4A result object — never a copy, clone, reconstruction, or
serialization — is then passed directly into the existing real C4B1
`SidecarSpawnAttemptRequestService.request_spawn_attempt` through one
`RequestSidecarSpawnAttempt` built only from the fixed one-based unit
ordinal (1, selecting exactly one unit of the seeded scene's two-unit
synthetic descriptor inventory — the real producer's fixed Judge
A/Judge B packet pair), the request's attempt count and claim token,
and one requested time.
None of the following can cross Prefect parameters, results, or state
payloads: the minted proof, the proof's private verifier capability,
the `CompleteSidecarPrepareRequest`, the original completion object
and its one-object capability, the `IssueSidecarSpawnIntentRequest`,
the full C4A result object and its one-object capability, the
`RequestSidecarSpawnAttempt`, the module-private persistence command,
and the full returned record. The fixed safe tuple (the `requested`
classification plus the three minimum non-secret durable request
identifiers — attempt id, request fingerprint, selected unit id) is
the permitted bounded task/flow result: the dedicated 06F flow
persists exactly that tuple through the same explicit
`persist_result=True` rationale as the 06C/06D/06E flows, and the
test-owned executor may read that persisted tuple back. The V3 store
remains the sole authority, and Prefect `COMPLETED`/`FAILED` state is
operational evidence only.

`REQUESTED` keeps its precise frozen meaning: the durable request
selected and fenced one exact spawn unit as the one request a later
executor may consume. It does not assert a provider call, acceptance,
rejection, retryability, or execution.

The lease-fence row derives the C4B1 requested time inside the port
from the strictly read durable `baseline3.parent_job.lease_until`
(failing closed when the parent holds no lease) instead of trusting
the request file's `occurred_at`, while both the preceding C3C and C4A
calls always keep the request's valid leased instant — so the
sequence-2 and sequence-3 prerequisite writes always commit and
equality at the lease boundary is guaranteed against durable truth for
the C4B1 fence alone: the unchanged real repository fence inside the
unchanged real C4B1 service rejects at the existing
`requested_at == lease_until` boundary with zero C4B1 writes, and the
typed `SidecarSpawnAttemptRejection` propagates unchanged (the
service's only caught store category is `SidecarStoreError`), so the
sole task and its flow terminate FAILED with no retry. The success row
keeps the request's instant.

## Planned two cases

| Case | Authoritative V3 result |
|---|---|
| Success | Exactly one C4B1 immutable `REQUESTED` row selecting exactly one unit (one-based ordinal 1) of the seeded scene's two-unit synthetic descriptor inventory on the genuine prefix-3+manifest baseline, strictly read back both by the executor and by the fresh independent strict reader (bounded read-only unit-id discovery plus one strict `get_spawn_attempt` decode in its own reopened store): durable attempt id and request fingerprint with both derived-key shapes, the exact intent/descriptor/unit binding (the sequence-3 checkpoint id/fingerprint and the descriptor the sequence-3 evidence entry itself carries, with the descriptor's durable two-unit inventory count and the selected one-based ordinal read back together — the request selects one unit of the inventory, never the whole inventory), uniqueness (the reader's read-only spawn-attempt table count is exactly one), the fixed `requested` classification, and unchanged DomainJob/checkpoint/manifest/semantic facts — the continuation projection stays exactly the deterministic prefix-3 cell with no child `DomainJob` and no sequence-4 or later row ever created. |
| Existing C4B1 ownership/time fence at `requested_at == lease_until` | The same genuine C3B→C3C→C4A prefix-3+manifest baseline is first established and strictly observed (the sequence-2 C3C completion and sequence-3 C4A intent are the valid prerequisite writes made inside the same task process); the C4B1 request alone then rejects at the existing equality boundary (no grace window) with zero C4B1 writes — the fresh independent reader strictly reads back the unchanged three-row checkpoint prefix, the unchanged manifest, the fixed absent spawn-attempt observation, and a spawn-attempt table count of exactly zero; manifest, DomainJob, semantics, and the prefix-3 continuation projection stand unchanged as the C4B1 baseline. |

## Explicit exclusions

- Spawn execution, provider calls, child `DomainJob` creation,
  sequence-4 `COMPLETED`, and any later phase; Agent/Gateway/OpenClaw
  surfaces; PREPARE external effects; c4b2 provider-authorization or
  outcome surfaces; production wiring, cadence, credentials, or
  authority changes (V3-10 remains the sole cutover gate); no semantic
  GREEN and no strategy/risk/research behavior; no retry, cadence, or
  reclaim behavior added to any real service.

## Validation and gate

Codex review and authorized Linux validation of the exact reviewed head
are pending at the time of this record; this ADR records evidence only
and authorizes no production authority change.
