# V3-07C: fixture-only sidecar schedule API-boundary — pinned handler-only cleanup characterization

Status: **FIXTURE — adds one deterministic Linux-only fixture scenario (one new independent test-owned probe file with two child modes), three narrow added static guard tests, and this ADR only; no production, schema, CI, runner, runtime, dependency, or configuration change; the frozen 05E3/07A/07B helper and every existing 05E3/07A/07B guard and assertion are untouched; validation, review, and merge outcomes are owned by Codex and tracked in the PR and issue handoffs — the Codex local validation record below records the local checks only, and no CI, independent-review, or merge outcome is recorded here as passed**
Date: 2026-12-03
Parent / semantic ledger: #143 / #181 (FIXTURE disposition; no ledger item is resolved or advanced)
Implementation base: the `codex/v3-07c-sidecar-schedule-api-boundary-fixture` working checkout of `v3` at `8564d93` (the V3-07B characterization); sole merge target: `v3`
Implementation author: Claude Code, using the operator-configured model (no model override)
Changed paths: `tests/v3_07c_sidecar_schedule_api_boundary_probe.py` (NEW independent test-owned probe: `api-boundary` and `reader-07c` child modes; loads the frozen 05E3/07A/07B helper from its exact source path only to reuse its intact process protections verbatim — never editing it and never broadening its capabilities), `tests/test_v3_05e3_prefect_scheduler.py` (one added scenario test, three added narrow static guard tests, and added helpers/constants; the existing 05E3, V3-07A, and V3-07B tests and their assertions are untouched), and this ADR

## Decision

Record, as a controlled deterministic fixture, exactly one pinned Prefect
3.8.8 handler-only observation: calling the genuine in-process API
handler `prefect.server.api.deployments.update_deployment_schedule`
**exactly once** — with one exact synthetic deployment id, one exact
synthetic schedule id, one typed `DeploymentScheduleUpdate(active=False)`
action, and a fresh temporary SQLite Prefect DB interface (no HTTP, no
ASGI, no TestClient, no server, no scheduler, no Docket, no Worker, no
task or flow execution, no clock faking, no sleeps) — the handler's own
cleanup call **deleted exactly the two eligible flow-run rows of the
updated deployment**: the named schedule's future auto-scheduled
`SCHEDULED` `run_count=0` row **and** the second schedule's equivalent
row (the measured cleanup scope is **deployment-wide** even though only
one schedule was updated), while the same deployment's hand-created
manual future row, its past auto-scheduled row, and its
`AwaitingConcurrencySlot` non-eligible control row survived
byte-identically on every fixed allow-listed field, and the other
deployment's eligible row was fully protected. The typed action's
`active` committed on the exact named schedule only (its flag flipped
true → false; the second schedule of the same deployment and the other
deployment's schedule kept theirs). Nothing more.

This is the API-layer analogue the prior slices explicitly left open:
V3-07A and V3-07B proved the **models-layer**
`update_deployment_schedule` updates fields only and never deletes a
run; this slice distinguishes the **API handler** path, whose
transaction additionally calls `_delete_scheduled_runs` — and the
deletion is performed by the handler's own cleanup call inside the
handler's own bounded transaction. Neither the probe nor the test ever
calls a deletion entry point or issues DELETE SQL (structurally
guarded by a new static test).

## Pinned Prefect evidence basis (exact source)

PrefectHQ/prefect tag `3.8.8` is exact source commit
`b73b09dc3699489c799dbb40ac5ed2da459e391c` (verified for the prior
slices; all permalinks below stay pinned to that exact SHA):

- <https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/api/deployments.py>
  — the handler `update_deployment_schedule` opens
  `db.session_context(begin_transaction=True)`, reads the deployment
  (raising `HTTPException(404)` if absent), applies the models-layer
  update scoped by the exact deployment and schedule ids (raising 404
  when no row updated), and **then, inside the same transaction, calls
  `models.deployments._delete_scheduled_runs(session=session,
  deployment_id=deployment_id, auto_scheduled_only=True,
  future_only=True)`** with no schedule id at all. The pinned FastAPI
  route decorator returns the original function, so the module
  attribute is the raw coroutine function and is directly awaitable
  in-process with explicit keyword arguments — the exact seam this
  fixture calls once.
- <https://github.com/PrefectHQ/prefect/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/models/deployments.py>
  — `_delete_scheduled_runs` executes one `sa.delete(db.FlowRun)`
  whose WHERE clause is exactly:
  `deployment_id == <deployment id>` AND
  `state_type == StateType.SCHEDULED` AND
  `state_name != "AwaitingConcurrencySlot"` AND
  `run_count == 0`, plus (for this handler's flags)
  `auto_scheduled IS TRUE` and `next_scheduled_start_time > now("UTC")`.
  **This is the exact measured cleanup predicate**, and it is scoped
  by deployment id only — never by schedule id or `created_by`.
- <https://github.com/PrefectHQ/prefect/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/schemas/states.py>
  — `AwaitingConcurrencySlot` is a `StateType.SCHEDULED` state whose
  derived/assigned `name` is exactly `"AwaitingConcurrencySlot"` (and
  a plain SCHEDULED state's derived default name is `"Scheduled"`),
  which is why the fixture's control row carries
  `state_type="SCHEDULED"` with `state_name="AwaitingConcurrencySlot"`
  and is excluded by the predicate's `state_name !=` clause.
- <https://github.com/PrefectHQ/prefect/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/schemas/actions.py>
  — the typed action's dump (`model_dump(exclude_none=True,
  exclude={"replaces"})` for `DeploymentScheduleUpdate(active=False)`)
  is exactly the fields `active` and `parameters` (the action's
  non-None empty `parameters` default riding along), the same pinned
  dump already frozen for V3-07A/07B.

## Import containment of the API module (the boundary this slice adds)

Importing `prefect.server.api.deployments` adds, beyond the module
families the frozen 05E3/07A/07B children already import
(`prefect.server.models.*`, `prefect.server.schemas.*`,
`prefect.server.database.*`), exactly these API-layer modules:
`prefect.server.api.dependencies`, `prefect.server.api.validation`,
`prefect.server.api.workers`, `prefect.server.utilities.server`, and
`prefect._internal.compatibility.starlette` — each verified at the
pinned SHA to contain only definitions (functions, classes, and the
router object constructed as an in-memory data structure); none starts
a service, listener, thread, or uvicorn server at import time, and
none writes any configuration. Crucially, no module of that direct
chain imports `prefect.server.api.server` (the ASGI app) or
`prefect.server.api.background_workers` — the serving surfaces import
the routers, never the reverse — and the probe fails closed on both at
runtime (the frozen `FORBIDDEN_MODULES` check) in addition to the
parent's new static guard, so a future pinned window that changed this
would fail the scenario rather than silently import a serving surface.
The child installs the frozen fail-closed network guard
(refused connect/bind/listen plus the refused socket audit events)
**before** the first Prefect import, so even a hypothetical
import-time bind/listen attempt would fail closed and be recorded;
the child additionally records that no non-daemon straggler thread
exists at exit. If a future pinned window made this import
uncontainable, the probe fails closed rather than bypassing the guard.

One further fail-closed runtime safety observation sits beyond the
frozen forbidden-module set: after the Prefect imports and the single
handler execution, the child checks that no module named
`prefect.server.services` and no `prefect.server.services.*` submodule
is present in its `sys.modules` at all (unlike the frozen 05E3/07A/07B
children, which deliberately import the pinned scheduler). The
observation is reduced to the single boolean
`prefect_service_modules_absent` — never a module-name list — and
asserted true inside the child, so a future pinned window whose
handler import chain pulled in a service module fails this scenario
closed rather than bypassing the check; the parent test re-asserts
the same boolean.

## Exact stages and evidence the fixture asserts

Every item below is an assertion in the added test
(`test_pinned_api_handler_schedule_update_deletes_only_eligible_future_auto_runs`)
or in its isolated child, against the unchanged pinned seams:

1. **Boundary stage**: the exact 05E3 child boundary — fresh OS temp
   root outside the checkout (path-separation asserted pre-launch on
   resolved paths with fixed labels only), the frozen test profile
   with no API/database/cloud URL, an empty isolated cwd, the
   credential-scrubbed minimal allowlisted environment, and the exact
   twelve-name pin set (verified inside the child and reduced to the
   pin NAMES plus one boolean) — all before the first Prefect import,
   under the frozen fail-closed network guard, with interpreter
   identity (`sys.version`) asserted at both child boundaries.
2. **Fixture stage** (one explicit bounded transaction, direct ORM
   rows only — no model layer, no events client, no endpoint, no
   scheduler): one synthetic flow; the target deployment (unpaused)
   carrying the named schedule (initially active) and one second
   schedule (active); one other deployment (unpaused) with its own
   schedule; and six synthetic flow-run rows with explicit synthetic
   UUIDs — two eligible future auto-scheduled `SCHEDULED`
   `run_count=0` rows attributed (pinned scheduler attribution,
   `created_by` type `SCHEDULE` with the owning schedule id) to the
   two target-deployment schedules, one hand-created manual future row
   (no attribution, `auto_scheduled` false), one past auto-scheduled
   row (the same shape but `next_scheduled_start_time` 2000-01-01
   UTC), one `AwaitingConcurrencySlot` control row (future, auto,
   `run_count=0`, `state_type` `SCHEDULED`,
   `state_name` `AwaitingConcurrencySlot`), and the other deployment's
   eligible row. All timestamps are explicit UTC constants (2100-01-01
   future / 2000-01-01 past) carried identically in
   `expected_start_time` and `next_scheduled_start_time` — the
   `future_only` comparison against the real wall clock needs no clock
   faking or sleep. Store counts: one flow, two deployments, three
   schedules, six flow runs, zero task runs.
3. **Pre-state stage**: the bounded complete pre-state over the exact
   owner scope — every flow-run row of the fresh store (which holds
   only the fixture), read through a fresh session and projected to
   the fixed allow-listed field set (identifiers, schedule
   attribution, state type and name, run count, auto-scheduling, and
   the UTC scheduled timestamp), asserted equal to the six rows fully
   determined by the frozen constants; the three schedule active
   flags read back all true; the read-only SQLite store counts equal
   the frozen fixture shape.
4. **Single handler invocation**: handler identity asserted fail-closed
   first (`__module__` exactly `prefect.server.api.deployments`,
   `__qualname__` exactly `update_deployment_schedule`, and a genuine
   coroutine function), the typed action constructed and its pinned
   dump fields asserted (`["active", "parameters"]`), then exactly ONE
   call — `deployment_api.update_deployment_schedule(deployment_id=
   <target>, schedule_id=<named>, schedule=action, db=db)` — the only
   `update_deployment_schedule` call site anywhere in the probe
   (structurally guarded), returning `None` (the pinned 204 handler's
   no-content success). The handler opens its own transaction; the
   probe holds no transaction around it and issues no other write.
5. **Post-state stage**: exactly the two eligible target-deployment
   rows are gone (the per-row delta equals their two synthetic ids);
   every surviving row is byte-identical on the whole fixed
   allow-listed field set (manual future, past auto,
   `AwaitingConcurrencySlot`, other deployment); the store counts went
   six → four with nothing else changed; the named schedule's flag
   reads back false while the second schedule's and the other
   deployment's stay true.
6. **Reader stage**: a fresh read-only reader child (standard library
   plus the frozen helper's guard/allowlist only — never imports
   Prefect) re-reads the store through a read-only SQLite URI and
   returns exactly the fixed allow-listed fields for the four
   surviving rows, the three schedule flags, and the two store counts;
   the probe asserts the reader's rows equal its own pre-reader
   observation field-for-field and the counts are identical before and
   after the read. This parent then re-reads the store independently
   (read-only SQLite) and agrees with both children on every row field
   and flag — three independent observers of the endpoint state.
7. **Safe-output discipline** (the shared 07A/07B mode): only
   synthetic ids, counts, booleans, fixed labels, state names, UTC
   timestamps, the interpreter version, and safe exception classes
   reach any output surface; the parent scans the child's whole
   emitted surface for the temp-root and parent temp paths, the SQLite
   URL prefix, the two ISO-8601 timer pin values, the fixture secret,
   and the semantic `GREEN` token; failure reporting carries only the
   exact return code with its signal note, a fixed stage label, and
   the safe exception class.
8. **Resource closure**: the engine is disposed, the retained event
   loop is proven closed with its bounded cancellation cleanup
   recorded, no non-daemon straggler thread exists, the network guard
   record is empty, the events-client constructor trap held (never
   instantiated), no forbidden serving module was even imported, no
   `prefect.server.services` module of any kind was even imported
   (the boolean `prefect_service_modules_absent`, asserted in-child
   and re-asserted by the parent), and the temporary root is removed
   within a finite monotonic bound — before the parent's independent
   reads are asserted.
9. The existing 05E3 DomainJob/checkpoint-prefix/semantic-sentinel
   snapshots stay byte/value-identical around this scenario too, and
   the existing 05E3, V3-07A, and V3-07B tests are unchanged.

Added static guards (narrow, additive, over the NEW probe file only —
the existing no-API-import and no-delete guards over the frozen helper
stay byte-identical and keep applying to it): (a) the probe's
module-level imports are standard library only, every Prefect import
is deferred inside function bodies, the ONLY `prefect.server.api`
module imported anywhere in it is exactly
`prefect.server.api.deployments`, and the `trader` package is never
imported; (b) exactly one `update_deployment_schedule` call site
exists in the probe, no call anywhere invokes a deletion entry point
(`_delete_scheduled_runs` and its wrappers, `session.delete`, or any
`delete*` schedule function), and no SQL string it executes carries a
DELETE statement; (c) the frozen 07C constants (marks, handler names,
fixture identity, all twelve synthetic UUIDs, the two boundary
timestamps, state-name spellings, both store-shape observation points,
and the reader field/count allow-lists) are drift-guarded.

## Deliberate omission: the mismatched-ID negative boundary

A mismatched deployment/schedule (or nonexistent-id) negative
boundary is **omitted and not claimed**: observing the handler's 404
path would require a second handler invocation, and this slice's
contract is a single real handler invocation with a single typed
action. No unsafe entrance, time trick, or extra invocation was added
to approximate it; the pinned source facts above (the handler's two
404 raises before its cleanup call) remain source-read evidence only,
not runtime evidence from this fixture.

## Prefect operational truth vs domain truth

Everything above is Prefect **operational** state in an isolated
temporary SQLite store: schedule rows and flow-run rows. Deletion of a
`SCHEDULED` row is the removal of a not-yet-started operational
record; it is not the cancellation of any executing work — nothing
ever executed. No DomainJob, candidate, checkpoint, approval, trade,
execution result, or semantic outcome is created, implied, or claimed;
the fixture DomainJob/checkpoint sentinels are snapshotted
byte-identically around the scenario, no semantic `GREEN` claim is
made, and no Prefect operational state may create, mutate, infer, or
promote business truth.

## Explicit limits — test-only operational scope

The claim is exactly: **in this bounded synthetic fixture, the pinned
API handler's own cleanup deleted exactly the target deployment's two
eligible future auto-scheduled rows (deployment-wide scope, both
schedules' rows) and preserved the manual, past,
AwaitingConcurrencySlot, and other-deployment rows, with the typed
action committing on the named schedule only.** Explicitly outside
this slice and unclaimed:

- **No cancellation of already-running work** — nothing here cancels,
  terminates, or expires any RUNNING or started run; the
  started/attempted (`run_count > 0`) predicate class was NOT
  exercised at all (the `AwaitingConcurrencySlot` row is the exercised
  non-eligible control), so the `run_count == 0` clause is measured
  only through its zero side.
- **No recovery, D2 dispatch, C6A, production switch, migration, or
  runtime claim** — none of those passed, none are evidenced, and
  nothing here authorizes any of them; no sidecar runbook, cutover,
  or dispatch step is approved or proven.
- **No cadence, loop-timing, readiness, or production claim** — the
  scenario runs no scheduler at all, so no scheduling cadence fact is
  touched; the explicit 2100/2000 UTC constants are frozen fixture
  bounds, not SLAs.
- The HTTP/ASGI/TestClient/server request path (route parsing,
  dependency injection, response serialization, status-code mapping)
  — the handler coroutine was called in-process, so only its body's
  behavior is observed.
- Paused deployments, `max_scheduled_runs`, started/attempted
  (`run_count > 0`) row classes, concurrent transactions, other
  DB backends, and the handler's 404 branches (see the omission
  above).
- The scenario is Linux-only and was not executed by the implementer;
  Windows skips are not Linux runtime evidence. Codex owns the bounded
  Linux focused validation, the guards, Ruff/compile/diff checks, and
  independent review; the local results Codex recorded for those checks
  are listed in the validation record below, and no CI,
  independent-review, or merge outcome is recorded here as passed.

## Frozen scope

Changed paths are exactly `tests/v3_07c_sidecar_schedule_api_boundary_probe.py`
(new independent probe with the `api-boundary` and `reader-07c` child
modes, reusing the frozen helper's intact process protections from
its exact source path), `tests/test_v3_05e3_prefect_scheduler.py`
(one added scenario test, three added static guard tests, added
helpers and constants; the existing 05E3, V3-07A, and V3-07B tests and
their assertions are untouched), and this ADR. No production source,
CI, runner, timeout, dependency pin, schema, workflow, strategy,
business budget, prompt workaround, D2, or production cutover change
was made; the implementer ran no tests, no Ruff, no probe execution,
and no state-changing git operation (the working-tree diff only, plus
read-only source inspection of the pinned upstream files cited above)
— validation, review, and merge belong to Codex.

## Codex local validation record

Codex recorded the following local results on this working tree:

- The new scenario test
  (`test_pinned_api_handler_schedule_update_deletes_only_eligible_future_auto_runs`)
  passed: **1 passed, 19 deselected, 16.87 s** — the latest run, after
  the service-module fail-closed guard was added.
- The relevant frozen 05E3/07A/07B scenarios and the new static guard
  selection passed on the same final code tree: **10 passed, 10
  deselected, 55.62 s**.
- Ruff passed on `tests/test_v3_05e3_prefect_scheduler.py` and
  `tests/v3_07c_sidecar_schedule_api_boundary_probe.py`.
- Both Python files compiled in memory.
- `git diff --check` passed; the frozen
  `tests/v3_05e3_prefect_scheduler_probe.py` is byte-identical to
  base.

Explicitly not recorded here: the full repository suite was not
repeated; the required exact-head PR CI run and merge remain pending.
The final exact-SHA Codex review disposition and the exact-head CI
and merge results will be recorded in the PR and the #143/#181
handoffs. No CI, independent-review, or merge outcome is recorded
here as passed.
