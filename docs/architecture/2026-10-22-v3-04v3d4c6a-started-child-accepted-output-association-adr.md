# V3-04V3d4c6a STARTED-child accepted-output association feasibility stop

- Status: **FROZEN CODEX ADR — characterization-only stop; no association surface implemented in this slice**
- Date: 2026-10-22
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `f025552620ef644922147355458adaedc8bac9a5` (PR #454); one independent PR, no master/V2 merge
- Prerequisites: [c5b task-binding evidence](2026-10-21-v3-04v3d4c5b-task-binding-evidence-adr.md), [c5c STARTED-child routed task projection](2026-10-22-v3-04v3d4c5c-started-child-routed-agent-task-projection-adr.md), [d4c4 exact child start](2026-10-21-v3-04v3d4c4-exact-child-start-adr.md), [d5d0 dispatch authority characterization](2026-10-22-v3-04v3d4c5d0-agent-dispatch-authority-characterization-adr.md), [d5d1 dispatch intent foundation](2026-10-22-v3-04v3d4c5d1-agent-dispatch-intent-foundation-adr.md), [d5d2 runtime profile trust decision record](2026-10-22-v3-04v3d4c5d2-runtime-profile-trust-adr.md)
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete file/code implementation and revisions: operator-configured local Claude Code CLI

## Decision (STOP)

This slice changes no production surface, schema, store, call site, prompt,
cron, runtime, or data. It adds exactly one independent ADR plus one
deterministic characterization suite that pins, as tested static fact, the
current feasibility boundary: **no existing V3 surface durably associates one
genuinely registered STARTED child (with its original task, c5b task-spec
binding, and V2a route) with the V3-03C2a acceptance receipt that accepted its
invocation, nor with the V3-03C2b COMMITTED publication of one of its
outputs**. The conjunction this slice was asked to make provable — a strict
ACCEPTED receipt, plus the unique COMMITTED publication of the same output,
plus the exact original task/route/child association — is not constructible
from the current interfaces. The slice therefore stops here and records the
exact missing prerequisite evidence below. No half-proof (a receipt matched to
a child by caller assertion, by task-text equality, or by copied payload) is
returned, because none of those would be proof.

This stop is independent of the d5d2 runtime-profile trust decision: the
missing seam here is the absence of any trusted bridge from the genuine
child/route binding into gateway acceptance — a different boundary from the
profile-evidence one. Today's accept path itself receives no child or route
fact and cannot truthfully derive one. Nothing here chooses, assumes, or
depends on a
runtime-profile authenticity trust anchor, and the d4c5d2 fail-closed
conclusion (no trusted profile source chosen; durable dispatch INTENT remains
unimplemented) is unchanged. d4c5d1 remains blocked on d5d2 exactly as
recorded there.

## Baseline contracts and what they already prove

- **c5b** ([ADR](2026-10-21-v3-04v3d4c5b-task-binding-evidence-adr.md)): the
  persisted source-bound `SidecarPrepareTaskBindingEvidence` batch is proven
  original by the read-only lineage verifier
  `trader.application.sidecar_prepare_evidence_lineage`, which follows the
  durable chain from the exact PREPARE manifest/evidence pair through the
  d4c2 child-registration batch to the d4b2b2b durable publication of every
  unit. The downstream link is exactly one-to-one: one registration binding
  row per evidence task, each row's committed child-input bytes naming the
  same task id, task-spec digest, and route identity as the evidence task it
  backs.
- **c5c** (`trader.application.sidecar_child_routed_task_projection`,
  [ADR](2026-10-22-v3-04v3d4c5c-started-child-routed-agent-task-projection-adr.md))
  projects exactly one genuine STARTED registered child into one inert V2a
  `RoutedAgentTask` plus proof scalars (`child_job_id`, `occurrence_id`,
  `unit_ordinal`, `batch_unit_count`, `transition_event_count`,
  `task_spec_sha256`), re-proving the anchored `SCHEDULED → CLAIMED →
  STARTED` chain and the original task-spec digest from the isolated V3
  store.
- **d4c4** (`trader.application.sidecar_child_start`,
  [ADR](2026-10-21-v3-04v3d4c4-exact-child-start-adr.md)) owns the exact
  child-start authority and the anchored event chain those reads validate.
- **V2a** (`trader.agents.routing`,
  [plan](v3-04v2a-central-agent-routing-policy-plan.md)) mints the routed task
  under the current approved route; the route snapshot carries
  `route_fingerprint` over its covered policy fields.
- **C2a** (`trader.persistence.agent_receipt` /
  `trader.persistence.agent_acceptance`,
  [plan](v3-03c2a-agent-acceptance-plan.md)) persists one gateway-accepted
  invocation as an immutable receipt, insertable only through the
  gateway-capability `accept` path.
- **C2b** (`trader.persistence.agent_publication` /
  `trader.persistence.publication_repository`,
  [plan](v3-03c2b-immutable-publication-plan.md)) immutably publishes one
  committed receipt's selected output from an isolated staging root to an
  isolated publication root.
- Cross-cutting contract inventory: [v3-contracts.md](v3-contracts.md),
  [ARCHITECTURE_V3.md](ARCHITECTURE_V3.md).

Together c5b/c5c/d4c4 can strictly re-prove, from genuine PREPARE lineage and
the isolated V3 store, the source/batch/publication chain, the c5b
task-binding, the route, and the child's current anchored event chain. None of
them establishes any durable relation from that child to a C2a `receipt_id`.

## Observed field/API facts (characterized in this slice)

1. **`AgentAcceptanceReceipt` v1**
   (`trader.persistence.agent_receipt.AgentAcceptanceReceipt`) carries exactly
   `receipt_schema_version`, `receipt_id`, `idempotency_key`,
   `semantic_fingerprint`, `task`, `result`, `output_schema`, `outputs`,
   `checked_at`, `recorded_at`. There is no `child_job_id`, no c5b binding
   identity or digest field, and no V2a route id/fingerprint field. The
   embedded `task` is the complete immutable `AgentTask` business snapshot —
   full task identity (`task_id`/`task_type`/`subject_id`), model request,
   inputs, cutoff/deadline window, tool policy, output schema, expected
   provenance — so it can prove *that this exact task was accepted*, but not
   *which currently registered child or original route the accepted
   invocation belonged to*. `AgentTask` and `TaskIdentity` themselves carry no
   child, route, or receipt field.
2. **Receipt identity is caller-keyed, not child/task-derivable.** The
   receipt id is derived by
   `derive_agent_acceptance_receipt_id(idempotency_key,
   semantic_fingerprint)`; the semantic fingerprint is computed by
   `agent_acceptance_semantic_fingerprint(task, result, checked_at)` from the
   accepted snapshots only. No child-side contract — `AgentTask`,
   `TaskIdentity`, `AgentRouteSnapshot`, `RoutedAgentTask`, the c5b row
   structure, the c5c projection result — exposes any idempotency-key or
   receipt-id field, so a child, task, or route holder cannot compute the
   caller's key, the derived receipt id, or the unique receipt.
3. **The C2a public read API is identifier-keyed only.**
   `AgentAcceptanceRepository` exposes exactly `accept` (the sole,
   gateway-capability-gated mutation), `get(receipt_id)`, and
   `get_by_idempotency_key(idempotency_key)`. There is no lookup by task,
   child, route, or binding, and no list/enumeration of receipts. A consumer
   can re-read a receipt only by already holding the derived id or the
   caller-chosen key. Moreover `accept(idempotency_key, outcome)` receives
   only the caller key and the accepted `GatewayOutcome`, whose immutable
   task/result snapshots carry no child or route association — so the
   existing receipt-creation boundary itself holds no child/route fact an
   association row could be truthfully derived from.
4. **C2b binds receipt and output only.**
   `AgentPublicationRequestV1`, `AgentPublicationIntent`,
   `AgentPublicationCommit`, and `AgentPublicationRecord` connect exactly the
   committed `receipt_id`/`receipt_fingerprint`, the selected output
   ref/hash, the ordered receipt-output source bindings, and the immutable
   root/target publication facts (plus the C2b key/nonce/times). No child,
   c5b binding, task-spec, or route field exists on any of them, and the
   intent's semantic fingerprint function takes only receipt/output/root/
   target inputs. The publication id is likewise derived from a C2b
   idempotency key plus that fingerprint — caller-keyed again, not
   receipt-derivable.
5. **The C2b public read API is publication-id keyed only.**
   `AgentPublicationRepository` exposes exactly `publish(request)` (the sole
   mutation), `recover(publication_id)`, and `get(publication_id)`. There is
   no enumeration by receipt id or output ref. So even given a candidate
   receipt, no current surface can independently prove, from the child's own
   durable sources, the unique COMMITTED publication of that receipt's output:
   the publication id needed to read it is itself caller-keyed.

## Why caller mappings and payload replication are rejected

- **A caller-supplied receipt/task→child mapping is caller-selected
  association** — exactly the authority pattern every prior boundary slice
  forbids (d5d1: the write boundary accepts proof handles, never caller-built
  claims; C2a `accept` itself rejects anything but the gateway's private
  acceptance proof). A mapping the caller chooses proves the caller's choice,
  not the child's accepted output, and would let any caller bind any receipt
  to any child.
- **Replicating payloads proves content, not provenance.** Copying the
  receipt's `AgentTask` snapshot (or the child's task-spec bytes) to the other
  side and comparing equality proves only that equal content exists
  somewhere. Per the d5d2 distinction, a fingerprint over caller-supplied
  content is integrity, never authenticity; and task-snapshot equality cannot
  distinguish which registered child/route the accepted invocation belonged
  to, because the receipt's task carries no child or route field and the
  child side carries no receipt field — the equality is caller-arranged, not
  boundary-issued.
- **Nothing here may infer output content, quality, or any judge label.**
  The association question is provenance only; reading output bytes or
  judging their content is out of scope for this slice and for any successor.

## STOP determination

The required conjunction is: (1) a strictly gateway-proven ACCEPTED receipt,
(2) the unique COMMITTED C2b publication of that receipt's selected output,
(3) the exact original task/route/child association — all three independently
re-provable from durable state. Current surfaces prove (1) alone (C2a), (2)
given the publication id (C2b), and the child/route/task-spec side of (3)
(c5b/c5c/d4c4), but no surface connects them: no contract field, no
derivation input, and no read API spans child↔receipt or receipt↔publication
enumeration. The conjunction is therefore not constructible, and this slice
returns no partial result.

**Minimal missing prerequisite evidence (not implemented, and not authorized
here):** the existing C2a boundary cannot produce it.
`accept(idempotency_key, outcome)` receives a `GatewayOutcome` whose
immutable task/result have no child or route association, so an association
row cannot be truthfully derived at the receipt-creation boundary alone —
inferring a child/route there would be exactly the caller-arranged match
rejected above. What is missing is a future, separately authorized **trusted
bridge/capability** that carries the exact c5c genuine child+route binding —
proven at the boundary, never caller-supplied — through Gateway success into
acceptance. Only with such a bridge could an immutable, non-caller-selectable
association be persisted beside the receipt, binding the genuine registered
child id, the c5b binding/task-spec digest, the original task identity/spec,
the original route id/fingerprint, and the receipt id/fingerprint. C2b must
then independently resolve and verify the exact COMMITTED commit for the same
receipt/output; if that requires extending the read-only publication index
(e.g. a receipt-keyed read), that extension is itself a separately
authorized slice with its own review. This PR does not prescribe, design, or
authorize that bridge.

## Minimal next slice (review input; not designed or authorized here)

Two separately reviewed capabilities are prerequisites, in order:

1. a **trusted bridge/capability** that carries the exact c5c genuine
   child+route binding through Gateway success into acceptance — proven at
   the boundary, never caller-supplied, and never inferred from task-text
   equality. No such bridge exists today, and the accepted `GatewayOutcome`
   carries no child/route fact;
2. only then, an append-only association ledger row written beside the
   receipt creation that bridge authorizes (new isolated V3 schema
   version), carrying only safe digests/ids — child id, c5b/task-spec
   digests, task identity, route id/fingerprint, receipt id/fingerprint —
   plus one read-only lookup keyed by child, and an independently
   verifiable C2b resolution of the exact COMMITTED commit for the same
   receipt/output (any read-index extension separately authorized).

No caller-selectable field may exist on any of it, and no runtime-profile
trust assumption may be added. The authority, threat model, migration, and
test plan of each step are separately reviewed and authorized before any
implementation. This PR adds no dispatch, pre-call marker, INTENT, or
runtime-profile code.

## Module and safety boundaries

This PR adds exactly two files — this ADR and
`tests/test_v3_started_child_accepted_output_association_characterization.py`
— and modifies nothing else. No production module, API, schema, migration,
`__init__` export, or guard-registration change is made (none is needed: no
new trader/application module exists, and the suite imports only
already-registered public contracts). No Agent, Gateway, OpenClaw, provider,
transport, or application proof is invoked; no acceptance outcome, receipt,
publication, child, or source payload is instantiated or generated; no C2a
receipt is created or accepted; no C2b publication is created; no child is
modified or completed; no output bytes are read; no CandidateStore, SQLite,
or filesystem output is written; the V2/live `data/` and `data/trader.db` are
untouched. Production behavior is unchanged.

## Test strategy

The characterization suite is deterministic, store-free, and fixture-only. It
statically inspects registered pure contract types — `dataclasses.fields`
closed field sets, `inspect.signature` parameter sets, resolved return hints,
class public method names, and module-defined public names — and never calls
any function of the characterized modules. It pins: the receipt/task field
gap (no child/route/binding field in either direction); the caller-keyed
derivation parameter sets of both the receipt and publication identities; the
exact two-method C2a read API and publication-id-keyed C2b read API with no
task/receipt/output enumeration; and the absence, in every child-side
contract, of any receipt/acceptance/publication field or name. It references
the existing behavioral suites by path without executing their POSIX-only
store scenes: the C2a/C2b suites (`test_v3_agent_acceptance.py`,
`test_v3_agent_publication.py`), the c5c suite
(`test_v3_sidecar_child_routed_task_projection.py`), and the c5b behavioral
coverage, which spans the child-binding evidence suite
(`test_v3_sidecar_child_binding_evidence.py`) plus the prepare task-binding
evidence and prepare evidence lineage suites
(`test_v3_sidecar_prepare_task_binding_evidence.py`,
`test_v3_sidecar_prepare_evidence_lineage.py`) — not only the d3a suite —
so every test runs on all platforms including Windows.

## Exclusions (non-goals)

No INTENT, pre-call marker, dispatch, or scheduler work; no runtime-profile
trust anchor is chosen, assumed, or weakened (d5d2 unchanged, d5d1 still
blocked on it); no parent/sequence-5+/child completion; no C2b index or any
read-API extension; no V2b gating or call-site change; no V3-10 cutover, no
master/V2 merge, no issue #229/fairness change; no output-content, quality,
or judge-label inference; no production behavior change of any kind; and no
weakening of any predecessor proof, fence, or guard.

## Acceptance criteria

- Two-file scope exactly; the characterization suite is fixture-only and
  store-free, generates no receipts, and completes no children.
- Exact PR-head CI green: focused tests, the `v3-characterization` group,
  full suite, Ruff, package, and diff checks (Linux head per project policy).
- Any Agent eval smoke required by the project Eval policy is harness wiring
  only — Codex runs it; no real trajectory or behavioral claim is made by
  this PR.
- Codex performs the adversarial exact-head review and explicitly records
  PASS; the implementer does not self-approve. Merge only to `v3` after Codex
  PASS and green CI. Semantic-ledger updates are performed by Codex after
  merge.
