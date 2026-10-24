# V3-05A — local Prefect operational POC ADR

Status: **FROZEN IMPLEMENTATION BOUNDARY**
Base: `v3` at `0a2c6a1c8d8b5f47fd64ef0d168ecdf383b5f520` (PR #475 squash)
Behavior change: **yes — fixture/local-only operational observation capability**
Production behavior change: **no**

## Decision

Add one explicitly fixture/local-only Prefect flow/task experiment for the
`daily-review-sidecar`. It proves only that a local Prefect invocation can
observe operational invocation, completion, failure, and timeout around a
narrow injected read-only application port. Prefer the existing pure isolated
V3 sidecar continuation projection over a persistence-backed reader. If it
cannot be called without a writer-capable object or an unclear side effect,
stop implementation at this ADR plus a characterization of the exact missing
interface; do not invent end-to-end business success.

The application port is injected behind a minimal runtime adapter. The
task/flow accepts no raw database connection, `CandidateStore`, repository,
writer, user path, credential, or runtime configuration. The only concrete
port used in the local POC is a fixture fake returning an existing immutable V3
read/projection value or raising a fixed test failure. No database or
filesystem-backed business observation is required.

Use exactly `prefect==3.8.8` in an isolated optional extra named
`v3-prefect-poc` (not project runtime dependencies). Its interface was checked
against the official Prefect v3 flow/task documentation on 2026-10-25:
decorated flows can be invoked directly as Python functions and flow/task
timeouts use `timeout_seconds`; the docs note that synchronous task timeouts
cannot interrupt blocking work under the default thread-pool runner. On the
direct synchronous call path, Prefect 3.8.8's native timeout behavior is also
platform-dependent: its cancellation source uses a no-op sync scope on Windows
and an alarm scope on POSIX that can interrupt blocking work on the main thread.
The POC therefore uses a deterministic fixture-owned deadline that raises a
fixed `TimeoutError` and is observed as a failed Prefect run; `timeout_seconds`
is characterization-only and must not be presented as a portable cancellation
guarantee. Tests may characterize the native bound per platform, without
claiming a uniform outcome. Prefect 3.8.8 is an Apache 2.0 release per its PyPI
metadata. References:

- https://docs.prefect.io/v3/how-to-guides/workflows/write-and-run
- https://docs.prefect.io/v3/api-ref/python/prefect-flows
- https://pypi.org/project/prefect/3.8.8/

The extra also bounds the transitive FastAPI to `fastapi>=0.139,<0.155`
(checked 2026-10-25). FastAPI 0.155 removed the deprecated unknown `Body()`
kwargs; Prefect 3.8.8's server still passes `min_items=`/`max_items=` (six
call sites), so importing `prefect.server.api` raises `TypeError` and the
ephemeral server cannot start. The upstream fix is merged only after 3.8.8.
The floor is Prefect 3.8.8's own declared `fastapi>=0.139.0` requirement and
the locally validated 0.139.0. Source:
https://github.com/PrefectHQ/prefect/pull/23476

Two operational consequences of that bound are pinned with it (2026-10-25):

- The hermetic test module checks the installed Prefect/FastAPI versions —
  distribution metadata only, nothing imported — before any Prefect server
  import at collection time. Outside the window the module still collects
  with `POC = None`: the static boundary tests run and the Prefect scenarios
  skip, so a stale ambient FastAPI can no longer fail collection of unrelated
  jobs sharing a persistent environment.
- The focused CI job installs `-e ".[dev,v3-prefect-poc]"` and runs its
  pytest list inside a unique per-run venv under `RUNNER_TEMP`, removed when
  the job ends. The self-hosted runner keeps shared global site-packages
  across jobs, and an earlier attempt left FastAPI 0.162 there, so a plain
  install into the shared environment cannot apply the extra's bound to
  ambient packages. Full-suite and v3-characterization installs, test
  selections, and time budgets stay unchanged.

Tests/fixture entrypoints must point `PREFECT_HOME` at a fresh `tmp_path` (or
equivalent isolated temporary state root), and must clear/override any ambient
Prefect API URL or profile selection that could contact a configured server.
Clearing `PREFECT_*` variables and pinning `PREFECT_PROFILES_PATH` is not enough:
Prefect 3.8.8 also constructs dotenv, `prefect.toml`, and `pyproject.toml`
settings sources relative to the process current working directory. Every first
Prefect import and every Prefect flow/task invocation must therefore run from an
empty temporary working directory inside the isolated state root; restore the
caller's working directory at each boundary so unrelated tests do not inherit
it. The ephemeral server subprocess inherits that isolated working directory.
If Prefect's direct local invocation internally starts its documented
ephemeral API for run-state tracking, that API must bind only to loopback, use
only the temporary Prefect state root, and end with the test process. Do not
start a standalone/persistent Prefect server. The experiment creates no
deployment, schedule, worker, long-running process, external network request,
or production entrypoint.

## Dependency direction and allowed files

Allowed implementation surface, unless implementation proves the frozen
contract impossible:

- `trader/runtime/sidecar_prefect_poc.py`: Prefect-only orchestration adapter;
  imports the narrow application-port protocol, and never the reverse.
- `trader/runtime/__init__.py`: minimal export only if needed; no startup side
  effect.
- `pyproject.toml`: add only the optional `v3-prefect-poc` dependency pin.
- `.github/workflows/ci.yml`: only if required to install the optional extra
  for the focused POC test job; do not alter the full-suite timeout or test
  selection/budget.
- `tests/test_v3_sidecar_prefect_poc.py`: hermetic fixture-only state and
  failure characterization.
- This ADR may receive a concise implementation/evidence appendix after the
  review cycle; implementation owns no architecture boundary decisions.

Dependency direction is:

```text
Prefect flow/task → local runtime adapter → injected read-only application port
                                      ↘ fixture fake / pure V3 read projection
```

Domain (`trader/jobs`), application, persistence, candidate store, V2, CLI,
production runtime, OpenClaw/Gateway, and trading modules must not import
Prefect or this adapter. No production module may import the POC adapter.

## Hard exclusions

No deployment, schedule, worker start, standalone/persistent server, retry
policy, retry to a business task, automatic resume, production entrypoint,
cron replacement, OpenClaw/Gateway/Agent call, notification/delivery, database or filesystem
business write, checkpoint append, child/parent completion, strategy/research/
risk/approval/execution change, V2/master change, schema/migration, or live
`data/` / `data/trader.db` access. No C6a child-to-receipt bridge, d5d2
runtime-profile trust-source decision, real Agent invocation, semantic GREEN
verification, or production-trajectory claim.

The POC must have no path that can invoke a business writer. For every scenario,
tests compare an immutable fixture DomainJob snapshot and checkpoint prefix
before and after. Prefect `COMPLETED`, successful Python process exit, and any
task/flow result are operational observations only. They neither advance a
DomainJob/checkpoint nor create, validate, upgrade, or verify a
`DailyReviewSidecarSemanticOutcome`; any g1 GREEN value remains an unverified
claim as specified in the g1 ADR and L-015.

## Acceptance matrix

| Scenario | Expected Prefect observation | Domain/business expectation |
|---|---|---|
| Fixture port returns an existing read-only projection | Flow/task completes and the returned observation is inspectable | DomainJob and checkpoint prefix byte/value-equal before/after; no semantic outcome inferred or emitted |
| Fixture port raises a fixed exception | Task/flow failure is observable as failed; exception surface contains no fixture secrets | Same unchanged DomainJob/checkpoints; no retry, recovery, or business transition |
| Deterministic bounded timeout fixture | Timeout/failure is observable in the Prefect run result/state | Same unchanged DomainJob/checkpoints; no semantic UNKNOWN/GREEN coercion or durable mutation |
| Ambient runtime isolation | Test run uses only its fresh temporary Prefect state root | No configured/external Prefect API or network connection, no repo-local state/artifacts, no `data/` path open; any library-started API is loopback-only and ephemeral |
| Dependency/import boundary | Normal production package install does not require Prefect; pure V3/domain imports do not load Prefect | No import-time runtime/network/process side effects |
| Static scope and quality | Focused tests, V3 characterization, packaging/import checks, Ruff, compile, diff and scope checks pass | Existing suite/CI selection and 35-minute full-suite budget remain unchanged |

The portable timeout observation is the fixture-owned bounded deadline: the
fixture raises a fixed `TimeoutError`, and Prefect records the task/flow as
failed without relying on interruption of blocking work. Characterize the
native `timeout_seconds` behavior separately on each supported platform; never
claim its direct synchronous enforcement is uniform. If the fixture-owned
deadline cannot be observed as failed under this bounded setup, stop at the ADR
and report that exact gap.

## Implementation review evidence (2026-10-25)

Codex's local review accepted the fixture/local-only adapter and its isolation
boundary. The focused Prefect 3.8.8 suite passed on Windows under a bounded child
process with hostile ambient variables and synthetic hostile `.env`,
`prefect.toml`, and `pyproject.toml` controls; the child exited naturally and
the ephemeral server was reaped. The Prefect-absent path also passed with the
Prefect-specific tests skipped. Ruff and compilation checks passed. Exact-head
Linux CI (`focused-tests`, `v3-characterization`, and `full-suite`) remains
required before merge; the local POC is not evidence of production execution.

## Review and rollout

Claude Code implements only after this boundary is frozen. Codex independently
reviews the exact PR head adversarially; Claude Code must implement any findings
and cannot self-approve. Required exact-head Linux checks are `focused-tests`,
`v3-characterization`, and `full-suite`, all green, with the current 35-minute
full-suite budget. No timeout extension or skipped/weakened tests. Merge only
after Codex records PASS and all required checks are green. The POC is local
fixture evidence, not proof of Prefect deployment behavior, production runtime
history, restart/retry recovery, sidecar execution, semantic success, or
production trajectory.

## Consumed and unconsumed semantics

Consumed if accepted: one fixture/local-only Prefect operational invocation
around one injected read-only/fake application port, with observable
completion/failure and a bounded timeout observation if supported, while
demonstrating no business-state change and no GREEN promotion.

Still unconsumed: production scheduling/deployment/workers, runtime store
topology, process crash/restart recovery, duplicate delivery/replay, retries,
real sidecar phase execution, persistence writes/checkpoint progression,
claim/lease/capacity/fairness, semantic evidence verification or GREEN,
Agent/Gateway/runtime-profile trust, Product Control, delivery, cutover, and
all V2/production/trading behavior.
