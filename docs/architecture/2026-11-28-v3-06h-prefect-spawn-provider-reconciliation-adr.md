# V3-06H — Prefect spawn-provider-reconciliation vertical slice

- Date: 2026-11-28
- Base: `v3` at `2847ed82f73840d0cf1479ae2e244120c0664eec` (06G merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only vertical slice; no production behavior change
- Status: implemented; statically validated only — independent Codex
  review and authorized validation pending

## Decision and boundary

Authorize one test-only Prefect vertical slice that extends the
06A/06B/06C/06D/06E/06F/06G boundary from the C4B2 durable provider
authorization and immutable outcome facts to the C4B3A bounded
one-unit spawn-provider reconciliation, on the existing application
services only. A dedicated fixture Prefect flow
(`daily-review-sidecar-spawn-provider-reconciliation`) calls a single
task that invokes exactly one typed port method
(`reconcile_spawn_provider_outcome`, reached only through its own
additive `spawn_provider_reconciliation` port mode) and nothing else.

Within that one task's process, the complete real predecessor chain,
the one C4B2 write, and the one C4B3A reconciliation run without
crossing Prefect parameters, results, or state payloads. The genuine
prefix-3 → C4B1 `REQUESTED` chain runs exactly as the 06F success and
06G rows run it — the existing real 06C C3B verifier mints the
genuine prepare-effect proof; the exact in-memory proof plus the
ownership/time capability go directly to the existing real C3C
`complete_prepare` (the genuine prerequisite sequence-2 write); the
exact ORIGINAL completion object goes to the existing real C4A
`issue_spawn_intent` (the genuine prerequisite sequence-3 write); the
exact ORIGINAL C4A result object goes directly to the existing real
C4B1 `request_spawn_attempt` selecting exactly one unit (one-based
ordinal 1) of the seeded scene's two-unit synthetic descriptor
inventory — and the boundary strictly reads back the exact durable
`REQUESTED` record as the prefix-3 baseline, failing closed unless
the strict `get_spawn_attempt` read equals the record the C4B1 call
returned.

That exact durable record then establishes the UNKNOWN input: the one
frozen `ExecuteSidecarSpawnAttempt` value — built only from the
durable record, the request's attempt count, the request's parsed
leased instant as the one dispatch time, and the request's claim
token — executes exactly once through the existing real C4B2
`SidecarSpawnProviderExecutor` over the same open store's real
repository port with one pure in-memory fixed UNKNOWN-response stub
provider: the stub inherits the 06G fixed-response stub unchanged and
overrides exactly one fixed response, whose one `spawn` return is one
fixed synthetic `UNKNOWN` evidence echoing the exact request it
receives at the request's own dispatch time with no external handle.
The stub performs no network, process, credential, filesystem, or
other external IO anywhere; it exists only in the one task process's
memory. The fresh pre-call authorization grants the one provider
invocation, so the stub is invoked exactly once and the unchanged
real C4B2 executor alone normalizes the fixed evidence and appends
exactly one immutable `UNKNOWN`/`provider_unknown` outcome fact with
no external handle.

The boundary then strictly reads back the exact durable C4B2
authorization/outcome pair through the repository's
`get_spawn_provider_attempt` and `get_spawn_provider_outcome` reads,
mints the one authority-bearing `ReconcileSidecarSpawnOutcome` only
through the real C4B3A module-private mint over exactly that durable
pair, and performs exactly one `reconcile_one` invocation of the
existing real `SidecarSpawnProviderReconciliationService` over the
same open store's real repository port with one separate pure
in-memory reconcile-only fixed-response stub port: the stub's
immutable binding wraps the exact same C4B2 provider binding (built
through the real C4B3A persistence module's single-sourced builder),
and its one `reconcile` return is one fixed synthetic `REJECTED`
evidence echoing the exact canonical request it receives at that
request's own original outcome observation time with no external
handle. The reconcile-only stub port exposes no `spawn` method and no
other method at all: no second spawn attempt, retry, cancel, or any
other provider mutation can even be expressed in the reconciliation
path. The port fails closed unless the reconciliation invoked the
reconcile-only stub exactly once, the spawn stub was never invoked a
second time, the disposition is exactly the one appended
classification, and the durable observation is exactly the rejected
state with no handle bound to the same authorization.

The strict durable readback proves the reconciliation appended
exactly one observation row and changed nothing else — the unchanged
prefix-3 facts: the same checkpoint tuple observed before the
provider execution (no sequence-4 or later row exists), the unchanged
committed manifest, the unchanged durable `REQUESTED` record, the
unchanged immutable `UNKNOWN` outcome, and exactly the one appended
observation row as the whole bounded history. None of the following
ever cross a Prefect parameter, result, or state payload: the minted
proof, its private verifier capability, the completion request and
original completion object, the C4A request and result objects, the
C4B1 request value and exact record, the frozen
`ExecuteSidecarSpawnAttempt` value, the executor's module-private
command and grant capabilities, both stub ports, the typed evidence
values, the minted reconciliation request and its one-object one-use
capability, and the full records. The fixed safe five-field tuple
(the disposition classification, the durable observation state
classification, and the three minimum non-secret durable identifiers
— attempt id, authorization id, observation id) is the permitted
bounded task/flow result: the dedicated 06H flow persists exactly
that tuple through the same explicit `persist_result=True` rationale
as the 06C/06D/06E/06F/06G flows (the sixth deliberate opt-in), and
the test-owned executor may read that persisted tuple back. The V3
store remains the sole authority, and Prefect `COMPLETED` state is
operational evidence only.

No spawn, external effect, or execution is claimed anywhere in the
reconciliation path: the rejected observation is reconciliation truth
about the same already-authorized provider request, never evidence
that a second spawn ran or that any child executed.

## Planned one case

| Case | Authoritative V3 result |
|---|---|
| One UNKNOWN execution then one bounded reconciliation | Exactly one C4B2 spawn-provider authorization row and one immutable `UNKNOWN`/`provider_unknown` outcome row with no external handle bound to the same C4B1 `REQUESTED` attempt and selected unit on the genuine prefix-3+manifest baseline of the 06F success row, plus exactly one C4B3A rejected observation row bound to the same authorization: the single executor execution invoked the in-memory UNKNOWN stub exactly once, the single `reconcile_one` invocation invoked the separate in-memory reconcile-only stub exactly once and the spawn stub never a second time, and the unchanged real C4B3A service alone appended the one rejected observation. Strictly read back by the boundary and re-proved by the fresh independent strict reader in its own reopened store (its own read-only authorization-id discovery plus one strict `get_spawn_provider_outcome` decode, its own bounded `list_spawn_provider_reconciliations` history read for that exact authorization — exactly one row — plus one strict `get_spawn_provider_reconciliation` decode proving the immutable rejected/no-handle semantics and the exact binding to the same authorization, the original `REQUESTED` attempt, and the canonical request/unit, and read-only provider table counts of exactly one authorization row and exactly one outcome row): unchanged DomainJob/checkpoint/manifest/semantic facts — the continuation projection stays exactly the deterministic prefix-3 cell with no child `DomainJob` and no sequence-4 or later row ever created. |

## Explicit exclusions

- Real provider or reconciliation surfaces, Agent/Gateway/OpenClaw,
  credentials, or any external IO in either stub; child `DomainJob`
  creation; sequence-4 `COMPLETED` and any later phase; `ACCEPTED`
  outcome rows and replay containment (06G territory); `UNKNOWN`
  escalation, retry, reclaim, or cadence behavior added to any real
  service; production wiring, cadence, or authority changes (V3-10
  remains the sole cutover gate); no semantic GREEN and no
  strategy/risk/research behavior; no claim of any spawn effect,
  execution, or external exactly-once effect.

## Validation and gate

The slice is statically validated only; the focused Prefect test and
the frozen-boundary expectations have not been run in this working
copy. Codex review and authorized Linux validation of the exact
reviewed head are pending at the time of this record; this ADR
records evidence only and authorizes no production authority change.
