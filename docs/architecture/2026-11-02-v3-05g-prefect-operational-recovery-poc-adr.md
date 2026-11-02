# V3-05G — bounded Prefect operational retry, timeout, and restart POC

Status: **Codex plan and safety boundary frozen for Claude Code implementation**
Base: `v3` at `7f5511a8741336c75cf8e4007eb8109ff3c06f41` (PR #505 merge)
Behavior change: **fixture-only operational characterization**
Production behavior change: **no**

## Decision

Extend the merged V3-05F scheduled `daily-review-sidecar` fixture with the
next unconsumed V3-5 operational slice: exercise one bounded task retry, one
terminal task timeout, and one pending scheduled run resumed by a fresh
runtime process against the same isolated Prefect SQLite store. This does not
advance domain, business, semantic, or production state.

Prefect remains operational truth only. `COMPLETED`, `FAILED`, `run_count`,
and a persisted `SCHEDULED` row describe runtime execution; none establishes a
`DomainJob` attempt, checkpoint transition, semantic outcome, `NO_TRADE`,
recommendation, or GREEN result.

The only application call is a test-owned fake read-only port. The retry case
raises one fixed non-sensitive exception and returns a fixed synthetic value
on its one allowed retry. The timeout case blocks only for a finite fixture
duration and has a short explicit Prefect task timeout with retries disabled.
Neither fake has a credential, network client, repository/store handle,
filesystem path, or business writer. Keep the flow/task and deployment
entrypoints test-owned; do not change `trader/runtime/sidecar_prefect_poc.py`.

## Exact pinned-runtime evidence and restart boundary

The `auto-polymarket-v3-ci` Linux checkout has Prefect `3.8.8` installed from
the pinned focused-test environment. Codex inspected that installed source:

- `prefect/runner/_scheduled_run_poller.py::run_once` performs one
  poll-submit cycle and waits for submitted run processes to finish.
- `prefect/runner/runner.py::Runner.start(run_once=True)` invokes that one
  cycle inside the runner context and exits; the indefinite `start()` loop is
  not in scope.
- `prefect/task_engine.py::SyncTaskRunEngine.run_context` applies the task
  timeout. In the scheduled `ProcessWorker` flow-run engine, the synchronous
  fixture task executes on the process main thread; Linux timeout enforcement
  must be proven by the exact-head Linux run. If the pinned path fails to
  enforce the task timeout or does not produce terminal timeout evidence,
  stop and record the exact fixed stage, safe error class, and observed state
  types. Do not turn an ordinary fixture-raised `TimeoutError` into a claim
  that Prefect enforced its timeout.
- `prefect/task_engine.py::SyncTaskRunEngine.handle_retry` bounds attempts by
  the declared task retry count. The test must verify Prefect's persisted
  terminal task `run_count` as well as the fake's call count.

The restart case is deliberately limited to a persisted scheduled run that
has not yet been claimed: runtime A creates exactly one scheduled run and
fully exits; runtime B starts from the same temporary Prefect root/SQLite
store, performs one bounded `Runner.start(run_once=True)` cycle, and consumes
that existing row exactly once. This demonstrates pending operational work
surviving a process restart. It does not claim automatic recovery/replay of a
claimed or `RUNNING` task after a crash; unless the pinned safe path provides
that without weakening process ownership or state assertions, such in-flight
crash recovery remains explicitly unproven.

## Scenarios and acceptance

| Scenario | Prefect operational evidence | Domain/business invariant |
|---|---|---|
| Bounded retry | One scheduled flow; one task row; exactly two recorded task attempts (initial failure plus one retry); task and flow terminal `COMPLETED`; exactly two fake calls. No third attempt. | DomainJob, checkpoint prefix, and semantic-outcome sentinel remain byte/value-identical. |
| Timeout terminality | One scheduled flow/task; explicit short Prefect task timeout interrupts the finite blocking fixture on Linux; task and flow terminal `FAILED`; one attempt, no retry; elapsed time stays within the test-owned outer deadline. If any part is not enforceable on the pinned path, exact STOP, not PASS. | Same unchanged snapshots; no business failure or semantic terminality is inferred. |
| Restart before claim | Runtime A materializes exactly one future `SCHEDULED` row and exits. Runtime B opens the same isolated store, consumes the same run ID once, then exits. A fresh reader observes one `COMPLETED` run/task with the same scheduled-run identity and no duplicate row. | Same unchanged snapshots; no domain attempt or checkpoint changes. |
| Isolation / cleanup | Every scenario has its own fresh Prefect root, SQLite database, empty cwd, scrubbed environment, fake port, owned API/server/runner/reader processes, and bounded cleanup. Only the test-owned loopback API may listen; no credentials or production paths. | No V2 data/DB, Agent/Gateway/OpenClaw, production cron, business writers, approval, strategy/risk/research, or execution path is touched. |

Failure observations may expose only fixed allowlisted scenario/stage labels,
safe state types/IDs, and (if needed) a fixed exception class. Do not read or
emit task parameters, task inputs, result data, state payloads, exception
messages, logs, raw child output, or credentials. Reader connections stay
strictly read-only and scoped to the exact temporary Prefect SQLite file.

## Allowed implementation surface

- This ADR: append implementation evidence and the Codex exact-head review
  decision without rewriting the frozen plan.
- A small independent Linux-only test module under `tests/` for the V3-05G
  cases and narrowly scoped test helpers.
- A test-only fixture under `tests/fixtures/` for the retry/timeout tasks if
  the importable scheduled deployment entrypoint needs it.
- `.github/workflows/ci.yml`: add the new module to the existing focused Linux
  selection only. Preserve every current selection and all job timeouts.

No production source, normal dependency, dependency pin, database
schema/migration, runtime adapter, CLI, cron, prompt, Agent behavior, strategy,
risk, research, approval, execution, or master/V2 file may change. If the
existing V3-05F test harness cannot be reused without weakening its isolation,
process ownership, no-secret, or exact cleanup guarantees, stop and report the
precise blocker instead of bypassing those checks.

## Review and delivery gate

Claude Code, using the operator-configured model and no model override,
implements only within this boundary. Codex reviews the exact PR head
adversarially, sends concrete corrections to Claude Code, and records
**review PASS** only after the exact head and evidence pass. The implementer
does not self-approve.

Before merge, require related local Linux validation and exact-head Linux
`focused-tests`, `v3-characterization`, and `full-suite` checks green. The
40-minute full-suite timeout and all existing test selections remain intact;
the new focused module is additive. No targeted Agent eval is needed because
this work does not change Agent behavior. Merge only to `v3`.

After merge, update #143 with consumed and unconsumed evidence, update #181's
semantic-port ledger with the `CONTRACT` plus narrow `REIMPLEMENT`
disposition, verify the integrated `v3` checkout is clean at the merge
commit, archive this managed worktree, and clean up the feature branch. Never
merge `master` and `v3`.

## Consumed / unconsumed

If all acceptance rows pass and this PR merges, consumed evidence is limited
to a one-retry scheduled fixture task, a terminal Prefect-enforced timeout on
the verified Linux path, and a not-yet-claimed scheduled row being consumed
after a process restart from the same isolated operational store. This does
not establish recovery of claimed/running work, production cadence or
deployment, real sidecar behavior, Agent/Gateway behavior, business/semantic
truth, cutover, trading, or strategy/risk behavior.

Any exact source or runtime limitation is a scoped STOP and must be recorded
with evidence. No POC PASS may be claimed by weakening an acceptance check or
substituting a direct flow call for the scheduled Runner path.

## Implementation appendix — restart-before-claim (stage 4, 2026-11-02)

Claude Code implemented the approved restart-before-claim scenario in the
same worktree, inside the frozen boundary. Factual record:

- Executor (test-only child program, unchanged file): one additive
  ``phase`` argument after the existing six. Every existing 05F
  success/failure and 05G retry/timeout invocation still passes six
  arguments and resolves to the default ``one-shot`` — the frozen
  behavior with unchanged statement order. ``materialize`` (phase A)
  runs the frozen direct-ORM fixture creation and the unchanged
  one-shot E3 Docket/Worker ``run_at_most`` scheduler, observes the
  single future SCHEDULED row with the same bounds assertions, records
  the new fixed stage label ``materialization-complete`` (the one
  addition to the mirrored stage allowlists), and exits through the
  frozen teardown before any API server or Runner is constructed —
  the teardown records only the fixed boolean ``server_never_started``
  and creates/stops no server object. ``consume`` (phase B) performs
  no ``create_db``, no ORM write, and no scheduler/Docket invocation
  (the entire docket block is skipped), reads the one existing
  deployment row back through the read-only sqlite connection
  (asserting the frozen deployment name and the exact phase-A store
  shape: one flow, one deployment, one schedule, one SCHEDULED run,
  zero task rows), then follows the unchanged api-server-start →
  runner path: the one test-owned loopback API from the OS-assigned
  port probe, the existing deployment id registered with the pinned
  Runner registry through the same established direct sink
  (``_deployment_registry.register_deployment``, never
  ``add_deployment``), and exactly one ``Runner.start(run_once=True)``
  cycle consuming the existing run. Any other phase value fails closed
  before the first Prefect import.
- Reader (test-only child program): the fixed state-name allowlist
  gained exactly the fixed ``Scheduled`` name so the phase-A
  observation can return the scheduler-materialized not-yet-claimed
  row's persisted name; no other field was added and no
  message/payload/log/parameter/result surface exists. A nonterminal
  row is still proven nonterminal by the asserted SCHEDULED state type
  and zero task-run rows, never by the name alone.
- Scenario (new Linux-only test in the existing focused module): one
  temporary Prefect root/SQLite/empty cwd serving BOTH phases; phase
  A executor → phase-A reader → phase-B executor → final reader, each
  child in its own session through the unchanged spawn helper whose
  natural-exit gates bounded-wait the exact owned group and every
  guard-recorded detached identity gone, so phase B provably starts
  only after phase A and its reader fully exited. Assertions: phase A
  ends on ``materialization-complete`` with the frozen scheduler
  evidence, no server/runner/terminal/census payload keys, and a
  phase-A guard snapshot showing exactly one guarded process (the
  phase-A executor) with zero listen/refusal/violation records; phase
  B ends on the frozen ``server-teardown`` stage with the SAME
  deployment id, no creation/scheduler payload keys, the same
  scheduled run id observed SCHEDULED before the claim, and the frozen
  single API/Runner/engine evidence; the final reader shows the SAME
  flow_run_id terminal COMPLETED with exactly one task row, run_count
  1 on both rows, final counts one flow/flow-run/deployment/schedule/
  task-run, and no duplicate or successor run. DomainJob, checkpoint
  prefix, and semantic digests are compared once around both phases.
  No 05F ownership/guard assertion was weakened: the shared body's
  guard-preparation block was extracted verbatim into one helper used
  by both scenarios, and the combined guard evidence still requires
  zero violations/errors, exactly one granted listener (phase B's API
  at the exact reported pid/port), exactly one expected
  control-channel refusal (from the phase-B executor alone), exactly
  one ``prefect.engine`` process, and a guard-start set equal to both
  executor pids, the server, the census, and that engine.
- No flow direct-call, no manually-set RUNNING state, and no
  post-claim crash/replay claim exists in the scenario; the merged
  05F success path is reused unchanged as the consumer.
- Scope of this change: the new restart test plus the narrow
  executor/reader child-program changes above only; no CI change was
  made in this stage (the module is already inside the existing
  focused selection), no production source changed, and no local run
  or exact-head validation was performed by the implementer. Codex
  exact-head review PASS and the required Linux validations remain
  open per the review gate; consumed evidence, if later approved,
  remains limited to a not-yet-claimed scheduled row being consumed
  after a process restart from the same isolated operational store —
  never recovery of claimed/running work.

## Implementation-validation evidence (2026-11-02)

Factual record of the pinned local Linux run against the isolated
worktree copy; no claim of review PASS, CI PASS, commit, or merge is
made or implied.

- Environment: Prefect `3.8.8`, FastAPI `0.154.0`, SQLAlchemy `2.0.44`,
  pytest `9.2.0`.
- Command: `pytest -q -rs tests/test_v3_sidecar_prefect_poc.py -k
  "bounded_retry or native_task_timeout or restart_before_claim"`.
- Result after the timeout-flow-name correction: **5 passed, 52
  deselected in 164.00s**.
- Persisted timeout evidence: the timeout task's and the flow's persisted
  `state_name` are both `TimedOut`, while both `state_type` values are
  `FAILED` — i.e. the timeout acceptance row's terminal-`FAILED` intent
  is observed through `state_type`, with `TimedOut` as the name.
- Earlier run of the same selection was 4 passed / 1 failed solely
  because the flow-name expectation was `Failed`; it was corrected to
  the observed `TimedOut` name, after which the selection passed as
  above.
- Local scope review of the working-copy diff found no production,
  CI, or dependency changes beyond the approved fixture/test-only
  surface.
- Pending: the Codex exact-PR-head review decision and the exact-head
  Linux `focused-tests`, `v3-characterization`, and `full-suite` CI
  checks.
