# V3-06C — Prefect prepare-effect-proof vertical slice

- Date: 2026-11-19
- Base: `v3` at `67744b2d628100790e1ab15ac468f75b88b2dd76` (PR #536 merge)
- Umbrella: #143; frozen application contract:
  `docs/architecture/2026-10-03-v3-04v3c3b-prepare-effect-proof-foundation-plan.md`
  (implemented unchanged by `trader/application/sidecar_prepare_effect_proof.py`)
- Scope: fixture-only vertical slice; no production module, contract,
  or behavior change
- Status: both scenarios (success and the additive fail-closed
  missing-evidence rejection) implemented and locally validated; the
  first slice's Codex review PASSed; final hosted Linux CI pending

## Decision and boundary

Authorize one test-only Prefect vertical slice that proves the
already-existing read-only application boundary
`SidecarPrepareEffectVerifier.verify_prepare_effect` (V3-04V3c3b) behind
one typed port. A dedicated `daily-review-sidecar-prepare-effect-proof`
flow calls exactly one typed port and nothing else. Inside the test-only
fixture the port constructs the real c3b verifier over one narrow
`SidecarPrepareEffectProofSource` whose occurrence read and committed C1
manifest-tuple read come from the real isolated V3 repository; the only
synthetic input is one immutable `SidecarPrepareEffectEvidence` bundle
bound to the exact durable INTENT. The synthetic evidence bytes are test
fixture data minted by the single shared deterministic capture
construction the 06B persist path already uses, so the verifier's
genuine c3a/c2a replay reconstructs the committed manifest by
construction; they are never a production source and never a new
persistence authority.

The executor's pre-schedule seed (the reused 06B isolated-fixture
shape) issues the valid sequence-1 PREPARE INTENT and additionally
commits exactly one real c2b manifest through the genuine
producer/assembler/persistence-service chain before any Prefect run
exists; the executor-child literals mirror the fixture's frozen mint
identities, and any drift between the two copies fails the verifier's
replay-identity requirement closed rather than passing silently.

The success exposure is bounded to exactly five fixed safe identifiers —
the minted proof id and fingerprint plus the verified committed manifest
id/fingerprint and the bound intent checkpoint id — returned by the sole
task and the flow, observed once by the executor through the terminal
flow-run result resolved via the pinned Prefect client against the same
held loopback server, and strictly shape- and binding-checked against
the durable store observations. No claim token, path, capture bytes,
source text, or semantic claim ever crosses the port boundary.

Every verification strictly reopens the persisted truth from the
isolated V3 store: the same DomainJob (digest), the complete occurrence
digest, the exact checkpoint list, the Kernel continuation projection,
and the committed manifest identity are proven completely unchanged
before/after the proof flow, both by the executor's own strict reads
and by the fresh post-exit V3 reader, with the manifest table holding
exactly one row. Prefect `COMPLETED`/`FAILED` remains operational
evidence only.

## Planned two scenarios

Both are now implemented.

| Case | Operational result | Authoritative V3 result |
|---|---|---|
| Success | One scheduled flow/task completes, calling the typed port once; the five fixed safe identifiers are the only exposure. | Manifest count stays exactly one with the same id/fingerprint; DomainJob, checkpoint list, occurrence digest, continuation projection, and manifest are completely unchanged before/after; the exposed identifiers bind exactly the durable manifest and intent. |
| Fail-closed missing-evidence rejection | One test-only controlled mode whose narrow-source evidence read returns the controlled missing bundle only for the exact bound intent (every occurrence/manifest read stays a real durable read); the real unchanged c3b verifier is called exactly once and its existing `SidecarPrepareEffectProofRejection` propagates — terminal FAILED with no retry, one fixed classification. | The same complete no-mutation verification; nothing persisted or changed by the rejected proof; the one committed manifest identity is identical before/after in both executor reads and the fresh independent reader. |

The rejection classification is verified shape-safely: the executor
resolves the terminal FAILED state's persisted failure data through
the same single held-loopback client read and checks ONLY that it is
exactly the c3b verifier's own `SidecarPrepareEffectProofRejection`
carrying the frozen absent-evidence fixed text — recorded as the fixed
exception class name plus one boolean fixed-text equality, never the
exception object, message, traceback, or any arbitrary result.

## Explicit exclusions

- Any production effect: no production module, contract, repository, or
  facade changes; the c3b verifier is consumed read-only and unchanged.
- PREPARE effect execution, any sequence-2 checkpoint, proof-gated
  append, or `completed` checkpoint.
- Agent/runtime construction, Gateway/OpenClaw involvement, production
  schedule, cadence, deployment, or runtime entrypoint.
- Any V2 `data/` or `data/trader.db` access, migration, copy, or
  comparison; no credential, dotenv, trading, approval, or risk path
  (the three package initializers stay stubbed and refused).
- Semantic verification, GREEN, later phases, report delivery, or any
  V3 production authority switch (V3-10 remains the sole cutover gate).
- The audited repository-open allowlist admits the c3b proof module
  exactly once for the executor (the rejection row's classification
  observation unpickles the fixed typed rejection, importing its class
  module; the fresh V3 reader never opens it) — the real verifier
  itself still runs only inside the flow-run process.

## Validation and gate

Local (Windows) evidence: the five static boundary rows pass — the
06A/06B fixture-boundary freezes with the one additive c3b module, the
new 06C fixture-boundary freeze, the exact repo-open allowlist
characterization admitting the three real manifest-seed modules plus
the c3b class module (used only for the executor's rejection-side
unpickling of the fixed typed rejection; the fresh V3 reader still
refuses it), and the
child-program literals mirror with the executor's per-program import
set. The runtime scenario rows are Linux-only by design.

Linux-copy evidence (WSL Ubuntu 24.04, Python 3.12.3, the pinned
prefect 3.8.8 / pytest 9.2.0 venv, repository copied to the distro's
native filesystem): the 06C success row passed end-to-end (first
47.82 s, re-validated 54.20 s after the rejection slice restructured
the shared observation block) and the additive missing-evidence
rejection row passed in 31.08 s — seed (intent + one real c2b
manifest), one materialized scheduled run, one bounded
`Runner.start(run_once=True)` cycle, the shape-safe rejection
classification, the complete before/after no-mutation verification,
and the fresh Prefect/V3 readers. The four directly-affected sibling
rows (06A success, 06B single persistence, 06B two-cycle replay, 06B
typed invalid rejection) passed unchanged after the first slice,
proving the shared mint extraction and executor-child edits preserved
the 06A/06B behavior exactly. The rejection row's first run failed
closed in the executor repository-open guard — the classification
observation unpickles the typed rejection and imports its class
module — which is the guard working as designed and drove the one
exact allowlist registration above. Hosted-runner CI selections
remain the authoritative gate.

This ADR records evidence only and does not authorize production
authority changes.
