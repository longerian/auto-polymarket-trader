# V3-05E2 — fixture-only Prefect scheduled flow-run observation ADR

Status: **FROZEN IMPLEMENTATION BOUNDARY — bounded probe PASS**<br>
Base: `v3` at `c4177d5f1110781cbad899e896dcec950e29aad0` (V3-05E1 / PR #485)<br>
Behavior change: **yes — fixture/local-only scheduled flow-run observation**<br>
Production behavior change: **no**

## Decision

Answer one bounded Prefect 3.8.8 question: can one test-owned synthetic cron
schedule in an independent temporary Prefect store produce exactly one
persisted operational flow-run record in `SCHEDULED` state that a fresh process
can observe read-only, without starting the Prefect background Scheduler,
worker, agent, or any workflow/deployment-serving runtime, and without invoking
a flow/task or a domain/Agent/Gateway port?

**Probe verdict: YES, within this ADR's boundary.** Use Prefect's direct local
API on its test-owned ephemeral loopback service, then invoke the exact
deployment `/schedule` endpoint once with an explicit fixed future time window
and `min_runs=max_runs=1`. Prefect 3.8.8's endpoint calls its deterministic
deployment schedule materializer synchronously; no background Scheduler loop
is required. The loopback API process is the same ephemeral API exception
allowed by V3-05A–05E1. If implementation requires `prefect server start`, a
Scheduler service, a worker/agent, waiting for a schedule to become due, or any
other persistent/production-style service, stop at this ADR and report the
exact gap; do not replace the acceptance target with a manual flow-run create.

The flow-run row is operational Prefect state only. It is not a DomainJob,
candidate, workflow occurrence, approval, trade, execution result, or semantic
GREEN. `SCHEDULED` does not mean the flow or task executed. No Prefect
operational state may create, mutate, infer, or promote business truth.

## Frozen fixture protocol

1. In a new OS temporary root outside the checkout, create an empty child cwd;
   remove every inherited `PREFECT_*` variable before applying only the exact
   local pins from 05A. Keep all store files inside that root. Do not enumerate,
   stat, open, move, replace, or modify repository `data/` or
   `data/trader.db`.
2. In a writer process, create a flow by fixed name only (no flow body), then
   create one test-only deployment with one active literal cron schedule and
   no parameters, entrypoint, storage, infrastructure, or business port. Use
   a fixed UTC schedule window far in the future; never use `now()`, host
   timezone, a production schedule, or a real date/time occurrence.
3. Call exactly once the direct deployment schedule endpoint with explicit
   `start_time`, `end_time`, `min_time=0`, `min_runs=1`, and `max_runs=1`.
   Do not call `create_flow_run_from_deployment`, create an ad-hoc run, or poll
   a scheduler. The flow-run must be attributable to the persisted synthetic
   schedule and have a future `scheduled_time`.
4. Read only the one matching synthetic flow-run through Prefect's read API.
   Expose only the flow-run ID, deployment ID, state type, and normalized
   scheduled time. Do not read or return parameters, results, logs, credentials,
   deployment execution configuration, or unrelated run records.
5. Let the writer exit and stop/reap only the exact test-owned ephemeral API
   service using its retained handle. In a fresh reader process with scrubbed
   environment and isolated cwd, reopen the same Prefect root and repeat the
   fixed read. The reader must make no store changes. Both observations must be
   identical.
6. Prove the temporary Prefect store contains exactly the required synthetic
   metadata and one scheduled flow-run record, with zero task-run records and
   no second flow-run. The API endpoint must be called once. Record all socket
   destinations and fail closed unless they are loopback. No non-test process
   may remain when the root is removed.
7. Compare immutable fixture DomainJob, checkpoint-prefix, and semantic-outcome
   snapshots before and after; all remain value/byte equal. These are fixture
   values only and must not be loaded from business storage.

## Probe evidence (2026-10-27)

The probe ran outside the repository in a fresh temporary state root and empty
cwd with Prefect 3.8.8 / FastAPI 0.154.0. It created one synthetic flow and one
active cron deployment, called `/deployments/{id}/schedule` once with fixed
`2030-01-01T00:00:00Z` to `2031-01-01T00:00:00Z`, and bounded both minimum and
maximum runs to one. The read returned exactly one `SCHEDULED` flow run at
`2030-01-01T00:00:00Z`; total store observation was one flow run and zero task
runs. The operation completed without waiting for wall-clock time. The only
observed socket destination was `127.0.0.1`; the ephemeral API server was
stopped and reaped through its Prefect handle. No flow/task, background
Scheduler, workflow worker, agent, or domain/Agent/Gateway port was started or
invoked.

The first disposable install resolved SQLAlchemy 2.1.6 and Prefect's API
failed during synthetic flow metadata insertion. That probe was stopped and
its exact service was reaped. Repeating in the same temporary root with
SQLAlchemy 2.0.44 (the version used by the previously validated POC setup)
completed the bounded operation above. The POC-only optional dependency extra
must therefore pin `sqlalchemy==2.0.44` alongside its existing Prefect/FastAPI
constraints so the focused characterization does not resolve the measured
incompatible 2.1.6 combination. This pin must remain confined to the optional
`v3-prefect-poc` extra; production dependencies stay unchanged.

## Acceptance and veto matrix

| Dimension | Required evidence | Veto / stop condition |
|---|---|---|
| Schedule materialization | One explicit API schedule call produces one persisted record with `SCHEDULED` state and the exact frozen future timestamp | Manual/ad-hoc run creation, background scheduler polling, more or fewer than one run, or timestamp defaulted from wall clock |
| Read-only observation | Writer and fresh reader observe identical safe fields; reader leaves store row counts and rows unchanged | Reader writes, queries arbitrary/unrelated records, or exposes parameters/results |
| Execution boundary | Zero task-run rows; no flow/task invocation, Prefect Scheduler, workflow worker, agent, or serving runtime | Any such execution/service starts, or run is created only by a weaker manual path |
| Isolation | Temp root/cwd, scrubbed Prefect environment, loopback-only API, exact service handle cleanup, no repository/data or external access | External API, production profile, path escape, imprecise process cleanup, or surviving service |
| Domain separation | Fixture business snapshots remain identical; no domain port is imported or called | Any business mutation or operational state treated as business authority |
| Reproducibility | Focused optional environment pins Prefect 3.8.8, existing FastAPI bound, and SQLAlchemy 2.0.44; exact POC test reproduces the probe | Unbounded SQLAlchemy resolution, changed dependency outside the optional extra, or CI selection/budget drift |
| Scope and quality | Only this ADR, `pyproject.toml` optional-extra pin, `trader/runtime/sidecar_prefect_poc.py`, and `tests/test_v3_sidecar_prefect_poc.py`; focused tests, V3 characterization, Ruff, compile, diff/scope checks pass | Any other file, weakened assertion, timeout/test-selection change, V2/master or business-semantic change |
| Exact-head CI | Linux `focused-tests`, `v3-characterization`, and `full-suite` green at the exact PR head; current full-suite timeout remains 40 minutes | Failed check, skipped/weakened selection, or any timeout/budget change |

## Allowed implementation surface

- This ADR with a concise implementation/evidence disposition.
- `pyproject.toml` — pin `sqlalchemy==2.0.44` only in optional
  `v3-prefect-poc`; do not change production dependencies or other extras.
- `trader/runtime/sidecar_prefect_poc.py` — additive, fixed fixture-only
  schedule materialization and safe read helper; no caller selector or
  production import.
- `tests/test_v3_sidecar_prefect_poc.py` — bounded two-process characterization,
  exact-one and zero-task assertions, read-only invariance, network/path/process
  isolation, redaction, and static boundary checks.

Do not change CI commands, selections, other job settings, or any timeout. The
existing full-suite timeout is already 40 minutes under the explicitly
authorized V3-05E1 amendment. All 05A–05E1 environment scrubbing, loopback,
secret redaction, test-owned process identity, and exact cleanup boundaries
remain in force.

## Review and delivery gate

Codex owns this frozen scope and acceptance matrix. Claude Code, using the
operator-configured model, implements only within it. Codex independently
reviews the exact PR head and validation evidence; any findings return to
Claude Code until Codex explicitly records review PASS. The implementer cannot
self-approve. Merge only into isolated `v3`, after local focused/static checks
and all three exact-head Linux CI checks pass. Then update #143 and #181 with
precise consumed/unconsumed semantics and evidence, fast-forward the clean
primary `v3`, and clean only this task's feature branch/worktree after
confirming no unrelated state. Never touch V2 `master`, production `data/`, or
the live DB.

## Consumed and unconsumed semantics

Consumed if accepted: one test-only schedule can synchronously materialize
exactly one future operational `SCHEDULED` flow-run record in the independent
Prefect store, and a fresh process can read it without mutation. This does not
show that an autonomous scheduler starts or that the run executes.

Still unconsumed: Prefect background Scheduler behavior, real schedule cadence,
worker/agent execution, flow/task execution, deployed runtime, production
scheduling/history, business-job creation/claim/approval/trading authority,
retry/recovery, semantic GREEN, migration/cutover, and all V2/production or
strategy/research/risk/execution semantics.
