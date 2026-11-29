# V3-06L: Prefect child-job-spec projection characterization

Date: 2026-11-29
Parent: V3-06K / issue #143, following the #181 handoff.
Base: `a2cd362f2e54a7e063137eb573f72f9baca757ce`.

## Decision

Extend only the isolated V3 Prefect characterization fixture and its
independent-reader regression — no production module, c4c2/c4d1
contract, V2 surface, or CI/runner setting changes. Two new port modes
reuse the complete V3-06K accepted/rejected chains inside the existing
dedicated 06G flow and its sole task, then pass the same in-process
genuine current-parent-fenced sequence-4 COMMITTED result — or the
typed zero-write blocked result of the exact V3-06J mixed inventory —
straight to the unchanged real c4d1 pure projector
`project_sidecar_child_job_specs`:

- `spawn_completion_projection` proves exactly two strict ordered
  prospective specifications, one per canonical c4a descriptor unit in
  one-based ordinal order, each binding the exact occurrence, parent
  identity/fingerprint, descriptor, inventory, c4b3b terminal proof,
  justified accepted external handle (the two distinct fixed synthetic
  handles), and the complete sequence-4 checkpoint, with two distinct
  independently content-addressed prospective `JobIdentity` values
  under the fixed child job type. The projector is then independently
  called on the actual same-request C4C2 replay result — never another
  spawn — and must return the identical safe specification semantics.
  One separate in-memory counter counts the projector calls as
  evidence deliberately distinct from the two C4C2 counting ports that
  count `complete_spawn`'s own port IO; projecting adds no checkpoint,
  repository read or write, job, binding, schedule, lease/claim, or
  sequence-5 row (the counting ports, stub counters, and fresh strict
  readbacks stay exactly at their post-C4C2 values).
- `spawn_completion_projection_rejected` reuses the exact V3-06K
  mixed-rejected fixture: the unchanged projector alone fail-closed
  rejects the genuine typed blocked result with the fixed value-free
  not-genuine message its genuine committed-result handoff produces
  for every zero-write disposition — no specification exists and no new effect
  of any kind appears. The rejected path is never portrayed as
  successful; Prefect COMPLETED is operational evidence only.

## Process and persistence boundary

All typed values, proofs, capabilities, the inventory, the completion
results, the projector inputs, and the full projected specification
values stay in the fixture task process. The Prefect result is only
the fixed seven-string summary: the four 06K fields (the C4C2
disposition value, the committed sequence-4 checkpoint id and semantic
fingerprint or the two fixed absent literals on the rejected row, and
the gated inventory id) plus the fixed projection classification and
the two derived spec ids (the two fixed absent literals on the rejected
row). Prefect state is never business authority. The executor observes
that tuple through one bounded client read plus the bounded read-only
unit/authorization discovery join (the 06H discipline). The independent
child reader reopens the isolated V3 store and strictly verifies the
checkpoint prefix, the unique parent DomainJob with its exact
attempt/lease facts, both pre-existing unit/outcome bindings with the
two distinct fixed handles, and — through its own read-only table
counts — the absence of child DomainJobs and bindings, schedule,
lease/claim, sequence 5, publication, COLLECT, Agent/result processing,
and production wiring.

## Validation target

Focused V3-06L characterization plus regressions for V3-06A/B/C and
V3-06G/H/I/J/K; Linux CI characterization and focused tests, followed
by the full Linux suite on the reviewed final SHA.

## Codex review

Primary Codex review: PASS on the corrected local diff. The independent
read-only review of committed SHA
`0c9f6f290af04bc76a610d9b2d9b4b02a96a5a38` found one blocking scope
issue (R1): `_spawn_provider_outcome_once` imported
`trader.application.sidecar_child_job_spec` unconditionally at
function entry, so the existing non-06L modes loaded the new C4D1
dependency. The correction moves that exact import into the 06L-only
projection branch, so only the two new modes load it; the pure C4D1
projector logic and every earlier scenario are unchanged.
Independent read-only Codex review: PASS on corrected commit
`b22a2e12ecaac590e273d9686f8e407c4eb55c83` against base
`a2cd362f2e54a7e063137eb573f72f9baca757ce`.

The corrected commit's focused 06L accepted and rejected scenarios
passed (2 tests); static import/boundary guards passed (9 tests), Ruff
passed on the changed Python files, and `git diff --check` was clean.
The earlier focused validation also passed the 06A/B/C and 06G/H/J/K
regressions, the C4D1/C4C2 suites, the repository sidecar guard, and
the exact child-program compile guard. Linux CI characterization and
the full Linux suite remain required on the final reviewed commit SHA.
The implementer does not self-approve.
