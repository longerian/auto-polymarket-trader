# V3-06D — Prefect prepare-completion vertical slice

- Date: 2026-11-19
- Base: `v3` at `c0fa7810ce9e120b73e7e27a2d6afbad74668c8c` (PR #537 merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only vertical slice; no production behavior change
- Status: approved scope unchanged; implemented and validated at reviewed
  head `6e1dccde82b2980d49a79ce6175fe94429f13c67` (evidence below)

## Decision and boundary

Authorize one test-only Prefect vertical slice that extends the 06A/06B/06C
boundary from prepare-effect proof to proof-gated PREPARE completion, on the
existing application services only. A dedicated fixture Prefect flow calls a
single task that invokes exactly one typed port and nothing else.

Within that one task's process, the existing real 06C C3B verifier
(`SidecarPrepareEffectVerifier.verify_prepare_effect`, V3-04V3c3b) mints the
genuine prepare-effect proof over the isolated durable reads and synthetic
evidence exactly as in 06C; then the exact in-memory minted proof and the
ownership/time capability (`CompleteSidecarPrepareRequest`) are handed
directly to the existing real C3C
`SidecarPrepareCompletionService.complete_prepare` (V3-04V3c3c) without
crossing Prefect serialization. Only four values cannot cross Prefect
parameters, results, or state payloads: the minted proof, the proof's
private verifier capability, the `CompleteSidecarPrepareRequest`, and the
full C3C result object. The fixed safe classification/identifier tuple
(the typed disposition value plus, for the committed disposition only, the
committed sequence-2 checkpoint id and semantic fingerprint; fixed empty
literals for every zero-write disposition) is the permitted bounded
task/flow result: the dedicated 06D flow persists exactly that tuple
through the same explicit `persist_result=True` rationale as the 06C flow,
and the test-owned executor may read that persisted tuple back. The V3
store remains the sole authority: every outcome — the committed append and
every zero-write classification — is decided by the unchanged existing
services over the store's durable truth, and Prefect `COMPLETED`/`FAILED`
state is operational evidence only.

The lease-fence row derives its occurrence time inside the port from the
strictly read durable `occurrence.parent_job.lease_until` (failing closed
when the parent holds no lease) instead of trusting the request file's
`occurred_at`, so equality at the lease boundary is guaranteed against
durable truth; the success row keeps the request's occurrence time.

## Planned two cases

| Case | Authoritative V3 result |
|---|---|
| Success | Exactly one legal sequence-2 PREPARE `COMPLETED` checkpoint append; an independent strict proof that the same sequence-1 intent row and the committed manifest are unchanged; the DomainJob keeps its identity, attempt count, and lease; the semantic outcome stays absent/UNKNOWN (never GREEN); the continuation projection is exactly the deterministic prefix-2 cell (prepare completed, next boundary the spawn intent) with no sequence-3 or later row ever created. |
| Existing C3C lease fence at `occurred_at == lease_until` | The existing `ownership_or_time_fence_rejected` disposition (equality at the boundary, no grace window); the checkpoint prefix remains sequence-1; the manifest, DomainJob, semantics, and continuation projection are unchanged (zero write). |

## Explicit exclusions

- External PREPARE effect execution; any sequence-3 / SPAWN intent; any
  later phase.
- Production code, wiring, schema, dependency, or authority changes
  (V3-10 remains the sole cutover gate).

## Validation and gate

Codex review: PASS for the scoped diff against the approved boundary.

Reviewed head `6e1dccde82b2980d49a79ce6175fe94429f13c67` validation:

- Independent Linux clone, focused V3-06D selection: 3 passed (the two
  runtime scenarios plus the static boundary).
- V3 characterization: 55 passed.
- Exact-head hosted CI run #1252 completed successfully: focused-tests,
  full-suite, and v3-characterization all green.

Earlier local broad-suite limitations, recorded for transparency: the
full dev-only selection had 9,217 passed, 57 skipped, and 7 failures
attributable to absent Node.js for five dashboard JS tests and two V2
schema snapshot/hash mismatches; the full focused selection had 563
passed and one pre-existing V3-05G process-census failure, which passed
when rerun alone. These local issues did not reproduce in the exact-head
hosted CI run.

The focused-tests timeout was raised from 20 to 25 minutes after a prior
run was cancelled at 19m27s; the reviewed head passed under the raised
timeout.

The approved scope is unchanged, and this ADR does not authorize
production authority changes.
