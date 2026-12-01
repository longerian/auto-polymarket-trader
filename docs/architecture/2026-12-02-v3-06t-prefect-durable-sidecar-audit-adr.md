# V3-06T: Prefect durable sidecar full-batch audit characterization

- Date: 2026-12-02
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base v3 SHA: ed28a81bdcf1e0f9659368301f17df4d2ca02e6d
- Scope: fixture-only extension of the single combined
  06N/06O/06P/06Q/06R/06S Prefect lifecycle
- Production disposition: none; the unchanged V3-04V3e1a read
  repository (`trader/persistence/sidecar_prepare_spawn_audit_read.py`),
  the unchanged V3-04V3e1/e1d/e1e2 composition
  `audit_sidecar_prepare_spawn_evidence_full_batch`, its ADR
  (`2026-10-24-v3-04v3e1e2-full-batch-child-input-publication-audit-adr.md`
  and predecessors), the unchanged d4b2b1 root seam and d4b2b2b
  publication verifier, and every predecessor contract remain unchanged

## Decision

Continue the existing one-cycle loopback Prefect scenario unchanged: the
genuine sequence-4 C4A/B/C/C4C2 completion and exact replay, both
source-bound published child inputs, the D4C2 atomic registration and
exact replay, the one fixed-ordinal child claimed and STARTED through
D4C3/D4C4 with both exact replays, the C5B lineage re-proof, the C5C
STARTED-child projection with its scheduled-sibling rejection, the
read-only C5D1 dispatch-intent boundary proof, and the whole V3-06S
pre-START recovery of the second fixed ordinal (claim, reclaim at
old-lease-expiry equality, expire at hard-deadline equality, each with
its exact replay and both zero-write boundary rejections) are reused
exactly as V3-06N/06O/06P/06Q/06R/06S committed them. No second
lifecycle, no second Prefect startup, and no additional flow, task,
schedule, or deployment exists.

One additive V3-06T step joins that exact run at the very end of the
lifecycle, still inside the same task process that performed every
write, before that process exits. The step makes exactly one call to
the existing unchanged strictly read-only e1d/e1e2 full-batch
composition — the one public
`audit_sidecar_prepare_spawn_evidence_full_batch` entry — with exactly
three arguments and nothing else:

1. this run's already-legally-open isolated `CandidateStore` instance's
   narrow public `prepare_spawn_audit_read_repository()` read port —
   the one repository `CandidateStore.open` already constructed and
   validated on the same connection; no second store open, no
   initialization, and no migration is performed, and no new
   `CandidateStore` is ever opened after the writer task process exits
   (an `open` initializes/migrates and no safe readonly entry exists);
2. the occurrence id; and
3. the branch's already-initialized private publication root.

No copied or claimed evidence, no old C4C2 capability, no business
object, and no caller-expected count is passed: the composition
re-derives the complete e1d scene — the occurrence, its four-checkpoint
prefix, the manifest with its two expected tasks, both spawn/provider
facts, the complete two-unit child-binding batch, and both children's
current chains — from that one read view alone, and then verifies both
derived units' complete durable publication chains beneath the root in
ascending ordinal order.

The exact frozen process boundary, stated precisely: the composition
ran at the end of the lifecycle, before the writer task process
exited, over its own one durable SQLite read transaction
(`BEGIN` through `COMMIT`) followed by the ordered independent
filesystem verifications beneath the root — read-only, cross-storage,
sequential, and non-atomic, exactly as its frozen classification
states. Independently, after the writer task process exited, the
existing separate strict embedded SQLite reader verified the
corresponding durable facts read-only on its own. Nothing implies the
composition reran after the exit, and it never did.

## Exact proof and no-write evidence

The step is bracketed by the branch's existing complete-row snapshot
contract (`_projection_state`: full row contents and counts of the
isolated `jobs`, `job_transition_events`,
`daily_review_sidecar_child_job_bindings`,
`daily_review_sidecar_checkpoints`, and C5B
`daily_review_sidecar_prepare_task_binding_evidence` tables, plus the
full occurrence and both child jobs) and by the port/provider call
counters, both captured immediately before and re-read immediately
after the one composition call. A second bracket observes the
complete two-unit authorization-file state — for each derived unit
digest the three exact protocol leaf names alone (canonical content,
ownership intent, durable commit), each opened read-only no-follow
with bytes, private mode, link count, and OS file identity taken from
the same pinned descriptor, never a directory enumeration, plus the
root's verified record identity — immediately before and after the
call.

The proof phases, in order:

1. **Baseline.** The complete-row snapshot, the spawn/provider/
   completion/replay counters, and the authorization-file/root-identity
   observation are captured.
2. **The one composition call.** Its result must be the exact frozen
   full-batch classification
   `FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC`
   with the exact final durable structure of this same lifecycle: the
   audited occurrence id, checkpoint head sequence 4 (no sequence-5
   row), exactly two expected tasks with two distinct ordered ids, the
   observed two-unit spawn batch, the leased RUNNING attempt-1 parent
   projection, no selected-unit ordinal, and both child chains — the
   one RUNNING child of the 06P claim/START exactly at attempt 1 with
   two transition events and the exact durable lease pair the START
   committed, and the one never-STARTed EXPIRED child of the 06S
   recovery exactly at attempt 2 with three transition events and the
   cleared lease triple — each chain anchored by its frozen 64-hex
   event-head fingerprint, the two distinct.
3. **Zero mutation.** The authorization-file/root-identity observation,
   the complete-row snapshot, and every port/provider counter compare
   exactly equal after the call: the composition wrote nothing,
   changed nothing, and performed no additional port, provider, or
   transport call.
4. **Result surface.** Exactly one fixed classification —
   `full_batch_audit_verified` — is appended to the combined mode's
   safe tuple; no path, root identity, digest, ref, payload byte,
   chain observation, fingerprint, proof, token, or error text ever
   leaves the task process.

Independently — after the writer/task process has exited — the existing
separate read-only SQLite subprocess reader keeps its embedded program
delivered on stdin (`python -`) with the unchanged `mode=ro` URI and
`PRAGMA query_only=ON` discipline and all of its existing checks
unchanged, and its program gained one additive section that re-proves
only the durable facts corresponding to the composition's database
scene: the leased RUNNING attempt-1 parent projection with no
completion, the complete two-unit spawn-attempt batch with distinct
unit and task ids in ordinal order, and the four-row spawn-completed
checkpoint head with no sequence-5 row. The reader emits one small
fixed facts object (parent status, parent attempt count, spawn unit
count, checkpoint head sequence); the table counts stay `[3, 7, 2, 4,
1]` before and after. The reader never opens the store and never reruns
the composition.

## Honest limitation

This is same-process proof over synthetic durable events and synthetic
publications inside one live task process. The composition's SQLite
snapshot and its later filesystem observations are sequential and
non-atomic — one completed snapshot fact plus N later independent
filesystem facts, never one simultaneous DB/FS state — exactly as the
frozen classification states, and no currentness, schedulability,
claimability, executability, success, or GREEN claim is made. The
post-exit reader verifies the corresponding durable facts on its own
but does not and cannot rerun the composition: opening a fresh
`CandidateStore` in a new process initializes/migrates and there is no
safe readonly entry, so cross-process composition-after-exit is
explicitly not claimed and not performed. The filesystem half of the
composition's proof (the publication chains beneath the private root)
is proven only inside the task process, bracketed by the
authorization-file and complete-row observers; the post-exit reader
contributes only the database facts.

## Safe Prefect result and subprocess boundaries

The Prefect result gains exactly one fixed classification appended to
the combined mode's safe tuple after the pre-START recovery sequence
(the fixed twenty-seven-field shape: the four 06K fields, the 06N
publication classification and preselected integer ordinal, and the
now twenty-one classification/identifier members); the two synthetic
child ids remain the only identifiers. No claim or reclaim token,
lease instant, receipt, command, event payload, fingerprint, chain
observation, path, root identity, digest, or raw row crosses the
Prefect result boundary; the full proof stays inside the task process.

The executor's bounded decode validates the fixed shape and the fixed
classifications before exposing the observation keys; the transport
guard pins the exact tuple length and the all-string tail. The frozen
closed static import allowlists gain only the one exact required path:
`trader.application.sidecar_prepare_spawn_audit` (branch-local, inside
the combined child-registration branch only, in both frozen guards). No
guard is weakened; the 06A–S acceptance evidence and the exact closed
allowlist shapes stay intact.

## Boundaries

This is a fixture characterization only (FIXTURE; no production
semantics). It adds no production module and changes no e1a/e1d/e1e2
audit, d4b2b1/d4b2b2b publication, D4C3/D4C7B/D4C7C/V3-02 kernel,
schema, migration, repository fence, registration, publication, claim,
START, lease, due-selection, scheduling, retry, provider, transport,
runtime, Agent, backend, dispatch, result, acceptance,
child-completion, parent-terminality, collector, D2 trusted-source
decision, V2, live database/data, cron, strategy, research, risk,
approval, or trading behavior. It reads no credential, opens no
repository data path beyond the run's own already-open isolated store
and its own initialized publication root, performs no
provider/transport/runtime call, simulates no authorization, and
creates no second full loopback Prefect lifecycle. No recovery,
restart, scheduler, Agent, provider execution, D2 decision, sequence-5
effect, or collector behavior is added or claimed.

## Implementation and review

- Initial implementation author: Claude Code (GLM), from the working
  tree at the exact base above on
  `codex/v3-06t-prefect-durable-sidecar-audit`
- Changed paths: `tests/fixtures/v3_06a_typed_sidecar_port_fixture.py`,
  `tests/test_v3_sidecar_prefect_poc.py`, and this ADR; nothing else
  (`tests/test_v3_sidecar_prepare_spawn_audit.py` untouched — the
  audited entries and their frozen signature guards are unchanged)
- Primary Codex review: **PASS** on the isolated working-tree diff at
  base `ed28a81bdcf1e0f9659368301f17df4d2ca02e6d`, after the local
  validation below. The diff stays within fixture/test/ADR scope, uses
  only the already-open isolated store's public read port, retains the
  post-exit read-only SQLite reader, and adds no production behavior.
- Independent Codex exact-head review: **PENDING** — a separate Codex
  context must review the final commit SHA; no self-approval is claimed
- Exact-head CI: **PENDING** — Codex to run and record `focused-tests`,
  `v3-characterization`, and `full-suite` on the reviewed head; merge
  remains gated on all passing and on Codex review PASS

## Validation

Local Linux validation used the isolated Ubuntu 24.04 WSL distribution
(Python 3.12.3), a fresh task-specific virtual environment, and the
independent remote-v3 clone. Bytecode output was directed to `/tmp` and
pytest's cache provider was disabled.

- `python -m py_compile` for the fixture and Prefect test module —
  passed.
- Ruff over both changed Python files — passed.
- Focused `pytest -q -p no:cacheprovider -rs` over
  `tests/test_v3_sidecar_prepare_spawn_audit.py`, the one combined
  06N–S Prefect lifecycle, both frozen fixture import/scope guards, and
  the embedded child-program honesty/stdin guards — **194 passed, 2
  skipped in 147.87 seconds**. The skips are the platform-scoped
  Windows durability refusal cases in the audit contract suite.
- `git diff --check` — passed.

Independent exact-head Codex review and exact-head Linux CI remain
pending. Before merge, `focused-tests`, `v3-characterization`, and
`full-suite` must all pass on the same independently reviewed final
commit SHA.
