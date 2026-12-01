# V3-06R: Prefect dispatch-intent boundary proof characterization

- Date: 2026-12-02
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base v3 SHA: 2fa2b58cf919c0225be7f9a7072188be5218861f
- Scope: fixture-only extension of the single combined 06N/06O/06P/06Q Prefect lifecycle
- Production disposition: none; the read-only C5D1 proof entry
  `prove_started_sidecar_child_dispatch_intent_boundary`, its frozen ADR
  `2026-10-22-v3-04v3d4c5d1-agent-dispatch-intent-foundation-adr.md`, and every
  predecessor contract remain unchanged

## Decision

Continue the existing one-cycle loopback Prefect scenario unchanged: the genuine
sequence-4 C4A/B/C/C4C2 completion and exact replay, both source-bound published
child inputs, the D4C2 atomic registration and exact replay, the one fixed-ordinal
child claimed and STARTED through D4C3/D4C4 with both exact replays, the C5B
lineage re-proof, the C5C STARTED-child projection, and the scheduled-sibling
fail-closed rejection are reused exactly as V3-06N/06O/06P/06Q committed them. No
second lifecycle exists.

One synthetic-input-only V3-06R branch joins that exact run, inside the same task
process, after the successful C5C selected-child projection and its
scheduled-sibling rejection. The branch invokes exactly the existing public C5D1
entry `prove_started_sidecar_child_dispatch_intent_boundary` with its six existing
arguments only — the already-open isolated V3 store, the explicit initialized
private publication root, the exact genuine completion, its exact durable parent
`DomainJob`, the exact d4c1-derived policy result of this run, and the one
selected truly RUNNING child's explicit job id. No profile, evidence, source,
verifier, token, fingerprint, or clock argument is passed; the one selected
RUNNING child is the fixed selected ordinal the 06P claim/START spent.

The proof's own time authority is exercised deterministically: the scenario's
synthetic lease is chronologically in the past relative to the real wall clock, so
the branch pins the module-private canonical-time seam
`_current_utc_instant` to one microsecond strictly inside the child's durable
synthetic lease expiry — exactly the focused C5D1 seam suite's existing freeze
technique — and restores the real seam immediately after the single call in a
`finally`. No system time and no production clock is altered. The freeze's
one-microsecond delta is bound through a branch-local alias: the same fixture
port function's 06M branch already binds `timedelta` as a function-local
import, so a bare-`timedelta` closure in the 06R branch would capture that
sibling branch's unassigned cell, and the proof's hostile-read handler would
normalize the raising seam read into its fixed boundary-clock rejection.

Inside the task process the branch demonstrates that the selected source, the
anchored event count, the current route/profile, and the live synthetic lease are
observable: the redacted proof's child id, occurrence id, unit ordinal, batch
count, anchored transition-event count (agreeing with the C5C projection),
attempt count, held-lease flag, exact durable lease expiry, original task-spec
digest, route fingerprint (equal to both the current
`derive_agent_route_snapshot(JUDGE_A_ROUTE_POLICY)` fingerprint and the projected
routed task's snapshot fingerprint), and approved `agent_profile_id` all agree
with the genuine durable facts. The proof's one missing-binding member must be
exactly `SidecarDispatchIntentMissingBinding.AUTHENTICATED_RUNTIME_PROFILE_EVIDENCE`,
and the fixed `SIDECAR_DISPATCH_INTENT_BLOCKED_TEXT` must name the two exact
missing V2b interfaces (`OpenClawRuntimeProfileEvidenceSource` and
`OpenClawRuntimeProfileEvidenceVerifier`, caller-injected). The exact persisted
trusted profile-evidence source remains undecided; nothing simulates its
existence, and no INTENT, pre-call marker, outcome/result handling, or
dispatch/authorize call is added.

## Exact proof and no-write evidence

The single C5D1 call is bracketed by the branch's existing read-only snapshot
contract, reused unchanged: complete row contents — not only counts — for the
isolated `jobs`, `job_transition_events`, `daily_review_sidecar_child_job_bindings`,
`daily_review_sidecar_checkpoints`, and C5B
`daily_review_sidecar_prepare_task_binding_evidence` tables, plus the table
counts, the full occurrence (its four-checkpoint prefix, so no sequence-5 row,
and its parent job), and both child jobs. Equal before/after snapshots prove no
count-preserving row rewrite and no evidence, job, event, binding, checkpoint,
sequence-5, or parent/child state mutation. The same bracket proves no extra
provider/transport/runtime invocation: both stub providers' spawn counters, both
C4C2 counting sources' call lists (copied before the call, fresh after), and
their append counters are unchanged across the call, and the existing post-branch
publication readback keeps asserting the unchanged prefix-4 checkpoint record,
parent facts, and bounded port/provider totals. The frozen time seam is restored
before any subsequent step.

## Safe Prefect result and subprocess boundaries

The Prefect result gains exactly one fixed classification — `proved` — appended
to the combined mode's safe tuple; the two synthetic child ids remain the only
identifiers. No proof object, lease instant, route fingerprint, profile id, task
digest, path, ref, token, or any route/task/evidence detail crosses the Prefect
result boundary; the full proof stays inside the task process.

The executor's bounded decode validates the fixed eighteen-field shape (all
strings except the preselected integer ordinal) and the fixed classification
before exposing one observation key; every other mode of the family never sees
the key. The existing separate read-only SQLite subprocess reader keeps its
embedded program delivered on stdin (`python -`) with query-only access and the
same fixed counts — the durable scene is unchanged by the proof, so its
`[3, 4, 2, 4, 1]` count proof and the fresh post-exit V3 reader's table counts
re-prove the zero-write fact across processes without modification.

The frozen closed static import allowlists gain only the one precise required
path: `trader.application.sidecar_child_dispatch_intent_boundary` joins the
fixture's exact trader-import allowlists (branch-local, inside the combined
child-registration branch only). No guard is weakened; the 06A–Q acceptance
evidence and the exact closed allowlist shapes stay intact.

## D2 not selected

This slice deliberately does not select or implement any persisted trusted
runtime-profile evidence source (the D2 trusted-source decision). The C5D1 frozen
ADR's blocked-write conditional stands unchanged: no durable first-dispatch INTENT
write capability exists, and the owner decision on where — and whether — the
authenticated current runtime-profile evidence binding is independently
re-readable at the intent transaction boundary remains open. The fixed blocked
report and the one frozen missing-binding member are the only statements this
characterization makes about that decision.

## Boundaries

This is a fixture characterization only (FIXTURE; no production semantics). It
adds no production module and changes no C5D1, C5C, C5B, D4C2/D4C3/D4C4, D1/D2
trusted-source selection, trust-authority, schema, migration, repository fence,
publication, registration, claim, START, scheduling, lease, runtime-time,
provider, Agent, dispatch, result, acceptance, child-completion,
parent-terminality, collector, V2, live database/data, cron, strategy, research,
risk, approval, or trading behavior. It reads no credential, opens no repository
data path, and creates no second full loopback Prefect lifecycle.

## Implementation and review

- Initial implementation author: Claude Code (GLM), from the working tree at the
  exact base above on `codex/v3-06r-prefect-dispatch-intent-boundary`
- Changed paths: `tests/fixtures/v3_06a_typed_sidecar_port_fixture.py`,
  `tests/test_v3_sidecar_prefect_poc.py`, and this ADR; nothing else
- Independent Codex review: **PASS** on the reviewed isolated working-tree diff.
  Codex will repeat the review on the exact pushed commit SHA; that SHA and the
  resulting review evidence must be recorded by the PR review before merge.
- Exact-head CI: PENDING — Codex to run and record `focused-tests`,
  `v3-characterization`, and `full-suite` on the final reviewed head; merge
  remains gated on all passing

## Validation

Local validation used Python 3.12.3 and the CI Prefect extra (`prefect==3.8.8`,
`pydocket==0.27.1`, `sqlalchemy==2.0.44`) in a fresh Linux virtual environment.
The environment was isolated from the repository and will be removed after
validation.

- `python -m py_compile tests/fixtures/v3_06a_typed_sidecar_port_fixture.py tests/test_v3_sidecar_prefect_poc.py tests/test_v3_sidecar_child_dispatch_intent_boundary.py` — passed.
- `ruff check tests/fixtures/v3_06a_typed_sidecar_port_fixture.py tests/test_v3_sidecar_prefect_poc.py tests/test_v3_sidecar_child_dispatch_intent_boundary.py` — passed.
- `git diff --check` — passed.
- `pytest -q tests/test_v3_sidecar_child_dispatch_intent_boundary.py tests/test_v3_sidecar_prefect_poc.py::test_v3_06a_fixture_module_boundary_is_frozen tests/test_v3_sidecar_prefect_poc.py::test_v3_06b_fixture_boundary_is_frozen tests/test_v3_sidecar_prefect_poc.py::test_v3_06a_child_program_literals_stay_honest tests/test_v3_sidecar_prefect_poc.py::test_v3_06a_child_program_travels_on_stdin_not_argv tests/test_v3_sidecar_prefect_poc.py::test_v3_06n_06o_06p_prefect_claims_and_starts_one_registered_child` — **29 passed in 74.36 seconds**; combined lifecycle wall time **75.322 seconds**.

No local full-suite run was attempted. Exact-head Linux CI remains required:
`focused-tests`, `v3-characterization`, and `full-suite` must all pass on the
same reviewed commit SHA before merge.
