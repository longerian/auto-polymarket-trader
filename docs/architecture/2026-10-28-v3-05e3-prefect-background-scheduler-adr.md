# V3-05E3 — fixture-only Prefect background-scheduler Docket-worker probe ADR

Status: **READY FOR LINUX-ONLY FIXTURE TEST IMPLEMENTATION — Codex safety/design
review PASS (2026-11-01); no runtime acceptance evidence or implementation
PASS exists yet; a draft PR and Linux CI validation are authorized, but
merging is not** (all prior probe history is preserved below, including the
2026-10-31 Windows Proactor STOP and the 2026-11-01 Windows audit/profiler
STOP; those runs are evidence, not passes. Their Windows-specific zero-socket
and exact-self-pipe test constraints are superseded by the amendment below.
The operator explicitly released the prior self-imposed no-PR-before-runtime-
PASS gate; Codex still owns exact-head review and no merge is authorized.)<br>
Base: `v3` at `ef28fbd66c8ecfc1dac4be03da9360e0f4c9480c` (V3-05E2)<br>
Behavior change: **no — fixture-only characterization; no production runtime change**<br>
Production behavior change: **no**

## Codex amendment: Linux-only hermetic scheduler characterization
(2026-11-01; active design)

The operator authorized replacing the fragile Windows Proactor audit/profile
route after its two pre-Worker STOPs. **Codex disposition: safety/design PASS
for implementation of this amended test boundary only.** This is not runtime
acceptance, implementation review PASS, or permission to merge. The earlier
Windows Proactor STOPs remain factual history; no further attempt may retry
that Windows route.

The effective test is Linux-only. On Windows (and other non-Linux platforms),
the new test module must explicitly skip before any Prefect import, environment
mutation, file creation, subprocess, or other Prefect side effect. The skip
decision may use only `sys.platform` and standard-library/pytest imports.
Linux CI uses the existing isolated `v3-prefect-poc` focused-test virtual
environment; local validation may use an isolated Linux environment.

The bounded Linux fixture retains operational requirements from historical
matrix rows 1–4 and 6–8 as restated below, but replaces historical row 5 and
all Windows-specific socket proof. It must use a fresh temporary root and empty
working directory, scrub ambient `PREFECT_*` and credentials — each child
inherits only the structural `PATH`/`LANG`/`LC_ALL` names plus, only if
present, the dynamic-loader path `LD_LIBRARY_PATH`, per the child-environment
rule below — pin only the required Prefect settings, use a temp SQLite store
and `Docket(url="memory://")`, and remove/reap its exact resources within
finite bounds. An OS-internal event-
loop `socketpair()` is allowed. The test must fail closed against application
or Prefect external network connections and all network listeners, using a
directly scoped audit/connection guard or dependency injection; it must not
start a Prefect API, event client, `background_worker`, other service, or any
process beyond the isolated test-owned probe child and its single bounded
read-only reader child. Each parent must retain and reap its exact child
handle; no other child process is permitted. Do not profile or audit
CPython's internal event-loop socketpair implementation.

**Child-environment rule (aligned 2026-11-01 to the implemented 10ffb969
harness; no safety boundary changes).** At each child boundary — the
test-owned probe child and its single bounded read-only reader child — the
explicit minimal environment inherits exactly the structural names
`PATH`/`LANG`/`LC_ALL` and the dynamic-loader path `LD_LIBRARY_PATH`, each
inherited only if present in the spawning parent's environment; nothing is
invented. `LD_LIBRARY_PATH` is structural, not state: it is the dynamic
loader's search path for the interpreter's own `libpython` shared core, so
passing it through is exactly what makes each test child use the same
CPython version as its parent; its value is value-scan-exempt exactly like
`PATH` (its name is still scanned like every name). Every other ambient
environment name, credentials included, is still refused and cleared before
the first Prefect import, and no environment value is ever rendered. The
fresh temporary roots, explicit temp SQLite store, isolated cwd, and pinned
Prefect settings remain pinned and unchanged. Each child's payload reports
its own `sys.version`, and the parent asserts equality with its own at both
child boundaries — probe and reader — as the fail-closed guard for the
silent wrong-core class. The pass-through exists because of an observed
`actions/setup-python` issue on the Linux CI runner: the tool-cache CPython
3.12.14 binary carries a `RUNPATH` naming its build host's
`/opt/hostedtoolcache` library directory (absent on the runner), so
setup-python exports the tool cache's `lib` directory through
`LD_LIBRARY_PATH` and the parent interpreter loads its true 3.12.14 core
only through it; a child whose scrubbed environment omits the variable
otherwise falls back to the distribution's libpython 3.12.3 from the loader
cache and runs that mixed 3.12.14/3.12.3 interpreter — observed dying with
`SIGSEGV` (returncode -11, empty stdout/stderr) inside the first Prefect
import, before any Python evidence could exist.

Implementation is test-only: add the Linux-characterization test and, if
needed, its isolated worker/reader harness under `tests/`; add the exact
`pydocket==0.27.1` pin to the optional `v3-prefect-poc` extra; and include the
new test in the existing focused Linux CI command. Do not add a production
caller or change the existing V3-05A adapter surface.

Effective Linux acceptance:

1. A single pinned UTC cron schedule yields exactly one persisted future
   `SCHEDULED` flow run. Its `created_by.type` is `SCHEDULE`, its `created_by.id`
   is the synthetic schedule id, and `auto_scheduled` is true. The timestamp is
   UTC-aware, after the pre-start snapshot, and no later than snapshot + 120 s.
2. Temp SQLite row counts are exactly one flow, deployment, schedule, and
   flow-run row, with zero task-run rows and no unrelated rows. A fresh,
   separately retained reader process opens the DB read-only, returns only the
   four approved fields, and leaves counts unchanged.
3. Record then clear Docket's default built-ins; register only
   `schedule_deployments`; queue it once; use exactly one retained
   `Worker(concurrency=1, schedule_automatic_tasks=False)` and one retained
   `run_at_most({key: 1})` task. Count genuine scheduler function entries
   with Python 3.12+'s `sys.monitoring` local `PY_START` event, scoped only to
   the exact raw scheduler code object; record `PY_RESUME` separately so
   coroutine await-resumptions cannot be mistaken for new invocations. Assert
   exactly one genuine entry and its resolved settings/thread, no queued or
   runnable successor after close, no flow/task execution, and no API,
   event-client, broad-background-worker, or other-service start. Do not wrap
   or replace the registered raw scheduler function. This function-only
   observer does not inspect or instrument CPython's internal socketpair.
   Pin and assert all six scheduler controls from the superseded item 7,
   including `PT0S`, `PT5M`, and the 3600-second loop interval.
4. Preserve the fixture DomainJob, checkpoint prefix, and semantic-outcome
   sentinel byte/value-identically. Use bounded monotonic deadlines and assert
   all worker, task, subprocess, DB, and loop resources are closed before
   removing the temporary root. No process or port sweeping.
5. No external network connection and no network listener are allowed. The
   loop's internal OS socketpair is permitted without CPython callsite,
   identity, or profiler assertions. No production `data/` or DB, credentials,
   cron, trading, Agent, or Gateway port may be accessed.
6. The characterization claims only the single scheduler materialization
   fact; no cadence, recovery, readiness, or semantic GREEN claim.

Windows skips are not Linux runtime evidence. A fixture/test failure is a
normal implementation finding and should be fixed and rerun. Immediately STOP
only if evidence shows an external network operation/listener, production or
credential access, or another safety-boundary violation. The operator
explicitly authorizes a draft PR before runtime acceptance so Linux CI can
provide that evidence. Do not merge until Codex records exact-head PASS, local
related validation passes, and the Linux `focused-tests`,
`v3-characterization`, and `full-suite` checks are all green.

**Codex safety review (2026-11-01): PASS for this amended design.** The new
platform gate is before Prefect loading, the runtime fixture remains temp-
root/SQLite/memory-Docket scoped, the pytest scenario starts exactly one
test-owned probe child and that probe starts exactly one bounded read-only
reader child, and the explicit no-external-network/no-listener boundary is
testable without depending on Windows CPython internals. This review approves
Claude Code to implement the test-only characterization, its narrow
harness/adapter, the optional dependency pin, and focused CI inclusion. It
does not approve a runtime result, implementation, PR contents, or merge;
those remain separate Codex review gates.

## Decision

Answer one bounded Prefect 3.8.8 question: in an independent temporary Prefect
SQLite store, can exactly one persisted future operational `SCHEDULED`
flow-run be materialized by Prefect's **own** deployment scheduler — the
function `prefect.server.services.scheduler.schedule_deployments` — invoked
**autonomously by exactly one in-process, test-owned Docket `Worker`**, with no
Prefect API server or endpoint, no broad background-worker task/service
registration in Docket's executable registry (passive import-time
population of Prefect's module-level `_PERPETUAL_SERVICES` is allowed and
recorded as metadata only — never executed — item 6), no Prefect flow or
task (`FlowRun`/`TaskRun`) execution — the one authorized execution is the
scheduler function itself, running exactly once as a single Docket task —
no Prefect flow worker/agent, and no domain/Agent/Gateway port?

The prior Windows-targeted architecture below remains preserved as history;
its zero-socket and exact-self-pipe constraints are superseded by the active
2026-11-01 Codex amendment above. The 2026-10-31 source review and the
2026-11-01 Windows audit/profiler STOP are not Linux runtime evidence and do
not block a draft PR. The active Linux acceptance criteria are the six items
in the amendment and the unchanged applicable operational/domain criteria
below. The pinned `pydocket` version is 0.27.1.

That STOP branch was exercised once: on 2026-10-28 the bounded probe was
attempted once and stopped at this ADR boundary, before any Worker or
service start, on an import-time service-registration gap — see "Codex
probe STOP (2026-10-28)" below, preserved as history. On 2026-10-31 the
operator clarified the boundary — passive import-time population of
Prefect's module-level `_PERPETUAL_SERVICES` global is allowed when
distinguished from actual Docket registration/execution — and Codex
recorded a revised-boundary source-based pre-probe PASS; the STOP is
thereby superseded **for the revised probe only, not erased**. The revised
probe was then attempted once (2026-10-31) and stopped during Prefect
settings/import — before any Worker was constructed or started — because
the duration environment strings then pinned (`0 seconds`/`5 minutes`)
are invalid for the pinned Pydantic timedelta parser; that stop is
recorded as a secondary pre-worker configuration failure only, never as
runtime acceptance. No runtime probe evidence and no implementation PASS
exist.

**Final stop note (2026-10-31, appended later the same day).** With the
duration strings corrected to the verified ISO-8601 forms (`PT0S`/`PT5M`),
the revised probe was attempted once more on the current Windows /
Python 3.14 host and was **stopped before any `Docket()` or `Worker()`
construction** by the Windows Proactor event-loop boundary: before the
probe coroutine body ran, `asyncio.run` began initializing its default
Proactor event loop, whose self-pipe attempts a loopback TCP socket — a
direct conflict with the frozen zero-socket (including loopback)
isolation boundary. This final stop is a host-platform boundary conflict,
recorded in "Codex final probe STOP (2026-10-31)" below; the earlier
2026-10-31 duration-string stop above remains secondary pre-worker
configuration history, and the two are not conflated. This platform
cannot satisfy row 5 as frozen; row 5 is not weakened, and no audit
suppression, socketpair workaround, Windows event-loop change, import
trick, or broader boundary relaxation is allowed. No runtime acceptance
evidence, no implementation PASS, and no implementation PR exist; the
source-based revised-boundary PASS remains design-only. *(Superseded
2026-10-31 for the precisely scoped bootstrap self-pipe boundary only —
see "Operator authorization: narrow Windows Proactor bootstrap self-pipe
exception (2026-10-31)"; every other socket remains forbidden and every
other statement here stands.)*

The materialized row is operational Prefect state only. It is not a DomainJob,
candidate, workflow occurrence, approval, trade, execution result, or semantic
GREEN. `SCHEDULED` does not mean the flow or task executed. No Prefect
operational state may create, mutate, infer, or promote business truth.

## Prior Codex STOP and the new, separate operator authorization

- **Prior Codex STOP (recorded against 05E2):** no worker of any kind had been
  authorized in 05A–05E2. Therefore no Prefect background Scheduler was ever
  started in those slices, and 05E2's single manual
  `POST /deployments/{id}/schedule` call is **not** autonomous Scheduler
  evidence — it is one synchronous, request-driven endpoint invocation on the
  05A-permitted ephemeral loopback API. The autonomous-scheduler question
  remained entirely open and was correctly stopped.
- **New operator authorization (separate from, and not implied by, any earlier
  one):** for this fixture-only probe, exactly one **in-process, test-owned
  Docket `Worker`** may be started to execute Prefect 3.8.8's own
  `schedule_deployments` function against an isolated temporary store.
- This authorization does **not** authorize: a Prefect flow worker or agent, a
  production service, production config or cron, any business port, V2/`master`,
  or trading behavior. Each of these remains vetoed.
- **Operator clarification (2026-10-31, revised scope):** the passive
  import-time population of Prefect 3.8.8's module-level
  `_PERPETUAL_SERVICES` registry is allowed and is **not** runtime
  execution — it is metadata in a Prefect global. The acceptance boundary
  must distinguish that Prefect registry from **Docket's executable
  registry/queue**, in which only `schedule_deployments` may ever be
  registered, queued, or executed (item 6; rows 3 and 6). Proceeding to a
  bounded runtime probe was authorized **only after** Codex's source-based
  pre-probe PASS was explicitly recorded; that PASS is recorded under
  "Codex revised-boundary source review PASS (2026-10-31)" below. The
  2026-10-28 STOP stands as history, superseded for the revised probe
  only.

## Codex pre-probe review disposition (2026-10-28)

Codex completed an independent safety review of this revised ADR and records a
**source-based PASS only** for the frozen safety architecture: exactly one
in-process, test-owned Docket `Worker` constructed with the literal
`concurrency=1`; only `schedule_deployments` registered with the Docket; no
Prefect API server or server lifecycle of any kind; no generic service
registry or perpetual-service registration (`background_worker`,
`register_and_schedule_perpetual_services`); no flow/task execution and no
business, Agent, or Gateway port anywhere in the probe; direct ORM fixture
creation in a scrubbed temporary SQLite store; zero sockets including
loopback; a bounded wait; and exact retained teardown handles. The exact
resolved `pydocket` distribution version must still be measured and recorded
in the isolated pinned environment **before any runtime probe** (item 2; STOP
if it cannot be recorded). That recording now exists as **package-resolution
evidence only** (item 2, recorded 2026-10-28): in a fresh temporary venv,
pip resolution for the exact optional Prefect trio produced Prefect 3.8.8,
FastAPI 0.154.0, SQLAlchemy 2.0.44, and `pydocket` 0.27.1; the `pydocket`
version was read from `importlib.metadata` only — no Prefect or Docket
module was imported and no service ran. Package resolution is explicitly
distinct from runtime probe evidence: it does not extend this source-based
PASS, and no runtime probe has run. This PASS is not runtime evidence and
not an implementation PASS — it approves only the ADR boundary for the
bounded probe; the exact implementation PR head and its validation evidence
remain subject to the separate post-probe Codex review gate below.

That PASS record is preserved above as pre-probe history of the frozen
boundary only. The subsequently attempted bounded probe was **stopped**
before any Worker or service start: Codex's disposition as of 2026-10-28
was **STOP — no runtime evidence**; see "Codex probe STOP (2026-10-28)"
below. On 2026-10-31 the operator clarified the boundary and Codex
recorded the revised-boundary source review PASS below; that STOP is
superseded for the revised probe only, not erased. Neither source-based
PASS ever became, or becomes, runtime evidence.

## Codex probe STOP (2026-10-28): import-time service registration gap

The bounded probe was attempted once and **stopped at this ADR boundary,
before any Worker or service start**. Codex's disposition is **STOP**: there
is no runtime acceptance evidence and no implementation PASS in any form, and
no implementation PR is opened.

**Guarantee gap (STOP cause).** The attempt exited during Prefect
settings/module import — no later probe stage was reached. Importing
`prefect.server.services.scheduler` necessarily executes
`prefect.server.services/__init__.py` first, and in pinned Prefect 3.8.8
that `__init__.py` imports **nine service modules** — the scheduler and
eight others — whose `@perpetual_service` decorators populate the
module-level `_PERPETUAL_SERVICES` registry at import time. The ADR
requirement that **only the scheduler service be registered** (item 6
registers only `schedule_deployments`; row 3 vetoes any extra registered
function or service) therefore **cannot be guaranteed using an ordinary
import**: the package initialization itself has all nine service modules populate
the registry — **14 entries in total at pinned 3.8.8**, not only the
scheduler. (Nine is the module-import count; fourteen is the
service-function entry count.) **No importlib bypass or any other import trick may be
used to evade package initialization** — such evasion is prohibited, not a
remediation.

Exact pinned source files (Prefect 3.8.8):

- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/services/__init__.py>
  — at package import, executes nine service-module imports:
  `cancellation_cleanup`, `db_vacuum`, `foreman`, `late_runs`,
  `pause_expirations`, `scheduler`, `telemetry`, `repossessor`, and
  `cleanup_reconciler`. STOP basis.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/services/perpetual_services.py>
  — the `@perpetual_service` decorator appends each decorated function to
  the module-level `_PERPETUAL_SERVICES` registry, so the nine module
  imports above populate that registry at import time with **14** decorated
  service functions in total at pinned 3.8.8. STOP basis.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/services/scheduler.py>
  — the target module: its own decorators run at import, and any ordinary
  import of it first executes the package `__init__` above.

**Secondary record (exact; non-blocking only if the gap above did not
exist).** During the same import exit, the scheduler duration environment
values `0` and `300`
(`PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME` and
`PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME`) were rejected as
invalid timedelta strings; the source settings model expects textual
duration strings (for example `0 seconds` and `5 minutes`). This formatting
issue is recorded as secondary and would be non-blocking **only if** the
registration-boundary gap did not exist; the gap does exist and is the STOP
cause, and the formatting issue was not worked around.

**Stopped state (exact).** No Docket `Worker` was constructed or started; no
API server, Prefect service loop, child reader, or flow/task ran; the socket
audit recorded zero connect/bind/listen attempts, including loopback; no
live repository DB or `data/` was touched — the temp root only was used.
Nothing was consumed; "Consumed and unconsumed semantics" below remains in
force unchanged.

**Later disposition (2026-10-31; supersedes this STOP for the revised
probe only — the STOP above is preserved as history, not rewritten or
erased).** The operator clarified the boundary: importing
`prefect.server.services.scheduler` through the package `__init__`
passively populates Prefect's module-level `_PERPETUAL_SERVICES` global
registry, and that passive import-time population is **allowed** under the
revised scope — it is metadata in a Prefect global, not Docket
registration, queueing, or execution, and no service runs merely because
the modules import. The acceptance boundary now distinguishes that Prefect
registry (recorded as import-time metadata only — item 6) from Docket's
executable registry and queue, where only `schedule_deployments` may be
registered, queued, or executed. Measured against the then-frozen wording
— "only the scheduler service be registered", with no allowance for
passive Prefect-global population — the 2026-10-28 STOP was correct; it is
superseded for the revised probe only. A factual count correction
(2026-10-31) is applied in place above: the nine imported service modules
populate the registry with **14** `@perpetual_service` entries in total at
pinned 3.8.8 — the STOP's earlier "nine services" wording counted modules,
not registry entries; the STOP's basis and meaning are unchanged. Codex's
revised-boundary source review (2026-10-31) records the pre-probe PASS in
the next section. The
secondary MIN/MAX formatting record above is also addressed: item 7 now
pins the exact corrected strings `0 seconds` and `5 minutes`. The revised
probe has not run; no runtime probe evidence exists.

**Duration-string correction and second attempt record (2026-10-31,
appended later the same day; every record above is preserved as
written).** The correction above — pinning `0 seconds` and `5 minutes` —
was itself invalid: those human phrases, too, are rejected by the pinned
parser. In an independent verification in the isolated venv, the pinned
**Pydantic timedelta parser was exercised directly with no Prefect import
in that verification**: `PT0S` resolves to `timedelta(0)` and `PT5M` to
`timedelta(minutes=5)`, while the bare strings `0`/`300`, the human
phrases `0 seconds`/`5 minutes`, and numeric strings are all rejected.
The latest corrected-boundary probe attempt (2026-10-31) accordingly
stopped during Prefect settings/import — the same pre-Worker import stage
as 2026-10-28 — because `0 seconds`/`5 minutes` are invalid for this
pinned parser. **No Docket `Worker` was constructed or started, and no
runtime acceptance evidence exists.** This stop is recorded as a
**secondary pre-worker configuration failure only, never as runtime
acceptance**. Item 7 now pins the verified ISO-8601 strings `PT0S` and
`PT5M`.

## Codex revised-boundary source review PASS (2026-10-31)

Codex owns this record. After the 2026-10-31 operator clarification, Codex
completed a source-based safety review of the revised boundary — against
the exact pinned Prefect 3.8.8 files already cited in this ADR and the
pinned `pydocket` 0.27.1 source — and records a **pre-probe PASS only**:

- `prefect/server/services/__init__.py` (3.8.8) passively imports the nine
  service modules, and the `@perpetual_service` decorators in
  `prefect/server/services/perpetual_services.py` append each service
  config to the module-level `_PERPETUAL_SERVICES` registry. **No service
  executes just because these modules import**: populating that Prefect
  global is import-time metadata, not runtime execution and not Docket
  registration.
- The prohibited broad entry points remain exactly
  `prefect.server.api.background_workers.background_worker` and
  `register_and_schedule_perpetual_services`; neither is called anywhere
  in the revised probe.
- The target `schedule_deployments` and its helper
  `_insert_scheduled_flow_runs` (`prefect/server/services/scheduler.py`)
  materialize `SCHEDULED` flow-run rows through their own DB sessions; the
  pinned source shows **no Prefect flow or task (`FlowRun`/`TaskRun`)
  execution and no events-client construction** on this path.
- `Docket(url="memory://")` resolves to the in-process `BurnerRedis` in
  `pydocket` 0.27.1 (the exact version recorded as resolution evidence in
  item 2) — no Redis/Sentinel or other network backend.

This PASS authorizes **only** the bounded revised probe. It is and remains
a **safety-architecture PASS only**: it does not replace an actual Prefect
runtime assertion. It is not runtime evidence, not an implementation PASS,
and not an implementation review; the exact implementation PR head and its
validation evidence remain subject to the separate post-probe Codex review
gate below. The corrected-boundary probe attempt it authorized
(2026-10-31) stopped during Prefect settings/import — no Worker was
constructed or started — because the duration strings then pinned
(`0 seconds`/`5 minutes`) are invalid for the pinned Pydantic timedelta
parser; that stop is a secondary pre-worker configuration failure only,
never as runtime acceptance. No runtime probe evidence and no
implementation PASS exist in any form. The subsequent attempt with the
corrected ISO-8601 strings was then stopped before any `Docket()`/
`Worker()` construction by the host Windows Proactor event-loop
loopback-socket boundary; see "Codex final probe STOP (2026-10-31)"
below. This PASS remains design-only.

## Codex final probe STOP (2026-10-31): Windows Proactor event-loop loopback socket conflict

*(History, preserved as written. Superseded 2026-10-31 for the precisely
scoped bootstrap self-pipe boundary only — see the next section; every
other fact recorded here stands, including that no bind, connect, listen,
or accept occurred in the stopped attempt and no coroutine body ran.)*

The revised bounded probe was attempted once on the current Windows /
Python 3.14 host, with the corrected ISO-8601 duration strings, and is
**STOPPED before the Docket `Worker`**. Codex's disposition is **STOP —
STOPPED BEFORE DOCKET WORKER, host event-loop loopback socket conflict**:
there is no runtime acceptance evidence, no implementation PASS, and no
implementation PR. The revised-boundary source review PASS above remains
**design-only**; the bounded probe itself did not pass and produced no
runtime evidence.

**What succeeded before the stop (exact).** The ISO-8601 duration
environment strings `PT0S` and `PT5M` passed the pinned Pydantic
timedelta parser check; Prefect 3.8.8 and its service modules imported
under the scrubbed temporary environment; and the passive
`_PERPETUAL_SERVICES` population was allowed, with its exact sorted
14-name set and count computed and **asserted in-process against the
expected list** before `asyncio.run` was called. That in-process
assertion is **not** a durable recording by this failed attempt:
`asyncio` loop initialization failed before the probe coroutine and
before the probe's result JSON could be emitted, so **no runtime
evidence artifact or result recording the names/count was emitted**.
The item-6/row-3 acceptance requirement that a successful future probe
record the exact sorted 14-name set and count stands unchanged.

**STOP cause (exact).** Before the probe coroutine body ran, Python 3.14
`asyncio.run` tried to initialize its default Windows
`ProactorEventLoop`. The audit hook raised on `socket.__new__` for a TCP
socket (`family=2`, `SOCK_STREAM=1`), with `fd=-1`; it prevented the
socket object from being created. No socket was successfully created, and
no bind, connect, listen, or accept occurred. Exact local stdlib source
on this host:

- `C:\Python314\Lib\asyncio\proactor_events.py` — `_make_self_pipe()`
  calls `socket.socketpair()`.
- `C:\Python314\Lib\socket.py` — `_fallback_socketpair()` creates an
  `AF_INET` loopback server and calls bind, listen, client connect, and
  accept.

That loopback self-pipe violates the still-frozen zero-socket boundary —
including loopback (item 8; row 5). **No audit suppression, no
socketpair workaround, no Windows event-loop change, no import trick,
and no broader boundary relaxation is allowed.**

**Stopped state (exact).** The `Docket()` and `Worker()` constructors
inside the coroutine were never reached: no Docket task or worker was
constructed or started, and no Prefect DB migration or fixture insert,
reader child, API/server/service, events-client construction, flow/task
run, repository/live-data access, or external network occurred. The only
observed attempt was the socket-object creation itself, prevented by the
audit.

**Row 5 consequence (not weakened).** Any `asyncio.run`-driven probe on
this host initializes the default Windows Proactor event loop, whose
self-pipe goes through `socket.socketpair()` and its `AF_INET` loopback
fallback, so this host **cannot satisfy row 5 as frozen** — zero socket
connects/binds/listeners of any kind including loopback. Row 5 is not
weakened, reinterpreted, or relaxed; the frozen acceptance matrix stands
unchanged and the probe remains stopped on this platform. The earlier
2026-10-31 duration-string stop above is a separate, earlier, secondary
pre-worker configuration failure and is not conflated with this final
host-boundary STOP.

## Operator authorization: narrow Windows Proactor bootstrap self-pipe exception (2026-10-31)

**Authorization record.** On 2026-10-31, after the final STOP above, the
operator explicitly authorized exactly one narrow exception to the frozen
zero-socket boundary (item 8; row 5): the **initial construction of the
probe's own Windows Proactor asyncio event loop may create its own
self-pipe** — the single `socket.socketpair()` call chain inside asyncio
loop construction — under the one-shot design below. The authorization
supersedes the frozen prohibition **only** for bootstrap's own Windows
Proactor asyncio self-pipe. It does **not** authorize, and leaves
unchanged the veto on, any Prefect, Docket, Redis, API, events-client,
reader, runtime, business, or external socket of any kind. Production
network, external sockets, Prefect API/events clients, Redis, services,
trading/business data, and DB boundaries are unchanged. The final STOP's
prohibitions — no audit suppression, no socketpair workaround, no
Windows event-loop change, no import trick, no broader boundary
relaxation — remain in force: the exception is not an audit suppression
and not an event-loop change; the permanent audit hook stays installed
and unweakened, and the bootstrap socket chain must be **proven** by the
probe, never excused.

**Local source evidence (Python 3.14.2, `C:\Python314\python.exe`; exact
lines read on this host 2026-10-31).**

- `C:\Python314\Lib\asyncio\runners.py:169` — `asyncio.run(main, *,
  debug=None, loop_factory=None)`; `:203-204` constructs
  `Runner(debug=debug, loop_factory=loop_factory)` and runs
  `runner.run(main)`.
- `C:\Python314\Lib\asyncio\runners.py:140-157` — `Runner._lazy_init`:
  with an explicit `loop_factory`, `:152-153` constructs the loop as
  `self._loop = self._loop_factory()` in one synchronous call frame
  **before** the coroutine is entered; without one, `:145-146` uses
  `events.new_event_loop()`.
- `C:\Python314\Lib\asyncio\events.py:792` — on Windows the default
  policy is imported from `windows_events`; `:726-732` —
  `new_event_loop()` returns `self._loop_factory()`.
- `C:\Python314\Lib\asyncio\windows_events.py:898-903` —
  `_WindowsProactorEventLoopPolicy._loop_factory = ProactorEventLoop` and
  `_DefaultEventLoopPolicy = _WindowsProactorEventLoopPolicy`: the
  Windows default loop is the Proactor loop.
- `C:\Python314\Lib\asyncio\windows_events.py:310-316` —
  `class ProactorEventLoop(proactor_events.BaseProactorEventLoop)` with
  `__init__(self, proactor=None)`: zero-argument constructible, so the
  class itself is a valid explicit `loop_factory`.
- `C:\Python314\Lib\asyncio\proactor_events.py:629-642` —
  `BaseProactorEventLoop.__init__` calls `self._make_self_pipe()` at
  `:639` (then, in the main thread only, `signal.set_wakeup_fd` on the
  client handle's fd at `:640-642` — no socket operation).
- `C:\Python314\Lib\asyncio\proactor_events.py:784-789` —
  `_make_self_pipe`: `self._ssock, self._csock = socket.socketpair()` at
  `:786`, both handles set non-blocking (`:787-788`),
  `self._internal_fds += 1` (`:789`). This is the loop's only self-pipe;
  `windows_events.py` defines no other `_make_self_pipe`.
- `C:\Python314\Lib\socket.py:658-672` — dispatch: `socketpair` uses the
  C function only if `_socket.socketpair` exists; otherwise `:670-672`
  sets `socketpair = _fallback_socketpair`. Verified on this host
  (2026-10-31, read-only attribute check; no socket created):
  `_socket.socketpair` does **not** exist on Windows, so
  **`_fallback_socketpair` is the active implementation of
  `socket.socketpair()` on this host**.
- `C:\Python314\Lib\socket.py:98` — `_LOCALHOST = '127.0.0.1'`: a
  literal constant; no name resolution exists anywhere on this path.
- `C:\Python314\Lib\socket.py:604-656` —
  `_fallback_socketpair(family=AF_INET, type=SOCK_STREAM, proto=0)`: the
  defaults are exactly `AF_INET`/`SOCK_STREAM`/`0` (`:604`), `AF_INET`
  selects `host = _LOCALHOST` (`:605-606`), and the exact operation
  order is: listener creation `socket(family, type, proto)` (`:619`);
  `bind((host, 0))` — exact loopback host, **ephemeral port 0**
  (`:621`); `listen()` (`:622`); `getsockname()` (`:624`); client
  creation `socket(family, type, proto)` (`:625`);
  `csock.setblocking(False)` (`:627`); `connect((addr, port))` to the
  bound ephemeral endpoint (`:629`, with the non-blocking connect's
  `BlockingIOError`/`InterruptedError` swallowed at `:630-631`);
  `csock.setblocking(True)` (`:632`); `accept()` on that listener
  (`:633`); listener close in the `finally` (`:637-638`); then the
  reciprocal checks — `ssock.getsockname() == csock.getpeername()` and
  `csock.getsockname() == ssock.getpeername()`, raising
  `ConnectionError` on mismatch (`:643-648`) — before returning
  `(ssock, csock)` (`:656`).
- `C:\Python314\Lib\socket.py:291-305` *(added 2026-10-31 with the
  listen/accept instrumentation concretization below; exact lines read
  on this host)* — the stdlib `socket.accept` wrapper that the `:633`
  `accept()` callsite enters: `fd, addr = self._accept()` (`:298`, the
  C `_accept` returning the raw fd and peer address) then
  `sock = socket(self.family, self.type, self.proto, fileno=fd)`
  (`:299`) — the construction site of the accepted socket object, the
  third and final socket object on this path, inheriting exactly the
  listener's family/type/proto — before `return sock, addr` (`:305`).
- `C:\Python314\Lib\asyncio\proactor_events.py:684-696` and `:774-782` —
  `BaseProactorEventLoop.close()` calls `_close_self_pipe()`, which
  cancels the self-read future, closes both handles and sets them to
  `None` (`:778-781`), and decrements `_internal_fds` back to its
  initial `0` (`:782`; `C:\Python314\Lib\asyncio\base_events.py:426`).
  After construction the loop only **uses** the existing pair — `recv`
  on `_ssock` (`:803`) and a one-byte `send` on `_csock` (`:830`) —
  with no further socket creation, bind, connect, listen, or accept
  anywhere in the loop's own machinery.

**Documented audit-event coverage (what a hook can see; what needs
instrumentation).** The documented CPython audit-events table for the
installed 3.14 line
(<https://docs.python.org/3/library/audit_events.html>) exposes exactly
these socket events: `socket.__new__` (`self, family, type, protocol`),
`socket.bind` (`self, address`), `socket.connect` (`self, address`),
and the resolution/send events (`socket.getaddrinfo`,
`socket.gethostbyaddr`, `socket.gethostbyname`, `socket.gethostname`,
`socket.getnameinfo`, `socket.getservbyname`, `socket.getservbyport`,
`socket.sendmsg`, `socket.sendto`, `socket.sethostname`). It documents
**no `socket.listen` event and no `socket.accept` event**. The locally
installed copy's argument rows for exactly those three events sit at
`C:\Python314\Doc\html\library\audit_events.html:706-716` —
`socket.__new__` (`:706-708`), `socket.bind` (`:710-712`),
`socket.connect` (`:714-716`) — and a full-text search of that
installed file finds no `socket.listen` or `socket.accept` entry
anywhere. The installed
stdlib's own audit test asserts the documented create/bind sequence
(`C:\Python314\Lib\test\test_audit.py:126-137`: `socket.gethostname`,
`socket.__new__`, `socket.bind` with the bind address in the args).
Consequences:

- A permanent `sys.addaudithook` hook sees — with arguments — every
  new-socket creation (`socket.__new__`), every bind (`socket.bind`),
  every connect (`socket.connect`), and every resolution attempt
  (`socket.getaddrinfo` and friends), so the bootstrap chain's
  listener and client creations, its one bind, and its one connect are
  auditable, and **any hostname resolution anywhere is a documented,
  hook-rejected event; no suppression is needed or permitted**.
- The hook cannot see `listen()` or `accept()` — they raise no audit
  events — and, on this Windows build, it cannot see the accepted
  socket's construction either: adopting an already-connected integer
  fd as `fileno` raises no `socket.__new__` event (exact C-source
  basis in the next bullet). **No broad audit suppression is
  permitted** to compensate, and **no `socket`/`_socket` method or
  attribute is patched or wrapped**. *(Concretized 2026-10-31; the
  earlier generic "direct one-shot instrumentation at the exact source
  callsites" wording is superseded by the mechanism fixed in the design
  section, item 4. Count corrected 2026-10-31 after Codex source
  review: the earlier text asserted three `socket.__new__` audit
  events, wrongly counting the accepted socket — the exact counts are
  two audit events and three socket objects.)* The un-audited
  `listen`/`accept`/accepted-socket construction are captured by a
  temporary, bounded `sys.setprofile` profiler — active only inside
  the single-thread synchronous loop-construction window — matching
  the exact stdlib source code objects and callsites (`socket.py:622`
  C `listen`; `socket.py:633` call into the `socket.accept` wrapper at
  `socket.py:291-305`; and the wrapper's `:299` construction call into
  `socket.__init__`, `socket.py:218-236` at `:224`) with exact
  socket-object identity and capturing the accepted socket and address
  from the `socket.accept` return plus the accepted socket's own
  `socket.__init__` frame, while the permanent `sys.addaudithook`
  continues, unchanged and unweakened, to reject every socket event
  occurring outside the exact bootstrap call chain.
- **Accepted-socket audit-emission fact (corrected 2026-10-31;
  identified by Codex source review).** The official CPython v3.14.2
  primary source
  <https://github.com/python/cpython/blob/v3.14.2/Modules/socketmodule.c>
  fixes when `socket.__new__` is emitted: the `_socket.socket.__init__`
  implementation `sock_initobj_impl` (clinic `:5604-5615`, function
  `:5612`) contains exactly two `socket.__new__` audit sites — the
  new-socket path at `:5634-5637`, which on the Windows build fires
  only when `fdobj == NULL || fdobj == Py_None` (`:5629-5632`; that
  guard is compiled out on non-Windows builds), and the Windows
  bytes-descriptor duplication path at `:5653-5657`. When `fileno` is
  a non-`None` integer — exactly the accepted-socket case, the stdlib
  wrapper constructing `socket(self.family, self.type, self.proto,
  fileno=fd)` at `C:\Python314\Lib\socket.py:299` from the `:298`
  `_accept()` fd — the `else` path at `:5678-5681` parses it with
  `PyLong_AsSocket_t(fdobj)` and emits **no** `socket.__new__` audit
  event. The bootstrap chain therefore raises exactly **two**
  `socket.__new__` audit events (listener `socket.py:619`, client
  `:625`) while constructing exactly **three** socket objects; the
  accepted socket is invisible to the audit hook and is provable only
  through the bounded item-4 profile trace.

## One-shot bootstrap self-pipe exception design (2026-10-31)

The exception admits **only** the following, and nothing else:

1. **Single occurrence, same thread, exact chain.** The only permitted
   socket activity is the creation of the **initial** Proactor loop's
   self-pipe, performed synchronously **in the same thread** inside the
   exact chain `ProactorEventLoop(...)` →
   `BaseProactorEventLoop.__init__` (`proactor_events.py:639`) →
   `_make_self_pipe` (`proactor_events.py:784-789`) →
   `socket.socketpair()` (`:786`) → `_fallback_socketpair`
   (`socket.py:604-656`, whose `:633` `accept()` enters the stdlib
   `socket.accept` wrapper, `socket.py:291-305`). Anything outside
   these call frames — a different thread, a different callsite, a
   second loop, or a retry — is STOP; the socket-related profile-event
   scope for the window, and the exact frames and callsites every
   socket-related event must match, are fixed by item 4 (unrelated
   non-socket profile events lie outside that scope and are neither
   rejected nor allowlisted by it).
2. **Exactly one pair.** Exactly one `socketpair()` call producing
   exactly one `AF_INET`, `SOCK_STREAM`, `proto=0` connected pair (the
   two returned handles). The host must be the exact literal `127.0.0.1`
   loopback constant (`socket.py:98`, `:605-606`); the port must be
   ephemeral only (bind to port `0`, `socket.py:621`). No hostname
   resolution, no arbitrary loopback address, no extra socket, no
   retry, no import-time transport, and no hidden process.
3. **Exact operations, order, and counts (audit-event count corrected
   2026-10-31 after Codex source review).** Within that one call,
   exactly, per the source order: one listener `bind` to
   `('127.0.0.1', 0)`; one `listen()` on that listener; one client
   `connect` to the bound ephemeral endpoint; one `accept()` from that
   listener; reciprocal peer/local address equality of the two resulting
   handles (`socket.py:643-648`); and the listener must close before the
   pair is returned (`:637-638`). Three socket objects are constructed
   in total — the listener (`:619`), the client (`:625`), and the
   accepted socket, which is constructed not by the `:633` `accept()`
   callsite itself but inside the stdlib `socket.accept` wrapper that
   callsite enters (`C:\Python314\Lib\socket.py:291-305`): the
   wrapper's C `self._accept()` (`:298`) returns the raw `(fd, addr)`,
   and its `:299` constructs the accepted socket object as
   `socket(self.family, self.type, self.proto, fileno=fd)`, so the
   accepted socket inherits exactly the listener's
   family/type/proto. **The audit-event count is exactly two, not
   three:** the accepted socket's `:299` construction passes the
   integer `fd` as `fileno`, and on the Windows build that integer-fd
   adoption path emits **no** `socket.__new__` audit event (CPython
   v3.14.2 `Modules/socketmodule.c`: in the `_socket.socket.__init__`
   implementation `sock_initobj_impl`, the audit sites are the
   no-fileno new-socket path `:5634-5637`, Windows-guarded
   `:5629-5632`, and the Windows bytes-duplication path `:5653-5657`;
   the integer-fd `else` path `:5678-5681` parses
   `PyLong_AsSocket_t(fdobj)` with no audit call). The probe must
   record and assert this exact trace — exactly two `socket.__new__`
   audit events (listener `:619`, client `:625`), each with exactly
   `family=AF_INET`, `type=SOCK_STREAM`, `proto=0`; the audited bind
   and connect; and the profiled socket-related
   listen/accept/accepted-socket/close trace of item 4 — in the exact
   source order, and STOP on any deviation,
   on any socket event outside the chain, on any count mismatch
   (exactly two `socket.__new__` events and exactly three socket
   objects — no more, no fewer of either), on any `socket.__new__`
   event attributable to the accepted socket, or on any
   family/type/proto mismatch.
4. **Instrumentation and proof (concretized 2026-10-31: bounded
   `sys.setprofile`; never socket-method patching).** The
   implementation uses the permanent `sys.addaudithook` — installed
   before the window, unchanged during and after, never removed or
   disabled, and inside the window admitting only the exact chain
   events (the two `socket.__new__` creations — listener and client;
   the accepted socket's construction raises no audit event on this
   Windows build — the one bind, the one
   connect) — plus **one temporary profiler installed through
   `sys.setprofile` and nothing else**: no `socket` or `_socket`
   method, attribute, or module object is patched, wrapped, replaced,
   or intercepted, because the documented audit table covers
   `listen`/`accept` with no event. Documented semantics relied on
   (official Python 3.14 `sys` documentation,
   <https://docs.python.org/3.14/library/sys.html#sys.setprofile>): the
   profile function takes `(frame, event, arg)`; `'c_call'` /
   `'c_return'` / `'c_exception'` carry **the C function object** as
   `arg`; `'call'` / `'return'` carry the **current stack frame**, with
   `'return'` carrying the value about to be returned; and the docs
   state "the function is thread-specific". The profiler is installed
   immediately before the synchronous loop-construction call, inside
   the probe-owned loop-factory wrapper, and removed immediately after
   loop construction returns (`sys.setprofile(None)`); it is never
   active during the Worker or any runtime phase and is never
   reinstalled (item 6). Inside that single-thread window it must
   match, exactly:
   - **Exact listen.** Exactly one `'c_call'`/`'c_return'` pair whose
     frame is the exact stdlib `_fallback_socketpair` code object with
     the event occurring at the `socket.py:622` callsite line, whose
     `arg` is the `listen` bound method with `arg.__self__` **being**
     the captured listener socket object.
   - **Exact accept.** Exactly one `'call'` event whose frame is the
     exact stdlib `socket.accept` code object
     (`C:\Python314\Lib\socket.py`, `co_firstlineno` 291) entered at
     the `socket.py:633` callsite line, whose `frame.f_back` is the
     `_fallback_socketpair` frame and whose `self` (frame locals)
     **is** that same captured listener; inside it, the C
     `self._accept()` (`:298`) appears as a `'c_call'`/`'c_return'`
     pair whose `_accept` bound-method `arg.__self__` **is** the
     listener.
   - **Accepted socket and address captured (construction proof
     corrected 2026-10-31 after Codex source review).** The `'return'`
     event of that `socket.accept` frame carries `(accepted_socket,
     address)` (`:305`); both are captured. The accepted socket's
     construction is itself profile-captured: the wrapper's `:299`
     callsite enters the stdlib `socket.__init__` code object
     (`C:\Python314\Lib\socket.py:224`, `co_firstlineno` 224, class at
     `:218`, forwarding to the C `_socket.socket.__init__` at `:236`)
     in exactly one `'call'` event whose `frame.f_back` **is** that
     `socket.accept` frame at the `:299` line (the listener `:619` and
     client `:625` constructions enter the same code object from the
     `_fallback_socketpair` frame and are not this event); the probe
     asserts that frame's `fileno` local **equals** the `fd`
     frame-local of the `socket.accept` frame (populated by the
     `:298` `_accept()` return before the `:299` callsite runs), that
     its `family`/`type`/`proto` locals **exactly equal** the captured
     listener's, and that the frame's `self` local **is** the
     `accepted_socket` carried by the `:305` return tuple (and the
     accept frame's `sock` local). The **two** socket objects captured
     via their `socket.__new__` audit events (whose documented
     arguments carry the object, family, type, protocol) must then
     satisfy by identity: the listen/accept identity object **is**
     the listener-creation audit object; the remaining audit-created
     object **is** the client; and the profile-captured accepted
     socket **is neither** audit object — it is the third socket
     object, carried by profile evidence only, never by a
     `socket.__new__` audit event.
   - **Thread state.** The thread id recorded at profiler install must
     equal the loop-factory thread id; every profile event arises in
     that same thread (guaranteed by the documented thread-specific
     semantics and asserted anyway); and `threading.enumerate()`
     immediately before the window and immediately after loop
     construction must show **no other active thread** besides the
     loop-factory thread.
   - **Socket-related events only.** The temporary profiler logs
     every socket-related call in the bootstrap window, not every
     unrelated profiler callback. A C-call is socket-related when its
     bound function has a `__self__` that is a `socket.socket`
     instance; record call/return/exception, method name, frame code
     object and line, owner identity. Python calls/returns to the
     exact stdlib `socket.accept`, `socket.close`, and
     `socket.__init__` code objects are also socket-related and
     recorded. Ignore unrelated non-socket profile events; they are
     not STOP.
   - **Exact socket trace.** Permit and assert the complete expected
     socket call trace only: listener
     create/bind/listen/getsockname/close; client
     create/setblocking(False)/connect/setblocking(True); `_accept`
     on listener; accepted socket `__init__(fileno=fd)` and
     `socket.accept` return; reciprocal getsockname/getpeername
     checks; then the Proactor's setblocking(False) on
     accepted/client. Capture one listener close at fallback finally
     `socket.py:637-638`, via the stdlib `socket.close` wrapper
     `socket.py:507-511` (which calls `_real_close` at `:511`; the
     `_real_close` function and its C close call `_ss.close(self)` sit
     at `socket.py:503-505`, the close call at `:505`): the profile
     must match `socket.close` called from the fallback `finally` at
     `:638` and the bound C `close` call from `_real_close` at `:505`,
     both on the listener object, and verify
     it is fd=-1 before fallback returns. Keep actual close of the
     two loop sockets outside profile; after `loop.close()` verify
     fd=-1 and `_internal_fds==0`. `signal.set_wakeup_fd(_csock.fileno())`
     at `proactor_events.py:642` is an allowed loop handle setup, not
     a socket method call.
   - **Fail closed.** Any socket-related profile event not matching
     those exact methods, code objects/callsites, object identities,
     addresses, order, counts, or the same thread is immediate STOP.
     Permanent audit hook still checks every audit event and rejects
     any unexpected socket audit event. The profile is
     single-thread-only; prove no other active thread during the
     window.
   - **Listener close and same-pair proof.** After the window closes,
     the probe asserts on the captured listener that its fd was
     already closed inside the window — `listener.fileno() == -1`,
     proving the `:637-638` `finally` closed it before
     `_fallback_socketpair` returned (an open fd cannot close itself
     later) — asserts by object identity that the loop's two self-pipe
     handles are exactly the client and the accepted socket
     (`loop._ssock is accepted_socket` and `loop._csock is
     client_socket`; `proactor_events.py:786`), then independently
     re-verifies the reciprocal peer/local equality on the captured
     pair (`ssock.getsockname() == csock.getpeername()` and
     conversely), mirroring `socket.py:643-648`.
   The probe **fails closed** if the callsite, the arguments, or the
   handles cannot be proved exactly.
5. **Handles captured and reaped.** The two self-pipe handles are
   captured at creation — proven by the item-4 identity matches to be
   exactly the client (`:625` audit-captured creation) and the
   accepted socket (profile-captured `socket.accept` `:299`
   construction, `:305` return) — and must be
   closed/reaped by `loop.close()` (`proactor_events.py:684-696` →
   `:774-782`): both captured handles verified closed
   (`fileno() == -1`) and the loop's `_internal_fds == 0`. The
   captured listener is already closed by then (`fileno() == -1`,
   item 4). No surviving handle or fd.
6. **Window discipline.** The exception window opens only at the
   synchronous loop-construction call and closes immediately when loop
   construction returns; it never reopens. The item-4
   `sys.setprofile` profiler is installed immediately before that
   synchronous loop-construction call and removed immediately after
   loop construction returns; it is never active during the Worker or
   any runtime phase. The loop is constructed
   before coroutine entry through an **explicit `loop_factory`** — a
   probe-owned zero-argument wrapper around `asyncio.ProactorEventLoop`
   (`windows_events.py:313`), invoked by `Runner`
   (`runners.py:140-157`) — with every other check retained; the
   default Proactor loop is constructed unchanged (no selector-loop
   switch or other event-loop change is used or permitted to evade the
   boundary). Every socket event or operation outside the window is
   forbidden and remains STOP: in particular the reader child and the
   entire post-bootstrap runtime stay zero-socket, and no Prefect,
   Docket, Redis, API, events-client, or business socket ever becomes
   permitted.

## Bootstrap self-pipe exception source review (2026-11-01): Codex PASS — design/source review only

Codex owns the review decision. After the 2026-10-31 operator
authorization above, the implementer (Claude Code) prepared the
source-based findings below against the local Python 3.14.2 stdlib
source on this host. An earlier implementer-authored PASS was withdrawn
on 2026-10-31 under AGENTS.md's no-self-approval rule. Codex independently
reviewed the corrected source basis and bounded instrumentation design
on 2026-11-01 and records the disposition below. This review covers the
design only; runtime instrumentation still must prove the exact trace.

**Correction (2026-10-31, identified by Codex source review of this
ADR):** these findings as first written contained a material factual
error — they asserted that the accepted socket produces a third
`socket.__new__` audit event. It does not: on the Windows build the
integer-fd adoption at `C:\Python314\Lib\socket.py:299` emits no such
audit event, per the official CPython v3.14.2 C source cited in the
findings and in the audit-coverage section above, so the exact counts
are **two `socket.__new__` audit events and three socket objects**,
the accepted socket being profile-tracked only. The affected
statements are corrected in place below; the correction is recorded as
Codex-identified. At the time of that correction the review disposition
was still pending; the current Codex disposition is recorded below. The
correction itself is not runtime evidence.

**Review basis (read 2026-10-31).** Local source:
`C:\Python314\Lib\asyncio\windows_events.py:310-316, 898-903`;
`C:\Python314\Lib\asyncio\events.py:726-732, 792`;
`C:\Python314\Lib\asyncio\proactor_events.py:629-642, 684-696,
774-789, 803, 830`; `C:\Python314\Lib\socket.py:98, 218-236, 291-305, 604-656,
658-672`; `C:\Python314\Lib\asyncio\base_events.py:426`. Documented
audit events: the CPython audit-events table for the installed 3.14
line (<https://docs.python.org/3/library/audit_events.html>), its
locally installed copy
`C:\Python314\Doc\html\library\audit_events.html:706-716` (the
`socket.__new__`/`socket.bind`/`socket.connect` argument rows; no
`socket.listen`/`socket.accept` row anywhere in the installed table —
**no listen/accept audit event exists**), and the installed
`C:\Python314\Lib\test\test_audit.py:126-137`. Primary C source for
the audit-emission conditions (read 2026-10-31 against the exact
v3.14.2 tag): official CPython
<https://github.com/python/cpython/blob/v3.14.2/Modules/socketmodule.c>
— `sock_initobj_impl`, the `_socket.socket.__init__` implementation
(clinic `:5604-5615`, function `:5612`), whose only two
`socket.__new__` audit sites in the entire file are the no-fileno
new-socket path `:5634-5637` (Windows-guarded `:5629-5632`) and the
Windows bytes-duplication path `:5653-5657`, while the integer-fd
`else` path `:5678-5681` (`PyLong_AsSocket_t(fdobj)`) emits none —
the basis of the accepted-socket count correction. Documented profiler
semantics: Python 3.14 `sys.setprofile`
(<https://docs.python.org/3.14/library/sys.html#sys.setprofile>) — the
profile function takes `(frame, event, arg)`; `'c_call'` /
`'c_return'` / `'c_exception'` carry **the C function object** as
`arg`; `'call'` / `'return'` carry the **current stack frame**, with
`'return'` carrying the value about to be returned; and "the function
is thread-specific". Host branch fact: `_socket.socketpair` absent on
Windows (read-only attribute check; no socket created), so
`socket.py:670-672` makes `_fallback_socketpair` the active
`socketpair`.

**Findings.** The local source supports every constraint of the design.
The Windows default and explicitly-factorable loop is `ProactorEventLoop`
(`windows_events.py:898-903`, `:310-316`); its construction synchronously
creates exactly one self-pipe through a single `socket.socketpair()`
call (`proactor_events.py:639`, `:784-789`); on this host that is
`_fallback_socketpair` (`socket.py:670-672`), whose defaults are exactly
`AF_INET`/`SOCK_STREAM`/`proto=0` (`:604`), whose host is the literal
`'127.0.0.1'` constant (`:98`, `:605-606`), and whose body performs
exactly one bind to `('127.0.0.1', 0)`, one listen, one getsockname,
one client creation, one connect to that bound ephemeral endpoint, one
accept — which enters the stdlib `socket.accept` wrapper
(`C:\Python314\Lib\socket.py:291-305`, verified read on this host
2026-10-31), whose C `self._accept()` (`:298`) returns the raw
`(fd, addr)` and whose `:299` constructs the accepted socket object as
`socket(self.family, self.type, self.proto, fileno=fd)` — so the
accepted socket is constructed inside the wrapper, not by the `:633`
accept() callsite itself, and is the third socket object on this path —
the mandatory listener close, and the reciprocal peer/local
equality checks (`:619-656`, with the accepted-socket construction at
`:299` inside the wrapper) — with no other socket creation, bind,
connect, listen, or accept anywhere in the loop-construction path.
**Corrected in place (2026-10-31, after Codex source review of these
findings):** the accepted socket is **not** accompanied by a third
`socket.__new__` audit event. Its `:299` construction passes the
integer `fd` as `fileno`, and in the official CPython v3.14.2
`Modules/socketmodule.c` the `_socket.socket.__init__` implementation
`sock_initobj_impl` emits `socket.__new__` only in the no-fileno
new-socket path (`:5634-5637`, Windows-guarded `:5629-5632`) and the
Windows bytes-duplication path (`:5653-5657`); the integer-fd `else`
path (`:5678-5681`, `PyLong_AsSocket_t(fdobj)`) emits none. The exact
expected audit count on this Windows host is therefore **two**
`socket.__new__` events — listener (`socket.py:619`) and client
(`:625`) — with exactly three socket objects, the third (accepted)
provable only through the profiled `socket.accept` return and
`socket.__init__` frame at `:299`. The earlier three-audit-event claim
(counting `:299`) was a material factual error in these findings;
design items 3-4, row 5, and the disposition language are corrected
to match this source.
`Runner` accepts an explicit `loop_factory` and constructs the loop
before coroutine entry (`runners.py:140-157`), so the exception window
can be bounded to the constructor's synchronous frame. `loop.close()`
reaps both handles and returns `_internal_fds` to its initial `0`
(`proactor_events.py:684-696`, `:774-782`; `base_events.py:426`), and
the loop's later self-pipe use is confined to send/recv on the existing
pair (`:803`, `:830`). The documented audit table exposes
`socket.__new__`, `socket.bind`, and `socket.connect` with arguments and
**no** `socket.listen`/`socket.accept` event, and the installed test
asserts the documented create/bind sequence (`test_audit.py:126-137`) —
so the exception's listener and client creations, bind, and connect
are hook-observable, while listen, accept, and — on this Windows
build — the accepted socket's integer-fd construction raise **no**
audit event and therefore require
exactly the bounded one-shot `sys.setprofile` instrumentation the
design prescribes (documented semantics cited in the review basis
above); the precise per-call audit-event and profile-event sequence
emitted at runtime remains unverified and the bounded probe must record
and match it exactly. Codex finds no source-based reason to grant any
permission broader than this design.

**Codex disposition (2026-11-01): PASS — design/source review only.**
The local Python 3.14.2 sources and the official CPython v3.14.2 C source
support the narrowly scoped bootstrap exception: the Windows Proactor
constructs one self-pipe through the exact AF_INET loopback fallback;
the audit table exposes creation/bind/connect but not listen/accept; the
accepted integer-fd wrapper emits no third `socket.__new__` event; and
the documented profiler interface can capture the exact socket call
frames and returned accepted handle in the single-thread loop-factory
window. This PASS authorizes only proceeding to the bounded probe. It is
not runtime evidence, does not prove profiler behavior, is not an
implementation PASS, and is not an implementation review.

The bounded probe must assert the **exact event trace** — the two
documented `socket.__new__` audit events (listener, client), each with
`AF_INET`/`SOCK_STREAM`/`proto=0` and no third audit event; the audited
bind/connect; and the profiled socket-related listen/accept/accepted-
socket-construction/close calls, exact code objects, callsites, counts,
identities and addresses in source order; the ephemeral-port bind, the
reciprocal address equality, listener closure before fallback return,
and post-`loop.close()` reap (`fileno() == -1`, `_internal_fds == 0`).
Any unexpected socket event, missing trace element, mismatch, or
unprovable handle remains **STOP**. The post-probe implementation review
gate below is unchanged.

## Bounded probe STOP (2026-11-01): stopped during the bootstrap self-pipe on the first listener `socket.__new__`

The one bounded runtime attempt authorized by the 2026-11-01
design/source review PASS was run **once** and **stopped during the
bootstrap self-pipe itself**: the audit hook stopped on the first
listener `socket.__new__` — the `_fallback_socketpair`
listener-creation callsite, `socket.py:619` — before the self-pipe pair
was constructed, and therefore before the probe coroutine body ran and
before any `Docket()` or `Worker()` construction. This is a recorded
STOP only — **not runtime acceptance, not a PASS of any acceptance row,
and not an implementation PASS**. The 2026-11-01 design/source review
PASS above remains design-only, and no implementation PR is opened. The
attempt was **not retried**; no runtime acceptance evidence exists in
any form.

**Exact evidence (as recorded in the attempt's `result.json`):**

- Pinned interpreter: Python 3.14.2.
- Isolated temp root:
  `D:\Dev\cache\temp\v3-05e3-runtime-selfpipe-20261101`.
- Process exit code: `1`.
- `result.json` records: result **probe STOP**; exception `RuntimeError:
  socket operation prohibited: socket.__new__`; `bootstrap_audit_events`
  is empty (`[]`); the bounded bootstrap-window profile captured exactly
  **2** socket-related events — the `socket.__init__` call at the
  fallback `:619` callsite and its return; no child process and no
  events client; the bootstrap window closed; `trace_verified` is
  `false`.
- Exactly **one** unexpected audit attempt is recorded: a
  `socket.__new__` with `family=2`, `type=1`, `proto=0`, recorded by
  object identity only. This ADR records the observed audit STOP and
  claims no reason for the rejection beyond it; no raw socket repr is
  recorded.
- No bind, connect, listen, or accept occurred. No DB access, no
  `Docket()`/`Worker()` construction, and no runtime work of any kind
  occurred.

**Consequence.** The frozen acceptance matrix (all 8 rows) and the
one-shot bootstrap self-pipe exception design (items 1–6, including the
item-4 instrumentation proof requirements) stand unchanged: no row is
passed, weakened, or reinterpreted, and any future attempt must still
prove the exact two-`socket.__new__`-audit-event / three-socket-object
trace or STOP. **Codex record review (2026-11-01): STOP confirmed.** The
record matches the isolated run result; the audit rejection reason is
unresolved, so this review authorizes no retry. Per AGENTS.md the
implementer does not self-approve.

## Autonomous Docket invocation vs 05E2's manual endpoint

| | 05E2 (consumed) | 05E3 (this probe) |
|---|---|---|
| Driver | One manual `POST /deployments/{id}/schedule` HTTP call by the test | No HTTP anywhere: a queued execution of `schedule_deployments` picked up by one in-process Docket `Worker` |
| Serving runtime | 05A-permitted ephemeral loopback API server (started, then reaped) | None — no API server, lifespan, or endpoint is started |
| Scheduler code | Endpoint handler calls the deterministic materializer synchronously with explicit `min_runs=max_runs=1` window kwargs | Prefect's own scheduler function reads its bounds from `get_current_settings().server.services.scheduler`, derives its selection and window from its own internal `now("UTC")` (no fixed anchor can be supplied to it), and inserts rows through its own sessions |
| Evidence class | Request-driven materialization | Service-driven (Prefect's perpetual-service machinery on a Docket) |

05E3 does not relax any 05E2 fact; it reuses the same pinned environment and
store-fixture discipline and answers the next question only.

## Superseded Windows-specific probe architecture (historical only; zero-socket / exact Proactor self-pipe constraints replaced by the active 2026-11-01 Linux-only amendment above)

1. **Prohibited start paths.** Never start or enter: the Prefect API server or
   its lifespan; `prefect.server.api.background_workers.background_worker`;
   any class-based `Service.running`/`run()` service loop (the pre-Docket
   machinery); or `register_and_schedule_perpetual_services`. At 3.8.8,
   `background_worker` is the broad path — it constructs a `Worker(docket)`,
   registers a broad task collection via
   `docket.register_collection("prefect.server.api.background_workers:task_functions")`,
   and then calls `register_and_schedule_perpetual_services`, which registers
   **every** enabled entry of the `_PERPETUAL_SERVICES` registry and adds each
   as a recurring Docket task (`docket.register(config.function)` plus
   `docket.add(config.function, key=...)` with docket `Perpetual` recurrence).
   None of that may run in this probe. Ordinary import of
   `prefect.server.services.scheduler` — which passively populates the
   module-level `_PERPETUAL_SERVICES` global through the package
   `__init__` — is itself neither a prohibited start path nor a prohibited
   registration under the revised scope: that Prefect global is metadata,
   not Docket's executable registry, and no service runs merely because
   the modules import (item 6 records it; the disposition in "Codex probe
   STOP (2026-10-28)" explains the distinction).
2. **Environment.** Fresh OS temporary root outside the checkout; empty child
   cwd inside it; remove every inherited `PREFECT_*` variable before applying
   only the exact test pins/profile from 05A/05E2 (`prefect==3.8.8`, the
   FastAPI `<0.155` bound, `sqlalchemy==2.0.44` from the optional
   `v3-prefect-poc` extra and its loader gate). Prefect 3.8.8 declares its
   Docket dependency as `pydocket>=0.23.1` with **no upper bound**, and
   Docket is the actual autonomous execution substrate of this probe, so
   the exact resolved Docket version is behavior-bearing: **before any
   runtime probe**, the exact resolved `pydocket` distribution version in
   the pinned environment is recorded as evidence.
   **Pre-probe resolution evidence (recorded 2026-10-28):** in a fresh
   temporary venv, pip resolution for the exact optional Prefect trio
   above (`prefect==3.8.8`, the FastAPI `<0.155` bound,
   `sqlalchemy==2.0.44`) produced Prefect 3.8.8, FastAPI 0.154.0,
   SQLAlchemy 2.0.44, and `pydocket` **0.27.1**. The `pydocket` version
   was read from `importlib.metadata` only; no Prefect or Docket module
   was imported and no service ran. This is package-resolution evidence
   only, explicitly distinct from runtime probe evidence: no runtime probe
   has run and no runtime probe evidence exists. No version may be
   invented, no pin is added before the probe passes, and if the resolved
   version cannot be recorded, STOP at this ADR — do not probe. All files
   stay inside the temp root; never
   enumerate, stat, open, move, replace, or modify repository `data/` or
   `data/trader.db`. Any path escape from the temp root is STOP.
3. **Store and Docket.** Explicit local Prefect SQLite database file inside
   the temp root, set through the scrubbed profile. The Docket is constructed
   explicitly as `Docket(url="memory://")` — the pinned 3.8.8 default server
   Docket URL — so the queue is in-process memory with no Redis/Sentinel or
   other network backend; in the pinned `pydocket` 0.27.1 source, the
   `memory://` URL resolves to the in-process `BurnerRedis`.
4. **Fixture creation without any server or events.** Create exactly one
   synthetic flow metadata row (fixed name, no flow body), exactly one active
   synthetic deployment, and exactly one active schedule for it — inserted as
   **direct SQLAlchemy ORM rows** through a session on the pinned 3.8.8
   `prefect.server` ORM models in that temp store. Direct SQLAlchemy ORM row
   insertion is the **only** permitted creation method; any substitute must
   first be proven, in this ADR before use, to emit no Prefect server events
   over no HTTP. The public model layer is vetoed for creation: at 3.8.8
   `prefect.server.models.deployments.create_deployment` emits
   `prefect.deployment.created` through
   `emit_deployment_created_event`/`PrefectServerEventsClient()` (and the
   update/delete/status paths emit likewise), so no
   `PrefectServerEventsClient` construction, no event emission, no API
   client, no endpoint, no server lifecycle, and no task registration may
   occur during creation — any such attempt is an immediate STOP. No
   entrypoint, parameters, storage, infrastructure, business port, or
   production config exists in the fixture.
5. **Schedule and dynamic acceptance window (no fixed instant).** Prefect
   3.8.8's scheduler admits no fixed anchor: `schedule_deployments` derives
   its deployment selection and its `_collect_flow_runs` window from its own
   internal `now("UTC")` (`start_time=right_now`,
   `end_time=right_now + max_scheduled_time`), and no instant can be passed
   into it. The probe therefore does not attempt to freeze Prefect's wall
   clock and does not target the 05E2 fixed instant. Instead, the single
   active schedule is one synthetic **UTC** cron firing once per minute
   (`* * * * *`, UTC-explicit, no host timezone), and immediately **before**
   the worker starts the probe captures one UTC snapshot (`snapshot`).
   Acceptance is dynamic and strictly bounded: exactly one persisted,
   UTC-aware `SCHEDULED` `scheduled_time` strictly after `snapshot` and no
   later than `snapshot + 120 seconds`. The 120 s bound is the exact sum
   **60 s + 60 s**: the scheduler execution — and therefore its internal
   `now("UTC")` — may land anywhere inside the fixed **60-second** monotonic
   observation deadline (item 8), so it is at or after `snapshot` and at
   most `snapshot + 60 s`; a once-per-minute UTC cron then fires within a
   further 60 s of that internal now. The probe **accepts** the resulting
   dynamic fire time; it **never waits** for that fire time, and the
   observed drift is recorded as evidence. The scheduler's
   `server.services.scheduler.max_scheduled_time` horizon is one of the six
   test-only control pins of item 7 — there, the small explicit bound of
   **5 minutes**, small enough to bound materialization and necessarily
   large enough to include the single expected fire. The matching item-7
   `min_scheduled_time=0 seconds` pin is what makes this dynamic bound
   reachable at all: at 3.8.8 `min_scheduled_time` both feeds the
   scheduler's selection query and is passed as the `min_time` of
   `_generate_scheduled_flow_runs`, so the ambient default —
   `timedelta(hours=1)` — would push the single admissible fire at least
   one hour past the snapshot, far outside the +120 s acceptance; the 0 s
   pin removes that ambient one-hour minimum window. If this dynamic bound cannot be guaranteed on the pinned
   version, STOP before any runtime probe and record the exact gap; do not
   probe.
6. **Docket registry, queue, and worker (revised 2026-10-31).** Per the
   pinned `pydocket` 0.27.1 source, `Docket.__init__` seeds the standard
   Docket tasks `trace`, `fail`, and `sleep` into the registry. The probe
   therefore records those default seeded names as evidence, **clears
   `docket.tasks`**, and only then registers **only**
   `prefect.server.services.scheduler.schedule_deployments` with the Docket
   (single-function `docket.register`; never `register_collection`),
   asserts the exact post-clear/post-registration **singleton registry** —
   `docket.tasks` contains exactly `schedule_deployments` — and queues
   exactly one explicit initial execution of that one function (the one
   queued key is recorded in evidence). **No other Docket callable is
   registered, queued, or executed.** Separately, the passive import-time
   population of Prefect's module-level `_PERPETUAL_SERVICES` is recorded
   **and asserted** as **import-time metadata only**: the exact sorted
   fourteen-name set and count — 14 entries at pinned 3.8.8, populated by
   the nine imported service modules (`ensure_cancelling_timeout_checks`,
   `monitor_cancelled_flow_runs`, `monitor_expired_leases`,
   `monitor_expired_pauses`, `monitor_late_runs`, `monitor_subflow_runs`,
   `monitor_worker_health`, `reconcile_cleanup_delivery`,
   `schedule_deployments`, `schedule_event_vacuum_tasks`,
   `schedule_orphan_vacuum_tasks`, `schedule_recent_deployments`,
   `schedule_vacuum_tasks`, `send_telemetry_heartbeat`; nine is the
   module-import count, fourteen the service-function entry count) — with
   no call to any registry-scheduling entry point: that Prefect global is
   not Docket's executable registry, and its population runs no service. The Worker is constructed exactly as
   `Worker(docket, concurrency=1, schedule_automatic_tasks=False)` — the
   literal `concurrency=1` is required in the probe evidence, and
   `schedule_automatic_tasks=False` disables Docket's automatic Perpetual
   seeding/reseed — and the exact queued key is run through
   `Worker.run_at_most({key: 1})` inside one retained asyncio task holding
   one Worker context, under the fixed 60-second monotonic deadline
   (item 8). `run_forever()` is **not** used: the pinned Docket source
   documents `run_at_most` precisely for bounding perpetual tasks — its
   strike condition strikes the key after its execution count and blocks
   successor recurrence — the safest source-supported way to guarantee at
   most one Scheduler execution. The function's automatic
   `Perpetual(automatic=True, every=timedelta(seconds=loop_seconds))` may
   attempt a successor on completion, but `run_at_most({key: 1})` must
   strike/block it: evidence must prove exactly one Scheduler function
   execution and that **no runnable or queued successor survives Worker
   close** — proven from the exact retained Worker task/context handles
   alone, with no process or port sweep — and if the pinned source cannot
   guarantee this, STOP rather than weakening any acceptance row. The
   Worker's internal cancellation-listener, scheduler, lease-renewal, and
   heartbeat asyncio tasks are expected Docket plumbing owned by its
   TaskGroup/context — not additional Prefect services and not business
   tasks — reaped by the bounded orderly shutdown of that exact Worker
   task/context (item 11). Never register or invoke
   `schedule_recent_deployments` or any other function or service.
   `schedule_deployments`' `Perpetual(automatic=True, every=timedelta(
   seconds=loop_seconds))` default is constructed **at module import** from
   the then-current Prefect setting, so the scrubbed environment must set
   `server.services.scheduler.loop_seconds` (environment variable
   `PREFECT_SERVER_SERVICES_SCHEDULER_LOOP_SECONDS`) to the exact
   **test-only** value **3600 seconds** *before the first import of*
   `prefect.server.services.scheduler` — and the probe imports that module
   only after the pins are applied. 3600 s lies 60× beyond the fixed 60 s
   observation deadline, so no automatic recurrence interval falls inside
   the probe; `run_at_most` remains the primary one-execution guarantee and
   the 3600 s pin is defense-in-depth.
7. **Pinned test-only scheduler controls (all six, before first import;
   env strings corrected to ISO-8601 2026-10-31).** `min_runs=1`,
   `max_runs=1`, `min_scheduled_time=0 seconds`,
   `max_scheduled_time=5 minutes`, `deployment_batch_size=1`, and
   `insert_batch_size=1` — every one set in the scrubbed settings context
   (the `PREFECT_SERVER_SERVICES_SCHEDULER_*` environment aliases; for the
   two timedeltas, the exact verified ISO-8601 strings
   `PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME="PT0S"` and
   `PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME="PT5M"`) *before
   the first import of `prefect.server.services.scheduler`*, alongside the
   item-6 loop pin. **Correction record:** the 2026-10-28 attempt passed
   the bare strings `0` and `300`, which the pinned 3.8.8 settings model
   rejected as invalid timedelta strings during import — **before any
   Worker start**; the first correction pinned the human phrases
   `0 seconds` and `5 minutes`, and the 2026-10-31 corrected-boundary
   attempt then stopped during Prefect settings/import — again **before
   any Worker was constructed or started** — because those phrases, too,
   are invalid for this pinned parser. The strings are corrected here to
   the ISO-8601 forms `PT0S` and `PT5M`, verified in the isolated venv
   through the pinned **Pydantic timedelta parser itself, with no Prefect
   import in that verification**: `PT0S` resolves to `timedelta(0)` and
   `PT5M` to `timedelta(minutes=5)`, while that parser rejects the bare
   strings `0`/`300`, the human phrases `0 seconds`/`5 minutes`, and
   numeric strings. Both stops are recorded as secondary pre-worker
   configuration failures only, never as runtime acceptance. The
   pre-import ordering requirement is unchanged and remains mandatory. All six controls are asserted **at
   scheduler invocation** from
   `get_current_settings().server.services.scheduler` as exact resolved
   values — `min_scheduled_time == timedelta(0)` and
   `max_scheduled_time == timedelta(minutes=5)` for the corrected pair —
   with all six resolved values recorded in evidence. The pinned 3.8.8
   scheduler reads all six from `get_current_settings()` on every
   invocation: the `min_scheduled_time=0 seconds` pin removes the ambient
   one-hour default minimum window (item 5); `deployment_batch_size=1`
   bounds the selection query — and its pagination — to the one synthetic
   deployment; `insert_batch_size=1` bounds the insert batching
   (`batched_iterable(runs_to_insert, insert_batch_size)`) to one run per
   batch; `max_scheduled_time=5 minutes` is the item-5 horizon; and
   `min_runs=max_runs=1` bounds generation to the single expected run. The
   scheduler's code path may only insert operational `SCHEDULED` flow-run
   rows — the pinned source contains no flow-run or task-run execution
   path. The one execution that occurs in this probe is the target
   `schedule_deployments` function itself, running exactly once as the one
   Docket task; no Prefect flow run and no Prefect task run executes, and
   the `task_run` table remains zero.
8. **Observation.** A fixed **60-second** monotonic deadline bounds the
   single retained `run_at_most({key: 1})` Worker task and row — the probe
   waits only for that Worker to materialize the row and **never** waits
   for the
   scheduled fire time itself to occur (the fire time may lie up to
   `snapshot + 120 s` in the future — the item-5 sum of the 60 s execution
   deadline plus the up-to-60 s cron interval — and is never awaited). Expected socket
   use: **zero except the single one-shot bootstrap self-pipe exception
   authorized 2026-10-31** ("One-shot bootstrap self-pipe exception
   design (2026-10-31)" above) — with no API service and
   `Docket(url="memory://")`, no socket connect, bind, or listener of any
   kind may occur beyond that exact exception, **including
   loopback**; any other socket attempt is STOP with its exact
   destination recorded.
9. **STOP conditions.** Any spawned child process beyond the single
   authorized reader below; any socket attempt of any kind, including
   loopback, **except only the single one-shot bootstrap self-pipe
   exception of the 2026-10-31 authorization** — every socket attempt
   outside that exact window, any second self-pipe, any retry, and any
   socket attempt by the reader child or after loop construction
   remains an immediate STOP; any unexpected socket-related bootstrap-window
   profile event, any missing required listen/accept/creation trace element,
   any thread-id or active-thread mismatch, or any deviation from the
   exactly-two `socket.__new__` audit events with exact
   family/type/proto or from the exactly-three socket objects with
   the accepted socket proven only by the item-4 profile trace
   (item 4) — each an immediate STOP; any event emission or events-client
   construction; any
   additional **actual Docket executable registration** beyond the single
   cleared-then-registered `schedule_deployments`, any queued Docket
   execution beyond the one explicit initial submission, or any invocation
   or start of any non-target service or task — the passive import-time
   Prefect `_PERPETUAL_SERVICES` population is allowed and recorded as
   metadata, and the Worker's internal
   cancellation-listener/scheduler/lease-renewal/heartbeat asyncio tasks
   owned by its TaskGroup/context are expected plumbing, so neither counts
   as a violation; any failure to record and clear the default Docket
   built-ins `trace`/`fail`/`sleep`, or any failure of the exact
   post-clear/post-registration singleton-registry assertion; any second
   Scheduler function execution, or any runnable/queued successor
   surviving Worker close; any non-singleton flow run; any task-run row;
   any unowned or surviving handle; any cleanup timeout; any business
   import or port; any item-7 scheduler control (including the corrected
   ISO-8601 `PT0S`/`PT5M` env strings) or the Worker `concurrency=1`
   literal failing its invocation-time assertion; any path escape from the
   temp root — each is an immediate STOP with the exact observed gap
   recorded.
10. **Reader.** The store is re-read by a fresh reader process: read-only,
   scrubbed environment, isolated cwd, started through one retained exact
   `subprocess.Popen` handle with a bounded exit. It uses read-only local
   SQLite only and performs zero socket operations of any kind, including
   loopback. It exposes only the four safe fields — `flow_run_id`,
   `deployment_id`, `state_type`, normalized `scheduled_time` — and must not
   mutate the store or read parameters, results, logs, credentials, or
   unrelated records. If the implementation can justify that a separate
   reader process is not necessary, the ADR requires that reason recorded in
   the probe evidence and exact process accounting (zero child processes,
   asserted) instead; either way process accounting stays exact.
11. **Shutdown.** Close and reap the exact retained `run_at_most` asyncio
    task/Worker context and Docket handles within a finite monotonic
    bound — completing the item-6 proof of exactly one Scheduler execution
    with no runnable or queued successor surviving Worker close (including
    the Worker's internal plumbing asyncio tasks, reaped by its
    TaskGroup/context) — and verify no test-owned process, task, or handle
    survives removal of the temp root. No process or port sweeping.

## Superseded Windows-specific acceptance matrix (historical only; active Linux acceptance is defined in the 2026-11-01 amendment above)

Any failed row means STOP with the exact gap recorded; no weaker PASS, no
implementation PR.

| # | Dimension | Required evidence | Veto / STOP |
|---|---|---|---|
| 1 | Exact scheduler origin | One persisted future `SCHEDULED` flow run with `created_by.type == "SCHEDULE"`, `created_by.id` equal to the synthetic schedule id, and `auto_scheduled` true; exactly one UTC-aware `scheduled_time` strictly after the pre-start UTC snapshot and no later than snapshot+120 s, derived from the pinned once-per-minute UTC cron | Wrong/missing origin fields, zero or multiple runs, any `scheduled_time` at/before the snapshot or later than snapshot+120 s, any naive or non-UTC-aware timestamp, or manual/ad-hoc run creation |
| 2 | Isolated store shape | Read-only sqlite counts exactly `{flow 1, deployment 1, deployment_schedule 1, flow_run 1, task_run 0}` and no unrelated deployment or run | Any other row or count, any second flow run, any task-run row |
| 3 | Execution/service boundary | No API server/endpoint; the passive import-time Prefect `_PERPETUAL_SERVICES` population recorded and asserted as metadata only — the exact sorted 14-name set and count at pinned 3.8.8 (item 6), never executed and never Docket-registered; the default Docket built-ins `trace`/`fail`/`sleep` recorded then cleared, with the post-clear/post-registration Docket registry asserted to contain exactly `schedule_deployments` and one explicit initial queue submission; `Worker(docket, concurrency=1, schedule_automatic_tasks=False)` run only through the retained `run_at_most({key: 1})` task/context; the scheduler loop interval set to the test-only 3600 s and all six item-7 scheduler controls — `min_runs=1`, `max_runs=1`, `min_scheduled_time=0 seconds` (env `PREFECT_SERVER_SERVICES_SCHEDULER_MIN_SCHEDULED_TIME="PT0S"`), `max_scheduled_time=5 minutes` (env `PREFECT_SERVER_SERVICES_SCHEDULER_MAX_SCHEDULED_TIME="PT5M"`), `deployment_batch_size=1`, `insert_batch_size=1` — set in the scrubbed settings context before the first import of `prefect.server.services.scheduler` and asserted at scheduler invocation from `get_current_settings()` as exact resolved values (`timedelta(0)`, `timedelta(minutes=5)`); the single Worker constructed with the literal `concurrency=1` recorded in evidence; zero task-run rows; no Prefect flow or task (`FlowRun`/`TaskRun`) execution — the one authorized execution is the scheduler function itself, running exactly once as a single Docket task; no Prefect flow worker/agent | Any endpoint call, `background_worker`, `register_and_schedule_perpetual_services`, `schedule_recent_deployments`, any additional actual Docket executable registration or queued execution beyond the single cleared-then-registered `schedule_deployments`, any non-target service/task invocation or start, any Prefect flow worker/agent, any second Docket Worker, any second Scheduler function execution, any runnable/queued successor surviving Worker close, any failure to record/clear the Docket built-ins or any post-clear/post-registration singleton-registry failure, any scheduler control resolving to a value other than its item-7 pin (including the corrected ISO-8601 `PT0S`/`PT5M` strings), or any Worker `concurrency` other than the literal `1` — while the single authorized Worker's own `run_at_most({key: 1})` context and its internal cancellation-listener/scheduler/lease-renewal/heartbeat asyncio plumbing owned by its TaskGroup/context are allowed and expected (item 6), as is the one Scheduler execution it carries |
| 4 | Read-only fresh reader | Fresh reader returns the same four safe fields identically, with store row counts unchanged and no parameters/results read or returned | Reader writes, observations drift between reads, or any non-safe field exposed |
| 5 | Isolation | Temp root/cwd containment; scrubbed `PREFECT_*` then exact pins only; explicit local SQLite; `Docket(url="memory://")`; exactly one bootstrap self-pipe exception per the 2026-10-31 one-shot design — the single same-thread `ProactorEventLoop` construction's own `socketpair()`/`_fallback_socketpair` pair on the exact literal `127.0.0.1` with an ephemeral port, proven by the exact one-bind/one-listen/one-connect/one-accept trace: exactly two `socket.__new__` audit events (listener `:619`, client `:625`) each with exactly `AF_INET`/`SOCK_STREAM`/`proto=0`, plus the item-4 bounded `sys.setprofile` listen/accept trace with exact stdlib code-object/callsite and socket-object identity matches — including the accepted socket, constructed inside the `socket.accept` wrapper (`socket.py:291-305` at `:299` from the `:298` integer fd), which raises **no** `socket.__new__` audit event on the Windows build (CPython v3.14.2 `Modules/socketmodule.c:5629-5638, 5653-5657, 5678-5681`) and is the third socket object, proven only by that profile trace; reciprocal address equality; listener fd closed before `_fallback_socketpair` returns; and post-`loop.close()` reap (`fileno() == -1`, `_internal_fds == 0`); zero socket connects/binds/listeners of any kind beyond that exact exception, including loopback, reader child and post-bootstrap runtime included; no repository/live data or credentials accessed | Any socket attempt outside the exact one-shot bootstrap self-pipe exception, including loopback; any second self-pipe, retry, out-of-chain or cross-thread socket, or unprovable callsite/argument/handle; any unexpected socket-related bootstrap-window profile event, missing required trace element, or thread-id/active-thread mismatch (item 4); any deviation from exactly two `socket.__new__` audit events or exactly three socket objects, any audit event attributable to the accepted socket's construction, or any family/type/proto mismatch; any reader-child or post-bootstrap socket; production profile or config, path escape, credential or live-DB access |
| 6 | Ownership and accounting | Exact retained in-process Worker/asyncio-task handles — `Worker(docket, concurrency=1, schedule_automatic_tasks=False)` run through one retained `Worker.run_at_most({key: 1})` asyncio task/Worker context, so only the single queued execution can ever be active; and reader PID/`Popen` handle if used; evidence proves exactly one Scheduler function execution and no runnable or queued successor surviving Worker close, with bounded orderly shutdown/reap via the exact Worker task/context (the automatic `Perpetual` successor must be struck by `run_at_most`); finite monotonic shutdown/reaping; nothing survives temp-root removal | Unowned or surviving handle/process/asyncio task, cleanup timeout, any process/port sweep, any use of `run_forever()` instead of `run_at_most({key: 1})`, any successor execution or surviving queued successor, or any Worker constructed with a concurrency other than the literal `1` |
| 7 | Domain separation | Fixture DomainJob, checkpoint-prefix, and semantic-outcome snapshots value/byte identical before and after; no business, Agent, or Gateway import or call anywhere in the probe | Any snapshot change, business mutation, or operational state treated as business authority |
| 8 | Claim discipline | Evidence and reporting claim only the single bounded materialization fact above | Any cadence, crash-recovery, production-readiness, or semantic GREEN claim (including implied ones) |

## Superseded pre-amendment implementation scope (historical only; the no-PR-before-probe-PASS condition was explicitly released)

- This ADR, updated only with the probe evidence and review disposition.
- `trader/runtime/sidecar_prefect_poc.py` — additive, fixture-only scheduler
  probe helpers; no caller selector, no production import.
- `tests/test_v3_sidecar_prefect_poc.py` — additive bounded characterization
  asserting every acceptance row above.

Nothing else, with exactly one conditional exception: if — and only if — the
bounded probe passes every row, the allowed surface permits exactly one
`pydocket==0.27.1` pin added to the existing optional
`v3-prefect-poc` extra in `pyproject.toml`, where `0.27.1` is
the exact resolved Docket version recorded as pre-probe evidence in item 2
(never an invented or guessed version; no pin is added if the probe fails
any row or the version went unrecorded). This is the sole dependency
change: the 05E2 `v3-prefect-poc` pins otherwise stay exactly as merged, and
no normal or production dependency changes. No CI change, no production
callers, no DB/schema change, no V2/`master`, no other file. If the probe
fails any row, no implementation PR is opened at all.

## Active review and delivery gate (2026-11-01)

Codex owns the amended scope and safety boundaries. Claude Code implements
only the test/harness/optional-extra/CI scope approved above. Codex reviews
the exact draft-PR head and validation evidence; findings return to Claude
Code until Codex records exact-head PASS. The implementation author cannot
self-approve. A draft PR may be opened before runtime acceptance. **Do not
merge** until related local Linux validation passes and the exact-head Linux
`focused-tests`, `v3-characterization`, and `full-suite` checks are all green
with the existing 40-minute full-suite timeout. If Linux CI reveals an
external network operation/listener, production-data/DB access, credential
access, or another safety-boundary violation, STOP immediately. Ordinary
fixture or test failures are implementation findings and should be fixed
without asking the operator to choose whether to continue. Never touch V2
`master`, production `data/`, the live DB, production cron, trading, or Agent
ports; no production cutover claim is made or implied.

## Consumed and unconsumed semantics (pre-probe)

Consumed if and only if the probe passes: Prefect 3.8.8's own
`schedule_deployments` function, invoked autonomously through exactly one
test-owned in-process Docket `Worker`, materializes exactly one future
operational `SCHEDULED` flow run — one UTC-aware `scheduled_time` strictly
after the pre-start snapshot and no later than snapshot+120 s — in an
isolated temporary store, and a fresh process reads it read-only. Nothing
more.

Still unconsumed: schedule cadence/loop timing, high availability, crash
recovery and retry semantics, `schedule_recent_deployments`, Prefect
flow/task (`FlowRun`/`TaskRun`) execution, deployed runtimes, workers/agents,
production services, config or
cron, business-job creation/claim/approval/trading authority, semantic GREEN,
migration/cutover, and all V2/production or strategy/research/risk/execution
semantics.

## Pinned Prefect 3.8.8 source citations

- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/api/background_workers.py>
  — defines `background_worker(docket, ...)`: opens `Worker(docket)`, calls
  `docket.register_collection("prefect.server.api.background_workers:task_functions")`
  (the broad task collection) and `register_and_schedule_perpetual_services`,
  then `asyncio.create_task(worker.run_forever())`. Veto basis for this probe.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/services/perpetual_services.py>
  — the `_PERPETUAL_SERVICES` registry and
  `register_and_schedule_perpetual_services(docket, ...)`, which registers
  every enabled service function and adds each as a recurring Docket task.
  Veto basis; also shows the narrow single-function alternative
  (`docket.register` + one `docket.add`) this probe uses.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/services/scheduler.py>
  — `schedule_deployments` and `schedule_recent_deployments` as plain
  `@perpetual_service` functions; the `Perpetual(automatic=True,
  every=timedelta(seconds=…))` default for `schedule_deployments` is
  constructed at module import from the then-current
  `server.services.scheduler.loop_seconds` setting (so the test-only 3600 s
  pin must be applied before the first import); the function reads `min_runs`,
  `max_runs`, `min_scheduled_time`, `max_scheduled_time`,
  `deployment_batch_size`, and `insert_batch_size` from
  `get_current_settings().server.services.scheduler` on every invocation
  (`min_scheduled_time` both feeds the selection query and is passed as the
  `min_time` of `_generate_scheduled_flow_runs`; `insert_batch_size` chunks
  the inserts through `batched_iterable(runs_to_insert, insert_batch_size)`),
  derives its deployment selection and `_collect_flow_runs` window from its
  own internal `now("UTC")` (`start_time=right_now`,
  `end_time=right_now + max_scheduled_time`) with no fixed-anchor parameter,
  opens its own sessions, and only inserts `SCHEDULED` flow-run rows — no
  flow/task execution path. Sole registered function basis, six-control pin
  mechanism, pre-import loop-interval requirement, and dynamic-window basis.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/settings/models/server/services.py>
  — the pinned `ServerServicesSchedulerSettings` source and its ambient
  defaults, overridable through the `PREFECT_SERVER_SERVICES_SCHEDULER_*`
  environment aliases: `loop_seconds=60`, `min_runs=3`, `max_runs=100`,
  `min_scheduled_time=timedelta(hours=1)`,
  `max_scheduled_time=timedelta(days=100)`, `deployment_batch_size=100`,
  `insert_batch_size=500`. Basis for the item-7 pins: without them the
  ambient one-hour minimum window and the multi-deployment/multi-row batch
  sizes govern the probe. The two timedelta settings parse through the
  pinned Pydantic timedelta parser, which accepts the ISO-8601 forms
  (`PT0S`, `PT5M`) and rejects the bare strings `0`/`300`, numeric
  strings, and the human phrases `0 seconds`/`5 minutes` — verified
  2026-10-31 in the isolated venv through that parser alone, with no
  Prefect import in that verification.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/models/deployments.py>
  — the public model layer `create_deployment` emits
  `prefect.deployment.created` through `emit_deployment_created_event` /
  `PrefectServerEventsClient()` (and update/delete/status paths emit
  likewise), so the model layer cannot be the fixture-creation path. Veto
  basis for direct-SQLAlchemy-ORM-only fixture creation.
- <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/settings/models/server/docket.py>
  — server Docket settings: `name` default `"prefect-server"`, `url` default
  `"memory://"`; the explicit `Docket(url="memory://")` matches the pinned
  in-process default with no network backend.

## Pinned `pydocket` 0.27.1 source basis

Read against the exact `pydocket` 0.27.1 version recorded as resolution
evidence in item 2 (the distribution provides the `docket` import package):

- `Docket.__init__` seeds the standard tasks `trace`, `fail`, and `sleep`
  into the Docket registry — hence item 6 records those defaults, clears
  `docket.tasks`, registers only `schedule_deployments`, and asserts the
  exact singleton registry.
- `Docket(url="memory://")` resolves to the in-process `BurnerRedis`: the
  queue is process-local memory with no Redis/Sentinel or other network
  backend.
- `Worker.run_at_most({key: n})` is documented in-source for bounding
  perpetual tasks: once the key has executed n times, the strike condition
  strikes the key and blocks successor recurrence — the source-supported
  at-most-one guarantee for the single queued scheduler key.
  `run_forever()` is the unbounded counterpart and is not used.
- `Worker(..., schedule_automatic_tasks=False)` disables automatic
  Perpetual seeding/reseed of automatic tasks.
- The Worker's internal cancellation-listener, scheduler, lease-renewal,
  and heartbeat asyncio tasks are Docket plumbing owned by its
  TaskGroup/context and reaped by its bounded orderly close; they are not
  Prefect services and not business tasks.

## Alignment with 05A–05E2

All prior boundaries remain in force without relaxation: 05A environment
scrubbing, exact pins, and test-owned process identity (its ephemeral
loopback API exception is **not** used here — this probe starts no API
server at all, a strict tightening); 05B isolated run-history observation;
05C fixture-only retry isolation; 05D fixture-only interruption
characterization; 05E1 schedule-metadata surface gates; 05E2's manual
endpoint evidence, `sqlalchemy==2.0.44` optional-extra pin, and pinned-trio
loader gate. This ADR adds exactly one new bounded capability — the
single-registered-function Docket `Worker` probe above — and nothing else.
