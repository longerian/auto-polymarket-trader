# V3-07A: fixture-only sidecar schedule rollback — pinned model active-transition characterization

Status: **FIXTURE — adds one deterministic Linux-only fixture scenario (two new child modes of the existing 05E3 harness), narrow added static guard tests, and this ADR only; no production, schema, CI, runtime, dependency, or configuration change; validation, review, and merge outcomes are owned by Codex and tracked in the PR and issue handoffs — completed local Codex validation is recorded below, and exact-head CI, review PASS, and merge remain pending and unclaimed here**
Date: 2026-12-03
Parent / semantic ledger: #143 / #181 (FIXTURE disposition; no ledger item is resolved or advanced)
Implementation base: the `codex/v3-07a-sidecar-schedule-rollback-fixture` working checkout of `v3` at `0c5323f` (V3-06Z, PR #627); sole merge target: `v3`
Implementation author: Claude Code, using the operator-configured model (no model override)
Changed paths: `tests/v3_05e3_prefect_scheduler_probe.py` (two added child modes — `rollback` and `reader-rollback` — plus a behavior-preserving shared-boundary refactor of the 05E3 probe preamble whose shared recorder gains a default-off safe-output mode used only by the rollback child), `tests/test_v3_05e3_prefect_scheduler.py` (one added scenario test, three added narrow static guard tests, and added helpers/constants; the existing 05E3 test and its assertions are untouched), and this ADR

## Decision

Record, as a controlled deterministic fixture, exactly one pinned Prefect
3.8.8 rollback observation: after the pinned **model-layer**
`update_deployment_schedule` flips `active` on two same-shape UTC cron
schedules of one unpaused synthetic deployment (target deactivated,
equivalent control activated) inside one explicit bounded transaction,
**one further bounded scheduler cycle stopped emitting target-attributed
rows while the equivalent now-active schedule materialized its row; the
old target `SCHEDULED` row remained.** Nothing more.

The scenario is the existing V3-05E3 harness with its exact isolation
contract (Linux-only, fresh OS temp root outside the checkout, empty
isolated cwd, scrubbed minimal allowlisted environment at every process
boundary, credential-scrub fail-closed, pinned settings, fail-closed
network guard, direct-ORM fixture creation, events-client constructor
trap, retained and provably closed resources) plus one new probe mode
and one new read-only reader mode. Both new modes run under a
rollback-specific **safe-output mode**: only allowlisted environment
variable NAMES and booleans (the exact pin contract held, the API URL
unset, the DB URL the expected temp SQLite URL, cwd isolated), the
interpreter version, fixed stage labels, and safe exception classes
reach any output surface — never an environment value, filesystem
path, traceback, raw child stream, business payload, or logs. The raw pinned
`prefect.server.services.scheduler.schedule_deployments` function runs
exactly twice — each cycle the only Docket-registered task of exactly
one retained `Worker(concurrency=1, schedule_automatic_tasks=False)`
bounded by one retained `run_at_most({key: 1})` task on
`Docket(url="memory://")` — around the pinned model update. No run is
ever deleted, no flow is started, no task is dispatched or executed, no
terminal success is fabricated, no API server/listener, Prefect events
client, service loop, external network, production sidecar, or actual
flow/task execution is involved, and the existing 05E3 scenario and its
assertions are preserved unchanged.

## Pinned Prefect evidence basis (exact source)

PrefectHQ/prefect tag `3.8.8` is exact source commit
`b73b09dc3699489c799dbb40ac5ed2da459e391c` (verified: the tag ref
resolves to that commit SHA). All permalinks below are pinned to that
exact SHA:

- <https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/services/scheduler.py>
  — active-schedule selection uses
  `DeploymentSchedule.active.is_(True)` in the deployments-to-schedule
  query, and `_generate_scheduled_flow_runs` (via
  `prefect.server.models.deployments`) reads only schedules filtered
  `DeploymentScheduleFilterActive(eq_=True)`, attributing each
  generated row through
  `created_by = {"id": <schedule id>, "type": "SCHEDULE"}` with the
  per-run idempotency key `scheduled <deployment id> <schedule id>
  <date>`.
- <https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/models/deployments.py>
  — `update_deployment_schedule` scopes its `UPDATE` by the exact
  `DeploymentSchedule.id == deployment_schedule_id` AND
  `DeploymentSchedule.deployment_id == deployment_id` (slug variant
  analogous), applies only the fields dumped from the typed action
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
  In `models/deployments.py` that deletion is scoped to the deployment
  and to `SCHEDULED` rows with `run_count == 0`, excludes
  `AwaitingConcurrencySlot`, and (as invoked by the handler)
  additionally requires `auto_scheduled` true and a future scheduled
  start. **This slice never calls the API handler; that future-run
  cleanup is explicitly outside its evidence.**

The typed action is pinned at
<https://github.com/PrefectHQ/prefect/blob/b73b09dc3699489c799dbb40ac5ed2da459e391c/src/prefect/server/schemas/actions.py>
(`DeploymentScheduleUpdate`, whose only semantically intended field is
`active`; because the action's `parameters` field is a non-None
`default_factory=dict`, the pinned dump submits exactly the fields
`active` and `parameters` — the empty default riding along).

## Exact evidence the fixture asserts

Every item below is an assertion in the added test
(`test_pinned_model_schedule_active_transition_rolls_back_attribution`)
or in its isolated child, against the unchanged pinned seams:

1. Fixture: one synthetic flow, one unpaused synthetic deployment, two
   same-shape UTC cron schedules (`* * * * *`, UTC, `day_or=True`) with
   exact synthetic IDs — target initially active, equivalent control
   initially inactive. Store counts at the fixture point: one flow, one
   deployment, two schedules, zero flow runs, zero task runs.
2. First bounded cycle (the exact 05E3 seam: raw pinned function
   registered alone after recording and clearing Docket's three
   built-ins, one explicit enqueue, one retained
   `Worker(concurrency=1, schedule_automatic_tasks=False)` bounded by
   one `run_at_most({key: 1})`): exactly one genuine scheduler function
   entry (code-object-scoped `PY_START`, await-resumes recorded via
   `PY_RESUME` and never counted), and exactly one persisted future
   `SCHEDULED` flow run attributed to the exact target schedule ID
   (`created_by.type == "SCHEDULE"`, `created_by.id == target`,
   `auto_scheduled` true, UTC timestamp strictly after the cycle's
   pre-start snapshot and within the frozen 120 s bound).
3. The pinned model transition, inside one explicit bounded
   transaction (`session_context(begin_transaction=True)`): the exact
   `prefect.server.models.deployments.update_deployment_schedule` is
   called twice with a typed `DeploymentScheduleUpdate` — `active=False`
   scoped to the exact target schedule ID, `active=True` scoped to the
   exact control schedule ID — both reporting a row updated. The
   submitted update-value fields are recorded from the exact pinned
   dump of the action: `["active", "parameters"]` (the action's
   non-None empty `parameters` default rides along beside `active`;
   `schedule`, `max_scheduled_runs`, `slug` are None-optional and
   dropped, `replaces` excluded outright). The stored `parameters`
   value of both schedule rows is proven value-identical (empty)
   before and after the transition — asserted and recorded as a single
   boolean only, never as the mapping itself. Both active flags are
   then read back exactly, before the second cycle: target `False`,
   control `True`. No row count changes.
4. Second bounded cycle (a fresh enqueue with a distinct queued key, a
   second identically bounded worker window): exactly one further
   genuine scheduler function entry — exactly two across the whole
   scenario — and exactly one fresh persisted `SCHEDULED` row attributed
   only to the now-active control schedule (same origin/attribution
   invariants, inside the second cycle's own dynamic window). The
   target's already-existing `SCHEDULED` row is still present and
   unchanged (same flow-run ID, state type, scheduled and
   next-scheduled timestamps, origin, and `auto_scheduled`).
5. Endpoint store shape: exactly two `flow_run` rows — one per exact
   schedule ID, both `SCHEDULED` — and zero `task_run` rows; two
   `deployment_schedule` rows throughout; no surviving queued or
   runnable successor inside the bounded post-close window.
6. A fresh read-only reader child opens the store through a read-only
   SQLite URI only, returns only the fixed allow-listed safe fields
   (row identifiers, schedule attribution, state type, the UTC
   timestamp, and the two store counts), proves no row was removed or
   changed by the read (row-value equality against the probe's
   pre-reader observation plus identical table counts before/after),
   and carries a boolean clean-network record; its metadata is
   safe-output only (role name, cwd-isolation boolean checked
   internally against its own redirected HOME/TMPDIR, allowlisted
   environment NAMES, boolean network flag, interpreter version).
   No paths, environment values, business payloads, task
   inputs/results, state payloads, or complete logs appear on any
   output surface: the parent verifies this by scanning the child's
   whole emitted surface (stdout, stderr, and the payload JSON) for
   the temp-root and parent temp paths, the SQLite URL prefix, the
   two ISO-8601 timer pin values, the fixture secret, and the
   semantic `GREEN` token — each check reporting a fixed label only,
   so a failure never prints the forbidden value; every assertion
   argument of the scenario is path/value-free (booleans, counts,
   IDs, timestamps, approved names, or fixed text), and failure
   reporting carries only the exact return code with its signal note,
   a fixed stage label, and the safe exception class.
7. The existing 05E3 DomainJob/checkpoint-prefix/semantic-sentinel
   snapshots stay byte/value-identical around this scenario too, and
   the existing 05E3 test is unchanged.

Added static guards (narrow, additive): the harness never imports any
module of `prefect.server.api`; the harness contains no deletion call
of any kind and no SQL carrying a `DELETE` statement (the "never
delete a run" rule made structural); and the frozen rollback constants
(slugs, four store-shape observation points, reader field/count
allow-lists, and the pinned model-update field list
`("active", "parameters")`) are drift-guarded. No existing guard was
loosened and no test selection changed.

## Prefect operational truth vs domain truth

Everything above is Prefect **operational** state in an isolated
temporary SQLite store: schedule rows and `SCHEDULED` flow-run rows.
`SCHEDULED` does not mean any flow or task executed — none did. The
model-update observation is likewise operational: it says nothing
about the sidecar's domain behavior. No DomainJob, candidate,
checkpoint, approval, trade, execution result, or semantic outcome is
created, implied, or claimed; the fixture DomainJob/checkpoint
sentinels are snapshotted byte/value-identically around the scenario,
no semantic `GREEN` claim is made, and no Prefect operational state may
create, mutate, infer, or promote business truth. "Rollback" in this
ADR names only the pinned schedule-attribution transition observed
above — never a domain, migration, or production rollback.

## Explicit limits — model-update scope only

- Only the pinned **model** update is exercised. The API handler's
  additional `_delete_scheduled_runs(auto_scheduled_only=True,
  future_only=True)` — deletion of existing future auto-scheduled runs
  on the API path — is **not covered** by this fixture and no claim is
  made about it.
- No cadence, loop-timing, recovery, readiness, idempotency-under-
  concurrency, paused-deployment, multi-deployment, clock-drift, or
  production claim is made; the dynamic windows are frozen fixture
  bounds, not SLAs.
- The parent's surface scan bans the path-bearing tokens (temp root,
  parent temp dir, SQLite URL prefix), the two ISO-8601 timer pin
  values, the fixture secret, and the semantic `GREEN` token; the
  numeric/boolean pin values (e.g. `3600`, `false`) are not
  byte-banned because they are indistinguishable from legitimate
  numeric/boolean evidence in the payload — their non-emission is
  enforced structurally by the boolean-only boundary recorder, not by
  the scan.
- The scenario is Linux-only and was not executed by the implementer;
  Windows skips are not Linux runtime evidence. Completed local Codex
  validation in the isolated Linux distro is recorded below; no review
  PASS, no exact-head CI acceptance, and no acceptance beyond that
  recorded local evidence is claimed here.

## Remaining rollback drills (not approved, not proven)

The following remain unperformed and unapproved in any form:

- rollback with **no** active successor schedule (deactivate target
  alone, and observe no new rows at all);
- rollback then re-activation of the original target schedule;
- the API-handler path, including its future auto-scheduled-run
  cleanup semantics and their interaction with the scheduler;
- multi-deployment and multi-schedule shapes, paused deployments, and
  batch-size/pagination interactions;
- drift of already-materialized rows past their scheduled fire time
  during and after a transition (what terminates them, and when);
- the real sidecar's rollback runbook drill against a production-shaped
  store.

D2, the real sidecar, production switching, dispatch, C6A, and
migration completion are each **not approved and not proven** by this
slice; nothing here authorizes or evidences any of them.

## Frozen scope

Changed paths are exactly `tests/v3_05e3_prefect_scheduler_probe.py`
(added `rollback` and `reader-rollback` child modes reusing the exact
05E3 boundary protocol — the rollback mode recording boundary evidence
through the safe-output booleans/names recorder instead of the pin
values; the 05E3 `probe`/`reader` behavior is preserved
through a shared-boundary refactor with identical operations, order,
and payload keys), `tests/test_v3_05e3_prefect_scheduler.py` (one added
scenario test, three added static guard tests, added helpers and
constants; the existing 05E3 test and its assertions are untouched),
and this ADR. No production source, CI, runner, timeout, dependency
pin, schema, workflow, strategy, business budget, prompt workaround,
D2, or production cutover change was made; no tests or git operations
were run by the implementer — validation and review belong to Codex.

## Codex local validation record (2026-12-03)

Recorded from operator-provided factual evidence of the completed
Codex local validation, run in the isolated auto-polymarket-v3-ci
Linux distro with the private V3-07A venv and the working directory
set to this clone. The implementer (Claude) ran no tests and no git
operations; nothing below was executed by the implementer:

- Focused pytest selection containing the V3-07A scenario plus its
  three added static guards: 4 passed, 10 deselected, 10.64 seconds.
- Pinned runtime versions in that environment: Prefect 3.8.8,
  SQLAlchemy 2.0.44, FastAPI 0.154.0, pydocket 0.27.1.
- Ruff check on the two approved test modules: all checks passed.
- Python 3.12 syntax compilation from in-memory source: passed.
- `git diff --check`: passed.
- The full suite was intentionally not repeated in this local pass.
- GitHub currently reports no checks because no PR exists yet; no
  exact-head Linux focused-tests/v3-characterization/full-suite CI
  run, Codex review PASS, push, PR, or merge is claimed.

This local record changes no pending outcome: exact-head Linux
focused-tests/v3-characterization/full-suite validation on the PR
head, Codex implementation review PASS, and merge remain pending and
unclaimed, and no review PASS is claimed by this ADR.
