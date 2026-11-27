# V3-06G — Prefect spawn-provider-outcome vertical slice

- Date: 2026-11-27
- Base: `v3` at `c7a66f80176718b4d112ef659c5c9bd781951f80` (06F merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only vertical slice; no production behavior change
- Status: approved scope unchanged; implemented, independent Codex
  review and authorized validation pending

## Decision and boundary

Authorize one test-only Prefect vertical slice that extends the
06A/06B/06C/06D/06E/06F boundary from the C4B1 durable one-unit
`REQUESTED` request fact to the C4B2 durable provider authorization
and immutable outcome facts, on the existing application services
only. A dedicated fixture Prefect flow
(`daily-review-sidecar-spawn-provider-outcome`) calls a single task
that invokes exactly one typed port and nothing else.

Within that one task's process, the complete real predecessor chain
and both executor executions run without crossing Prefect parameters,
results, or state payloads. The genuine prefix-3 → C4B1 `REQUESTED`
chain runs exactly as the 06F success row runs it — the existing real
06C C3B verifier mints the genuine prepare-effect proof; the exact
in-memory proof plus the ownership/time capability go directly to the
existing real C3C `complete_prepare` (the genuine prerequisite
sequence-2 write); the exact ORIGINAL completion object goes to the
existing real C4A `issue_spawn_intent` (the genuine prerequisite
sequence-3 write); the exact ORIGINAL C4A result object goes directly
to the existing real C4B1 `request_spawn_attempt` selecting exactly
one unit (one-based ordinal 1) of the seeded scene's two-unit
synthetic descriptor inventory — and the boundary then strictly
reads back the exact durable `REQUESTED` record as the prefix-3
baseline, failing closed unless the strict `get_spawn_attempt` read
equals the record the C4B1 call returned.

That exact durable record then goes straight into the existing real
C4B2 `SidecarSpawnProviderExecutor` over the same open store's real
repository port — the same repository object that structurally
satisfies the frozen `SidecarSpawnProviderPersistencePort` — with one
pure in-memory fixed-response stub provider: the stub's immutable
binding is one fixed genuine `SidecarSpawnProviderBinding` value built
from two fixed synthetic identity literals, and its one `spawn` return
is one fixed synthetic `ACCEPTED` `SidecarSpawnProviderEvidence`
echoing the exact request it receives at the request's own dispatch
time with one fixed synthetic external handle. The stub performs no
network, process, credential, filesystem, or other external IO
anywhere; it exists only in the one task process's memory.

The one frozen `ExecuteSidecarSpawnAttempt` value — built only from
the exact durable `REQUESTED` record, the request's attempt count, the
request's parsed leased instant as the one dispatch time (the earliest
legal instant, exactly the c4b1 `requested_at`), and the request's
claim token — executes twice in-process. The first execution holds the
fresh pre-call authorization and therefore invokes the stub exactly
once; the unchanged real C4B2 executor alone consumes the single-use
dispatch capability, interprets the fixed evidence, and appends
exactly one immutable `ACCEPTED` outcome fact. The second execution is
the exact replay — the identical frozen request object is passed
again — and returns the same durable outcome
through the executor's existing replay containment: the replayed
begin returns the original authorization with no dispatch capability,
and the strict outcome read returns the original immutable outcome, so
zero further provider calls occur and zero authorization or outcome
rows are added. The port fails closed unless the stub was invoked
exactly once across both executions, the durable outcome is exactly
the accepted state with the one fixed synthetic external handle, both
returned records are the exact same immutable outcome value, and that
outcome binds exactly the same `REQUESTED` attempt and unit.

None of the following can cross Prefect parameters, results, or state
payloads: the minted proof, the proof's private verifier capability,
the `CompleteSidecarPrepareRequest`, the original completion object
and its one-object capability, the `IssueSidecarSpawnIntentRequest`,
the full C4A result object, the `RequestSidecarSpawnAttempt`, the
exact C4B1 record, the one frozen `ExecuteSidecarSpawnAttempt`
value, the executor's module-private command and grant
capabilities, the stub provider, the typed evidence, and the full
outcome records. The fixed
safe five-field tuple (the durable outcome state classification, the
fixed replay classification, and the three minimum non-secret durable
identifiers — attempt id, selected unit id, authorization id) is the
permitted bounded task/flow result: the dedicated 06G flow persists
exactly that tuple through the same explicit `persist_result=True`
rationale as the 06C/06D/06E/06F flows, and the test-owned executor
may read that persisted tuple back. The V3 store remains the sole
authority, and Prefect `COMPLETED` state is operational evidence
only.

No external exactly-once effect is claimed. SQLite and an external
provider do not share one atomic transaction; the honest
cross-boundary contract proven here is that the one durable pre-call
authorization grants the one provider invocation, and every exact
replay returns the same durable outcome with zero provider calls. The
one provider call that exists is a hermetic in-memory stub's, so this
slice still proves no real external effect at all.

## Planned one case

| Case | Authoritative V3 result |
|---|---|
| Fresh authorization then exact replay | Exactly one C4B2 spawn-provider authorization row and exactly one immutable `ACCEPTED` outcome row bound to the same C4B1 `REQUESTED` attempt and selected unit on the genuine prefix-3+manifest baseline of the 06F success row: the first executor execution invoked the in-memory stub exactly once and appended the one accepted outcome; the exact replay with identical parameters and time returned the same durable outcome adding nothing. Strictly read back by the executor and by the fresh independent strict reader (bounded read-only authorization-id discovery plus one strict `get_spawn_provider_outcome` decode in its own reopened store): the fixed accepted classification with no unknown reason, the one fixed synthetic external handle, the one fixed synthetic provider binding (provider and adapter identities plus the domain-separated fingerprint), the exact REQUESTED attempt id and selected unit id, both derived-key identity shapes, uniqueness (the reader's read-only provider-attempt and provider-outcome table counts are exactly one each), and unchanged DomainJob/checkpoint/manifest/semantic facts — the continuation projection stays exactly the deterministic prefix-3 cell with no child `DomainJob` and no sequence-4 or later row ever created. |

## Explicit exclusions

- Real provider, Agent/Gateway/OpenClaw surfaces, credentials, or any
  external IO in the stub; child `DomainJob` creation; sequence-4
  `COMPLETED` and any later phase; `REJECTED`/`UNKNOWN` rows and any
  containment or reconciliation behavior; production wiring, cadence,
  or authority changes (V3-10 remains the sole cutover gate); no
  semantic GREEN and no strategy/risk/research behavior; no retry,
  cadence, or reclaim behavior added to any real service; no claim of
  external exactly-once effects.

## Validation and gate

Codex review and authorized Linux validation of the exact reviewed head
are pending at the time of this record; this ADR records evidence only
and authorizes no production authority change.
