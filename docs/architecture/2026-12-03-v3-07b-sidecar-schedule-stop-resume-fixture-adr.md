# V3-07B: fixture-only sidecar schedule stop and resume — pinned model same-schedule deactivation/reactivation characterization

Status: **FIXTURE — adds one deterministic Linux-only fixture scenario (two new child modes of the existing 05E3 harness), one narrow added static guard test, and this ADR only; no production, schema, CI, runtime, dependency, or configuration change; validation, review, and merge outcomes are owned by Codex and tracked in the PR and issue handoffs — Codex independent review PASS; exact-head CI and merge remain pending**
Date: 2026-12-03
Parent / semantic ledger: #143 / #181 (FIXTURE disposition; no ledger item is resolved or advanced)
Implementation base: the `codex/v3-07b-sidecar-schedule-stop-resume-fixture` working checkout of `v3` at `23ca804` (the V3-07A characterization); sole merge target: `v3`
Implementation author: Claude Code, using the operator-configured model (no model override)
Changed paths: `tests/v3_05e3_prefect_scheduler_probe.py` (two added child modes — `stop-resume` and `reader-stop-resume` — plus behavior-preserving reuse refactors: the multi-cycle queue/worker-window/observer/evidence machinery of the V3-07A scenario hoisted into one shared harness class now used by both V3-07 scenarios, with the 05E3 probe body untouched; the safe-output reader child core and the safe-output reader phase shared by both scenarios through explicit parameters that leave every V3-07A operation, order, payload key, and assertion identical), `tests/test_v3_05e3_prefect_scheduler.py` (one added scenario test, one added narrow static guard test, and added helpers/constants; the existing 05E3 and V3-07A tests and their assertions are untouched), and this ADR

## Decision

Record, as a controlled deterministic fixture, exactly one pinned Prefect
3.8.8 stop-and-resume observation: after the pinned **model-layer**
`update_deployment_schedule` flips the ONE fixed UTC cron schedule of
one unpaused synthetic deployment from `active=True` to `active=False`
with a typed `DeploymentScheduleUpdate(active=False)` inside one
explicit bounded transaction (read back `False`), **one bounded
scheduler cycle that genuinely entered the raw pinned
`schedule_deployments` function exactly once materialized no flow-run
row at all — no new row, no row attributed to this schedule, zero
task-run rows; after a separate explicit bounded transaction
reactivated the SAME schedule ID with a typed
`DeploymentScheduleUpdate(active=True)` (read back `True`), the
identical bounded cycle — same resolved settings, same eligible
schedule shape — materialized exactly one fresh future `SCHEDULED` row
attributed to that same schedule ID (`created_by` type `SCHEDULE`,
`auto_scheduled` true).** Nothing more.

The scenario is the existing V3-05E3 harness with its exact isolation
contract (Linux-only, fresh OS temp root outside the checkout, empty
isolated cwd, scrubbed minimal allowlisted environment at every process
boundary, credential-scrub fail-closed, pinned settings, fail-closed
network guard, direct-ORM fixture creation, events-client constructor
trap, retained and provably closed resources) plus one new probe mode
and one new read-only reader mode, both under the same safe-output mode
introduced for V3-07A: only allowlisted environment variable NAMES and
booleans (the exact pin contract held, the API URL unset, the DB URL
the expected temp SQLite URL, cwd isolated), the interpreter version,
fixed stage labels, and safe exception classes reach any output
surface — never an environment value, filesystem path, traceback, raw
child stream, business payload, or logs. The raw pinned
`prefect.server.services.scheduler.schedule_deployments` function runs
exactly twice — each cycle the only Docket-registered task of exactly
one retained `Worker(concurrency=1, schedule_automatic_tasks=False)`
bounded by one retained `run_at_most({key: 1})` task on
`Docket(url="memory://")` — once between the deactivation and the
reactivation, once after it. No control run, schedule, or row is
inserted: the resumed cycle itself is the paired comparison. No run is
ever deleted, no flow is started, no task is dispatched or executed, no
terminal success is fabricated, no API server/listener, Prefect events
client, service loop, external network, production sidecar, or actual
flow/task execution is involved, and the existing 05E3 and V3-07A
scenarios and their assertions are preserved unchanged.

## Why the paired stages exclude the three null explanations

The inactive-stage zero is claimed only because the schedule was
inactive, and the paired evidence rules out the three alternative
explanations structurally:

- **Deduplication**: at the inactive stage the store provably contained
  zero `flow_run` rows (the read-only SQLite stage counts at the
  fixture, deactivation, and inactive-cycle observation points, plus
  the in-child ORM read of the full `flow_run` table returning an
  empty list). With no row of any kind in existence, no
  idempotency-key conflict (`scheduled <deployment id> <schedule id>
  <date>`) could have suppressed an insert — there was nothing to
  deduplicate against.
- **Exhausted scheduler quota**: the seven scheduler controls are
  pinned and re-asserted resolved (`min_runs=1`, `max_runs=1`,
  `min/max_scheduled_time` `PT0S`/`PT5M`, both batch sizes `1`, loop
  `3600 s`) both at child start and at each genuine function entry in
  both cycles. The resumed cycle produced its row under the identical
  quota, so the quota was not exhausted at the inactive stage.
- **Absent eligible time window**: the once-per-minute UTC cron
  (`* * * * *`, UTC, `day_or=True`) and the PT0S/PT5M scheduling
  window are identical across both cycles, and the schedule row's full
  stored shape (cron, timezone, `day_or`, slug, `max_scheduled_runs`)
  is proven byte-identical to the fixture's shape after both flips.
  The resumed row's `scheduled_time` lies strictly after the resumed
  cycle's own pre-start snapshot and within the frozen 120 s bound,
  proving an eligible next occurrence existed under that identical
  window shape — so the inactive-stage zero cannot be an absent window.

## Pinned Prefect evidence basis (exact source)

PrefectHQ/prefect tag `3.8.8` is exact source commit
`b73b09dc3699489c799dbb40ac5ed2da459e391c` (verified: the tag ref
resolves to that commit SHA). All permalinks below are pinned to that
exact SHA — the same three seams already recorded for V3-07A:

- <https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/services/scheduler.py>
  — active-schedule selection uses
  `DeploymentSchedule.active.is_(True)` in the deployments-to-schedule
  query, and `_generate_scheduled_flow_runs` reads only schedules
  filtered `DeploymentScheduleFilterActive(eq_=True)`, attributing each
  generated row through
  `created_by = {"id": <schedule id>, "type": "SCHEDULE"}` with the
  per-run idempotency key `scheduled <deployment id> <schedule id>
  <date>`. A deployment whose single schedule is inactive is not
  selected at all; when that same schedule is active again, the
  identical selection, window, and attribution apply.
- <https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/models/deployments.py>
  — `update_deployment_schedule` scopes its `UPDATE` by the exact
  `DeploymentSchedule.id == deployment_schedule_id` AND
  `DeploymentSchedule.deployment_id == deployment_id`, applies only the
  fields dumped from the typed action
  (`model_dump(exclude_none=True, exclude={"replaces"})`; for
  `DeploymentScheduleUpdate(active=...)` that is the `active` field and
  the pinned action's empty `parameters` default), and returns
  `result.rowcount > 0`. It constructs no events client. Run insertion
  on the scheduler path is insert-only
  (`insert ... on_conflict_do_nothing` on the unique-upsert columns).
- <https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/api/deployments.py>
  — the API handler `update_deployment_schedule` calls the same model
  function and then, inside the same transaction,
  `_delete_scheduled_runs(auto_scheduled_only=True, future_only=True)`.
  **This slice never calls the API handler; that future-run cleanup is
  explicitly outside its evidence.** (This also means the fixture does
  not observe API-path deletion of the pre-existing scheduled run on
  deactivation — deliberately: this scenario creates no run before its
  deactivation, so nothing exists to delete, and no deletion semantic
  is claimed either way.)

The typed action is pinned at
<https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/schemas/actions.py>
(`DeploymentScheduleUpdate`, whose only semantically intended field is
`active`; because the action's `parameters` field is a non-None
`default_factory=dict`, the pinned dump submits exactly the fields
`active` and `parameters` — the empty default riding along).

## Exact stages and evidence the fixture asserts

Every item below is an assertion in the added test
(`test_pinned_model_schedule_stop_and_resume_same_schedule_id`) or in
its isolated child, against the unchanged pinned seams:

1. **Fixture stage**: one synthetic flow, one unpaused synthetic
   deployment, and ONE fixed UTC cron schedule (`* * * * *`, UTC,
   `day_or=True`) with exact synthetic IDs — created `active=True`,
   with the stored `parameters` value pinned empty, and no other
   schedule of any kind. Store counts: one flow, one deployment, ONE
   schedule, zero flow runs, zero task runs. The initial read-back
   observes `active=True` and records the schedule's full stored shape
   (kept in-process).
2. **Deactivation stage** (one explicit bounded transaction,
   `session_context(begin_transaction=True)`): the exact
   `prefect.server.models.deployments.update_deployment_schedule` with
   a typed `DeploymentScheduleUpdate(active=False)` scoped to the exact
   deployment and schedule IDs, reporting a row updated. The submitted
   update-value fields are recorded from the exact pinned dump of the
   action: `["active", "parameters"]` (the action's non-None empty
   `parameters` default rides along beside `active`; `schedule`,
   `max_scheduled_runs`, `slug` are None-optional and dropped,
   `replaces` excluded outright). The flag is read back `False` through
   a fresh session before any cycle runs; the stored `parameters` value
   is proven value-identical (empty) across the transition — asserted
   and recorded as a single boolean only, never as the mapping itself.
   No row count changes.
3. **Inactive-stage bounded cycle** (the exact 05E3 seam: raw pinned
   function registered alone after recording and clearing Docket's
   three built-ins, one explicit enqueue with a recorded queued key and
   `SCHEDULED` disposition, one retained
   `Worker(concurrency=1, schedule_automatic_tasks=False)` bounded by
   one `run_at_most({key: 1})`): exactly one genuine scheduler function
   entry (code-object-scoped `PY_START`, await-resumes recorded via
   `PY_RESUME` and never counted) with the exact expected resolved
   settings — and the store still holds ZERO `flow_run` rows (read-only
   SQLite counts) and the full `flow_run` ORM read returns an empty
   list, so zero rows attributed to this schedule and zero `task_run`
   rows. This is the scenario's zero.
4. **Reactivation stage** (a SEPARATE explicit bounded transaction):
   the same pinned model function with a typed
   `DeploymentScheduleUpdate(active=True)` scoped to the SAME exact
   schedule ID, reporting a row updated; the same pinned dump fields;
   the flag read back `True`; the stored `parameters` value again
   value-identical (empty) as a boolean only; and the schedule row's
   full stored shape byte-identical to the fixture's (recorded as one
   boolean only). No row count changes.
5. **Resumed bounded cycle** (a fresh enqueue with a distinct queued
   key, a second identically bounded worker window, identical resolved
   settings): exactly one further genuine scheduler function entry —
   exactly two across the whole scenario — and exactly one fresh
   persisted future `SCHEDULED` flow run attributed to that same
   schedule ID (`created_by.type == "SCHEDULE"`,
   `created_by.id == schedule id`, `auto_scheduled` true, UTC timestamp
   strictly after this cycle's own pre-start snapshot and within the
   frozen 120 s bound).
6. **Endpoint store shape**: exactly one `flow_run` row and zero
   `task_run` rows; exactly one `deployment_schedule` row at every
   observation point (five in total: fixture, after deactivation,
   after the inactive cycle, after reactivation, after the resumed
   cycle); no surviving queued or runnable successor inside the bounded
   post-close window (invocations stay at two, rows at one).
7. **A fresh read-only reader child** opens the store through a
   read-only SQLite URI only, returns only the fixed allow-listed safe
   fields for its exactly one expected row (row identifiers, schedule
   attribution, state type, the UTC timestamp) plus the two store
   counts, proves no row was removed or changed by the read (row-value
   equality against the probe's pre-reader observation plus identical
   table counts before/after), and carries a boolean clean-network
   record; its metadata is safe-output only (role name, cwd-isolation
   boolean checked internally against its own redirected HOME/TMPDIR,
   allowlisted environment NAMES, boolean network flag, interpreter
   version). The parent additionally re-reads the store independently
   (read-only SQLite) and agrees with the child on the row's
   identifiers, schedule origin, state, `auto_scheduled`, and
   timestamp.
8. No paths, environment values, business payloads, task
   inputs/results, state payloads, or complete logs appear on any
   output surface: the parent scans the child's whole emitted surface
   (stdout, stderr, and the payload JSON) for the temp-root and parent
   temp paths, the SQLite URL prefix, the two ISO-8601 timer pin
   values, the fixture secret, and the semantic `GREEN` token — each
   check reporting a fixed label only; every assertion argument of the
   scenario is path/value-free (booleans, counts, IDs, timestamps,
   approved names, or fixed text); failure reporting carries only the
   exact return code with its signal note, a fixed stage label, and
   the safe exception class.
9. The existing 05E3 DomainJob/checkpoint-prefix/semantic-sentinel
   snapshots stay byte/value-identical around this scenario too, and
   the existing 05E3 and V3-07A tests are unchanged.

Added static guard (narrow, additive): the frozen stop-and-resume
constants are drift-guarded — the single schedule slug, the three
result marks, the five store-shape observation points (exactly one
schedule everywhere, zero flow runs through the whole inactive stage,
exactly one after the resumed cycle), and the reuse of the pinned
model-update field list and reader field/count allow-lists. The
existing no-API-import and no-delete structural guards already cover
the new modes file-wide, since they scan the whole harness source. No
existing guard was loosened and no test selection changed.

## Prefect operational truth vs domain truth

Everything above is Prefect **operational** state in an isolated
temporary SQLite store: one schedule row and `SCHEDULED` flow-run rows.
`SCHEDULED` does not mean any flow or task executed — none did. The
model-update observations are likewise operational: they say nothing
about the sidecar's domain behavior. No DomainJob, candidate,
checkpoint, approval, trade, execution result, or semantic outcome is
created, implied, or claimed; the fixture DomainJob/checkpoint
sentinels are snapshotted byte/value-identically around the scenario,
no semantic `GREEN` claim is made, and no Prefect operational state may
create, mutate, infer, or promote business truth. "Stop" and "resume"
in this ADR name only the pinned schedule-activity transitions observed
above — never a domain, migration, or production operation.

## Explicit limits — model-update scope only

The claim is exactly: **no new schedule-originated row while inactive
in this bounded cycle, and one new row after reactivating the same
schedule in the next comparable bounded cycle.** Explicitly outside
this slice and unclaimed:

- **Cancellation or termination of existing scheduled or running
  tasks** — nothing here cancels, expires, or terminates any run; no
  run existed before the resumed cycle's row.
- **Replay and backfill** — no past-window scheduling, no catch-up of
  missed fire times, no idempotency-under-concurrency claim.
- **Production recovery** — no recovery, failover, or rejoin behavior
  is evidenced.
- **Sidecar migration or rollout** — no migration, rollout, cutover,
  or production switching step is authorized or evidenced.
- The API-handler path, including its future auto-scheduled-run
  deletion semantics and their interaction with the scheduler.
- Multi-deployment and multi-schedule shapes, paused deployments,
  clock-drift, and batch-size/pagination interactions.
- No cadence, loop-timing, readiness, or production claim is made; the
  dynamic windows are frozen fixture bounds, not SLAs.
- The parent's surface scan bans the path-bearing tokens (temp root,
  parent temp dir, SQLite URL prefix), the two ISO-8601 timer pin
  values, the fixture secret, and the semantic `GREEN` token; the
  numeric/boolean pin values are enforced structurally by the
  boolean-only boundary recorder, not by the scan.
- The scenario is Linux-only and was not executed by the implementer;
  Windows skips are not Linux runtime evidence. Codex local validation
  is recorded below; exact-head CI acceptance, Codex review PASS, and
  merge remain separate pending gates.

## Remaining stop/resume drills (not approved, not proven)

The following remain unperformed and unapproved in any form:

- deactivation of a schedule that already owns future auto-scheduled
  rows, and what happens to those rows under the model path alone
  (V3-07A observed the two-schedule analogue; this slice deliberately
  deactivates before any row exists);
- the API-handler deactivation path, whose transaction additionally
  deletes future auto-scheduled runs;
- repeated stop/resume cycling, stop/resume under an already-running
  scheduled run, and stop/resume across scheduler restarts;
- cancellation, expiry, or termination of existing scheduled or
  running tasks; replay; backfill; production recovery drills;
- multi-deployment and multi-schedule shapes, paused deployments, and
  batch-size/pagination interactions;
- the real sidecar's stop/resume runbook drill against a
  production-shaped store.

D2, the real sidecar, production switching, dispatch, C6A, and
migration completion are each **not approved and not proven** by this
slice; nothing here authorizes or evidences any of them.

## Frozen scope

Changed paths are exactly `tests/v3_05e3_prefect_scheduler_probe.py`
(added `stop-resume` and `reader-stop-resume` child modes reusing the
exact 05E3 boundary protocol and the V3-07A safe-output mode; the
multi-cycle worker/observer machinery hoisted into one shared harness
class used by both V3-07 scenarios with identical operations, order,
and payload keys — the 05E3 `probe`/`reader` bodies are untouched; the
safe-output reader child and reader phase shared through explicit
parameters that leave every V3-07A behavior and assertion identical),
`tests/test_v3_05e3_prefect_scheduler.py` (one added scenario test, one
added static guard test, added helpers and constants; the existing
05E3 and V3-07A tests and their assertions are untouched), and this
ADR. No production source, CI, runner, timeout, dependency pin,
schema, workflow, strategy, business budget, prompt workaround, D2, or
production cutover change was made; no tests or git operations were
run by the implementer — validation and review belong to Codex.

## Codex local validation record (2026-12-03)

Recorded from Codex validation in the isolated Linux WSL environment,
using Python 3.12.3, the task-specific venv and a temporary package
cache on D:. The dependency set came from the repository's existing
.[dev,v3-prefect-poc] extras; resolved runtime pins were Prefect
3.8.8, SQLAlchemy 2.0.44, FastAPI 0.154.0, and pydocket 0.27.1.

- The complete focused module tests/test_v3_05e3_prefect_scheduler.py
  passed: 16 passed in 57.14 seconds. This includes the new V3-07B
  scenario, adjacent V3-07A and 05E3 scenarios, and the module's
  static guards.
- Ruff check on both changed test modules passed.
- Python 3.12 in-memory source compilation of both changed test modules
  passed; no bytecode files were written.
- git diff --check passed.
- The full repository suite was not repeated. No PR or exact-head CI
  result is claimed here.
- These results are local validation evidence only. Codex recorded
  independent review PASS on the reviewed commit; push, PR, required
  exact-head Linux checks, and merge remain pending.
