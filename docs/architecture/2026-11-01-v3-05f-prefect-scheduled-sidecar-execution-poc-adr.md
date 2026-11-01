# V3-05F — bounded Prefect scheduled sidecar execution POC

Status: **Codex plan/safety boundary frozen for Claude Code implementation**  
Base: `v3` at `98cb0d2f211796151c62c545238ed6fd94e8ab32` (PR #501 squash)  
Behavior change: **fixture-only operational characterization**  
Production behavior change: **no**

## Decision

Extend the already merged V3-05E3 fixture by one operational step: prove that
one synthetic scheduled `daily-review-sidecar` flow run can be claimed and
executed by a test-owned, bounded Prefect runtime, and that a fresh process can
read its terminal flow/task history without mutating that history. Exercise
both one successful fixture-port call and one controlled fixture-port failure,
each in its own new temporary Prefect root and with exactly one scheduled flow
run. This is the next independent vertical slice for #143 V3-5; it does not
advance any production, business, or semantic state.

The only application call is an injected test fake implementing a read-only
fixture port. It returns a fixed synthetic result in the success case and
raises a fixed, non-sensitive exception in the failure case. The fixture has
no network client, credential, repository/store handle, filesystem path, or
business writer. Keep the Prefect flow/task definition test-owned; do not add a
production caller or change `trader/runtime/sidecar_prefect_poc.py`.

Prefect `COMPLETED`/`FAILED`, task status, child exit status, and readable run
history are operational observations only. Before/after fixture snapshots of
the `DomainJob`, checkpoint prefix, and semantic-outcome sentinel must compare
equal. No test result may infer, create, validate, promote, or verify a
`DailyReviewSidecarSemanticOutcome` or GREEN claim.

## Pinned execution path reviewed by Codex

The normal package has no Prefect dependency. The existing optional
`v3-prefect-poc` extra already pins `prefect==3.8.8`, compatible FastAPI,
`sqlalchemy==2.0.44`, and `pydocket==0.27.1`; do not alter those pins absent a
new exact-source finding and a revised Codex boundary.

The pinned Prefect 3.8.8 source provides a bounded public runner path:

1. Register exactly one test fixture flow as a deployment with one active
   synthetic schedule in the isolated local Prefect API/store.
2. Invoke the pinned `prefect.server.services.scheduler.schedule_deployments`
   exactly once through the one-function, in-memory Docket worker contract
   already characterized by 05E3. Bound its scheduler settings so it creates
   exactly one scheduled run inside the runner's bounded prefetch horizon.
3. Register only that deployment with a test-owned `prefect.Runner` whose
   concurrency limit is one and whose prefetch is finite. Call
   `Runner.start(run_once=True)`: in Prefect 3.8.8 this performs one poll-submit
   cycle and waits for submitted flow-run processes to finish. Never call the
   indefinite `start()`/poll loop, a generic background worker, or an
   unbounded Docket worker.
4. After the API and runner have stopped, a separately started fresh reader
   opens only the temporary Prefect SQLite file in read-only mode. It returns
   the selected flow-run and its task-run safe identifiers/names and terminal
   state types. It must not read parameters, results, state payloads, logs,
   credentials, or unrelated rows. Verify counts and selected rows again to
   prove the reader did not mutate the operational store.

The relevant pinned source is `prefect/runner/runner.py` (`Runner.start`),
`prefect/runner/_scheduled_run_poller.py` (`run_once`, which submits one query
cycle and waits for submitted runs), and `prefect/workers/process.py` (local
process execution). Prefect documents that the deployment scheduler only
materializes `SCHEDULED` runs and does not execute them; 05F therefore retains
the 05E3 scheduler step and adds a distinct bounded consumer. Source references
read against Prefect tag `3.8.8`:

- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/runner/runner.py>
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/runner/_scheduled_run_poller.py>
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/workers/process.py>
- <https://docs.prefect.io/v3/concepts/schedules>

If the exact pinned installation differs from this path, if the schedule is
not consumed by `run_once=True`, or if bounded process/API ownership cannot be
proved, stop with the exact source/runtime evidence and propose a narrower
follow-up. Do not silently replace the scheduled run with a direct flow call
or a manually-created `RUNNING` state.

## Narrow isolation boundary

This is a Linux-only fixture test. On Windows and other platforms it must skip
before Prefect import, environment mutation, file/process creation, or socket
activity. Preserve the earlier Windows STOP records; the later 05E3 Linux
amendment, not the superseded Windows socket audit design, governs this work.

Each scenario must use:

- one fresh temporary Prefect home, SQLite database, profile, and empty cwd;
- ambient `PREFECT_*` and credential variables removed before Prefect import;
- only exact temporary-state settings, analytics/UI disabled, and API host
  fixed to `127.0.0.1` with an OS-assigned port;
- Prefect client metrics disabled so `Runner.start` cannot open its optional
  Prometheus listener;
- the existing dependency trio/pins and an in-memory Docket (`memory://`);
- one synthetic flow, deployment, active schedule, scheduled flow-run, and one
  task-run for that flow; the flow/task name is `daily-review-sidecar` and the
  deployment/run identifiers are synthetic;
- a maximum of one scheduler execution, one runner poll cycle, one concurrent
  flow-run process, and one application-port invocation;
- no retry, resume, replay, cancellation recovery, second schedule occurrence,
  deployment service, generic Prefect background service, or production
  entrypoint;
- a read-only SQLite reader process started only after the writer, ephemeral
  API, Docket worker, runner, and flow-run process have exited.

The test may use Prefect's test-owned ephemeral API/server on loopback and the
single bounded runner process tree required by the pinned execution path. The
API server, Docket worker, runner, flow-run process, reader, SQLite handles,
asyncio tasks, and threads must each have an exact retained owner/handle and a
finite monotonic wait. Reap only those exact owned resources; never sweep
processes or ports. Any actual network listener must be the single test-owned
Prefect API bound to loopback. Deny every non-loopback connection and every
other listener. OS-internal event-loop socketpair use is allowed; do not repeat
the superseded CPython socketpair implementation audit.

The test owns and verifies the process tree for each writer and reader. Normal
success must end naturally with no process, task, thread, socket, or SQLite
handle left alive before temporary-root removal. Bounded cleanup failure is a
test failure and preserves enough diagnostics to identify the exact retained
handle; it is never converted to a POC pass.

## Acceptance matrix

| Scenario | Prefect operational evidence | Domain/business invariant |
|---|---|---|
| Fixture port returns its fixed synthetic value | One scheduled run is consumed once; its flow and sole task become terminal `COMPLETED`; fresh reader returns matching safe IDs/names/state types. | DomainJob, checkpoint prefix, and semantic sentinel are byte/value-identical before and after. |
| Fixture port raises the controlled fixed exception | One scheduled run is consumed once; its flow and sole task become terminal `FAILED`; failure is observable without a secret or parameter/result read. | Same unchanged business snapshots; no retry, semantic outcome, GREEN, or business transition. |
| One-shot boundedness | Exactly one scheduled flow-run row per scenario; exactly one task-run row; at most one scheduler entry, one runner poll, and one port call; no second occurrence or successor remains. | No domain write port is present or reachable. |
| Fresh-process history | Reader runs after all writer/runtime handles exit, opens the exact Prefect SQLite path read-only, returns only flow/task identity, safe names, state type, and schedule timestamp; row counts and selected rows are unchanged after read. | Prefect history cannot be interpreted as DomainJob/checkpoint/semantic truth. |
| Isolation and cleanup | Linux only; temp-root/cwd containment; no credentials or production `data/`/DB access; only test-owned loopback API listener; all exact child/process/thread/async handles reaped within finite bounds. | No V2/master, Agent/Gateway/OpenClaw, strategy/research/risk/approval/execution, cron, or live path is touched. |

Do not expose exception `message`, serialized result, parameters, state data,
logs, or `task_inputs` from the reader. A fixed safe error class may be
reported only if it is needed to distinguish the controlled failure. The
reader is an observation surface, not a Prefect API client and not a recovery
mechanism.

## Allowed implementation surface

- This ADR, for the frozen plan and a concise evidence/review appendix.
- `tests/test_v3_sidecar_prefect_poc.py`, additive Linux-only integration
  scenarios and exact bounded-resource assertions. Keeping the new cases in
  the existing focused module means the current focused CI selection already
  includes them.
- One new test-only flow/port fixture under `tests/fixtures/` if the worker
  requires an importable entrypoint. It must contain no production imports,
  external IO, credentials, or business writers.
- `.github/workflows/ci.yml` only if the existing focused Linux job cannot
  include the additive scenario without changing any existing test selection.

No production source, normal dependency, database schema/migration, runtime
adapter, CLI, cron, prompt, Agent behavior, or strategy/risk/approval/execution
file may change. Existing `v3-prefect-poc` dependencies are sufficient unless
exact pinned evidence demonstrates otherwise; no dependency expansion is
approved by this plan.

## Review and delivery gate

Claude Code, using the operator-configured model, implements within this
boundary. Codex reviews the exact PR head adversarially and sends concrete
findings back to Claude Code until Codex records **review PASS**. The
implementer does not self-approve. A draft PR may be used for exact-head Linux
CI. Merge only after related local Linux validation, exact-head Linux
`focused-tests`, `v3-characterization`, and `full-suite` are green, with the
existing 40-minute full-suite budget and unchanged selections. There is no
targeted Agent eval because this POC does not change Agent behavior.

After merge, update #143 with consumed/unconsumed scope and #181 with the
`CONTRACT` plus narrow `REIMPLEMENT` disposition. Merge only into `v3`; verify
the integrated primary checkout remains clean at the merge commit, and remove
the feature branch/worktree after preserving needed evidence. Do not merge
`master` and `v3`.

## Consumed / unconsumed

If all acceptance rows pass and the PR merges, consumed evidence is limited
to one scheduled fixture `daily-review-sidecar` run being consumed by
Prefect 3.8.8's bounded `Runner.start(run_once=True)` process path, with one
read-only fake port call, one completed or controlled-failed task/flow
observation, and fresh-process read-only history. It does not prove scheduler
cadence, recurring operation, retries/recovery, crash restart, concurrency
beyond one, real sidecar application behavior, semantic success, production
readiness, Agent/Gateway, cutover, trading, or strategy/risk behavior.

If any exact safety or runtime prerequisite is not met, record the precise
STOP evidence; do not call the POC PASS or merge an implementation that
substitutes weaker behavior.
