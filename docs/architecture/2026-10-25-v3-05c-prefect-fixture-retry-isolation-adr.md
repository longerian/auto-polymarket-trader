# V3-05C — fixture-only Prefect operational retry and failure isolation ADR

Status: **FROZEN IMPLEMENTATION BOUNDARY**
Base: `v3` at `29d24822eff4cafa209a9b930823c85ea40c2ccb` (V3-05B, PR #477)
Behavior change: **yes — fixture/local-only bounded Prefect task retry observation**
Production behavior change: **no**

## Decision

Extend the V3-05A injected read-only fixture port and V3-05B isolated
Prefect-owned runtime history with one falsifiable question: can Prefect
3.8.8 directly retry this one local fixture task a fixed, finite number of
times, expose the resulting operational run state through the existing
parameter-free, result-free, redacted 05B reader, and preserve the immutable
fixture DomainJob and checkpoint snapshots exactly?

The only candidate policy is a fixed, small retry bound on the POC task itself
(at most one retry after the initial attempt, for at most two total port calls),
with zero or otherwise deterministic bounded delay. Do not add a caller-supplied
retry count, exception classifier, retry delay, or policy object. The flow and
task remain fixture/local-only and accept only the existing narrow injected
read-only port. The retry configuration must be explicit in the adapter and
strictly finite.

Characterize at least these cases with Prefect 3.8.8 in a fresh temporary
Prefect state root and isolated current working directory for every invocation:

1. A synthetic transient fixture failure on attempt one followed by an
   immutable projection on attempt two. Show the bounded call count, the
   terminal flow/task observation available through the 05B reader extended
   only by the permitted `run_count` field,
   and the relevant Prefect attempt/run state evidence if 3.8.8 exposes it
   through the 05B read surface.
2. A fixture port that always raises a fixed synthetic exception. Show that
   Prefect stops after the configured maximum, that the terminal failure and
   safe failure text are visible through the 05B reader, and that no further
   call or recovery occurs.
3. A sibling independent fixture run (or an equally direct deterministic
   assertion) showing one exhausted fixture run does not prevent the other
   invocation from completing in the same isolated runtime store.

The existing 05B reader may be extended by one safe scalar field only:
`run_count` copied from each Prefect flow/task run row. Keep its no-argument,
fixed-flow selector, two existing read-only queries, terminal-state filter,
and all parameter/result/redaction boundaries unchanged. Do not add a new
reader, query state history, or surface parameters/results. Use the retained
task-run `run_count` to verify that Prefect itself recorded the bounded
attempts; pair it with the terminal state. If Prefect 3.8.8 cannot
deterministically expose the attempt count and terminal state through this
limited reader, stop at characterization and report the exact evidence gap.

## Semantic separation and invariants

Prefect task/flow retries are operational attempts only. They are completely
independent of `DomainJob` attempts, checkpoint state, retry-later meaning,
sidecar semantic outcome, or GREEN. The injected port remains read-only and no
writer-capable object may enter the adapter or fixture. For every retry,
exhaustion, and sibling-isolation scenario, serialize/hash the immutable fixture
DomainJob snapshot and checkpoint prefix before and after; the values and bytes
must be equal.

The retry path must not retry a real business task, Agent, OpenClaw/Gateway
call, CLI entrypoint, production runtime, Prefect deployment, or scheduled
workflow. There is no business-side failure classification and no automatic
resume. Prefect `COMPLETED` / `FAILED`, returned task values, task call counts,
and process exit status remain operational observations; none implies business
completion or semantic health.

Keep all V3-05A/05B isolation requirements unchanged: scrub inherited
`PREFECT_*`, pin only the known local settings, isolate `PREFECT_HOME` and
working directory under a fresh temporary root before the first Prefect import
and every invocation, reject configured external API targets, make no external
network requests, read no credentials, keep any library-started API loopback
only and ephemeral, and reap it. Do not read, enumerate, stat, open, move,
replace, or modify repository `data/` or `data/trader.db`.

The V3-05B history reader keeps its exact query and safety boundary: no
arguments, no caller selector, no parameters, no result payload, no broader
state classes, no unredacted secret-bearing text, and only its existing two
read-only Prefect queries. The one permitted additive observation is an integer
`run_count` field on its existing immutable record; it carries only the
engine-reported operational attempt count. No schema or migration is
introduced.

## Allowed implementation surface

- This ADR: frozen plan plus concise evidence/disposition appendix.
- `trader/runtime/sidecar_prefect_poc.py`: only the fixed, bounded local POC
  task retry setting and the `run_count` scalar on the existing 05B history
  record if characterized as supported; preserve every other reader boundary.
- `tests/test_v3_sidecar_prefect_poc.py`: fixture-only retry, exhaustion,
  failure-isolation, history observation, and immutable business snapshot
  checks.
- `.github/workflows/ci.yml`: no change expected. If characterization proves
  existing focused coverage insufficient, stop and report rather than widen
  the CI surface in this slice.

No other file is in scope. Do not change package dependencies, full-suite
selection or timeout, or the existing CI budgets.

## Hard exclusions

No retry of any real business, Agent, sidecar phase, provider, or trading task;
no DomainJob/checkpoint retry semantics or writes; no reader-boundary change
beyond the single permitted `run_count` scalar;
no runtime store redesign; no production runtime, schedule, deployment, worker,
daemon, crash recovery, cron, persistence/schema/migration, C6a/C6b/d5d2 trust
decision, semantic GREEN, delivery, V2/master, or strategy/research/risk/
approval/execution change. No production or live-data reads. Do not start a
follow-on slice.

## Acceptance and veto matrix

| Check | PASS evidence required | Veto condition |
|---|---|---|
| One transient then success | Prefect 3.8.8 reaches the projection after exactly two total port calls; existing 05B history reports terminal `COMPLETED` and `run_count == 2` for the task run | Success inferred from a fake counter without Prefect `run_count`, unbounded/unpredictable retry, or parameters/results exposed |
| Exhausted failure | Fixed always-failing fixture stops at the fixed maximum; existing 05B history exposes terminal `FAILED`, `run_count == 2`, and safe fixed failure information; no third call/recovery | Limit not enforced, attempt count/state unavailable, synthetic secret visible, or retry continues |
| Failure isolation | An independent sibling fixture invocation completes and remains readable despite the exhausted run | One failure poisons the store/session or causes sibling suppression |
| Business invariance | Immutable DomainJob and checkpoint prefix hashes/bytes are identical before/after each scenario; no semantic outcome constructed or promoted | Any business state, checkpoint, or semantic outcome changes or is inferred |
| Hermeticity and redaction | All scenarios use fresh isolated temporary Prefect roots/cwds; only loopback ephemeral Prefect networking; no credentials, external API, repo state, or `data/` access; no synthetic marker in outputs/history | Any configured service use, non-loopback traffic, leaked marker, repo/data state, or surviving service |
| Boundary and quality | Only `run_count` is added to the existing 05B record; all original API, no-parameter/result/redaction, query, and terminal-filter checks remain; changes limited to allowed files; focused tests, V3 characterization, Ruff, compile, diff/scope checks pass | Any broader reader/API change, non-allowed file, weakened tests, or semantic/production import path |
| Exact-head CI | Linux `focused-tests`, `v3-characterization`, and `full-suite` all green on exact PR head; unchanged 35-minute full-suite budget | Any check fails or exceeds 35 minutes; no skipping, shrinking selection, or extending timeout |

Failure to prove any row means stop or request implementation revision; do not
weaken the acceptance condition.

## Review and merge gate

Codex owns this plan, scope, acceptance matrix, and independent exact-head
adversarial review. The local Claude Code session using the operator-configured
model implements only within this boundary and cannot approve itself. Codex
returns concrete findings to Claude Code until Codex explicitly records review
PASS. Merge to isolated `v3` only after PASS, required local validation, and all
three exact-head Linux checks green. Preserve the existing 35-minute full-suite
budget. After merge, update #143 and #181 with consumed/unconsumed semantics and
evidence, fast-forward the primary v3 checkout, and remove only this task's
branch/worktree after verifying it contains no needed or unrelated state.

## Consumed and unconsumed semantics

Consumed if accepted: one explicitly fixture/local-only bounded Prefect task
retry characterization around the existing injected read-only port, with
terminal state and recorded attempt count observed through the V3-05B history
reader extended only by `run_count`, failure isolation, and immutable fixture
DomainJob/checkpoint equality.

Still unconsumed: every real business retry/recovery, DomainJob/checkpoint
attempt semantics, runtime deployment/schedule/worker, production history,
crash recovery, Agent/Gateway trust or invocation, semantic evidence/GREEN,
delivery/cutover, and all V2/production/trading behavior.

## Local characterization evidence (2026-10-25)

On the isolated Windows Prefect 3.8.8 / FastAPI 0.154.0 POC environment, the
existing read-only `read_task_runs` query returned Prefect's integer `run_count`
without requesting parameters or results. For both transient-then-success and
always-failing fixtures, the same task-run row reported `run_count == 2`; the
final task/flow states were respectively `COMPLETED` and `FAILED`. The sibling
case retained the exhausted task at count 2 and completed its independent
sibling at count 1. The reader still returns only the existing terminal record
fields plus this scalar; it does not expose intermediate states, parameters, or
result payloads. Each scenario's immutable fixture DomainJob/checkpoint snapshot
matched before and after, and the hermetic tests observed no socket attempts
outside Prefect's local loopback path.

The complete focused module passed locally: 40 passed. Ruff, Python compile,
and `git diff --check` also passed. This is local fixture evidence only; exact-
head Linux CI and Codex review remain merge gates.

## Evidence and disposition appendix (characterization record)

**Verdict: PASS.** The falsifiable retry question this ADR froze was
measured before any implementation was added, with a standalone probe
outside the repository. The probe owned the identical 05A/05B
isolation protocol (every inherited `PREFECT_*` override scrubbed,
exactly five pins, isolated empty working directory entered before the
first Prefect import, an audit hook recording every socket destination
and repository open, and the ephemeral loopback service drained and
reaped before natural exit). It drove one probe-local task/flow pair
carrying the frozen POC flow/task names plus the candidate 05C setting
(`retries=1`, `retry_delay_seconds=0`) and read every result back
through the `read_local_terminal_history` source file — a reader whose
existing surface this slice extends only with the permitted
`run_count` scalar while every other boundary (no arguments, fixed
selector, the two read-only queries, terminal filter, and
parameter/result/redaction limits) stays unchanged. The
shipped tests then reproduced the same boundary with the implemented
adapter setting.

Measured facts, pinned Prefect 3.8.8 (local probe environment: Windows
10, CPython 3.14.2, prefect 3.8.8, fastapi 0.154.0 in a throwaway
pin-only dependency directory; the exact-head Linux focused CI run on
Python 3.12 is the required corroborating evidence and asserts the
same boundary):

1. **Bounded transient recovery.** A port raising one fixed
   `RuntimeError` on attempt one and returning the immutable value on
   attempt two was invoked by exactly two total port calls; the flow
   run and its single task run settled COMPLETED, and the 05B reader
   returned exactly that terminal pair for the run together with
   Prefect's own recorded attempt count — task-run `run_count == 2`,
   flow-run `run_count == 1` (the bound retries the task attempt,
   never the flow). No third call occurred.
2. **Exhaustion stops at the fixed maximum.** An always-raising port
   was invoked by exactly two total port calls and then never again;
   the flow run settled FAILED with the persisted message
   `Flow run encountered an exception: RuntimeError: <fixed fixture
   text>` and the task run FAILED with the same class and text and
   `run_count == 2` — all three facts read back through the 05B
   reader, so the second call is the recorded retry, not an
   unrecorded repetition. The exhausted scenario's
   whole wall time stayed small (measured 1.4 s including the loopback
   API round trips): the zero delay is behaviorally immediate, with no
   backoff window anywhere.
3. **Sibling failure isolation.** After the exhausted failure, an
   independent sibling invocation against the same isolated runtime
   store completed on its first attempt, and both runs remained
   readable side by side through the 05B reader: one FAILED and one
   COMPLETED flow run, each with exactly its own task run in the
   matching terminal state and with the attempts recorded
   independently on Prefect's own rows — the exhausted run's task run
   `run_count == 2`, the sibling's `run_count == 1`. The failure
   poisoned neither the store nor the session, and the exhausted port
   was never called again.
4. **Retry mechanics the assertions rest on (pinned source).** Every
   failed attempt consumes the bound: `can_retry` under the default
   `retry_condition_fn=None` retries unconditionally, so no exception
   classifier exists anywhere on this path. A zero
   `retry_delay_seconds` is falsy in `handle_retry`, which therefore
   transitions the task run straight to an immediate RUNNING-type
   `Retrying` state (no `AwaitingRetry` scheduled wait, no backoff, no
   jitter), and the retry re-runs the SAME task run: the store holds
   one `task_run` row per executed flow run — `run_count` 2 on a
   retried run — so the 05B store-shape observation (one task run per
   executed flow run) is unchanged and the 05B two-process scenario's
   expected counts needed no revision. The engine's
   `while engine.is_running()` loop re-enters the timeout scope fresh
   per attempt, so the documentation-only `timeout_seconds` bound is
   per attempt, and a natively interrupted attempt consumes the one
   retry exactly like any other failure.
5. **Attempt evidence through the reader (post-review revision).**
   The first implementation round proved only the terminal state plus
   the fixture's call count; Codex review required the Prefect-side
   attempt record itself, and the ADR was revised to permit exactly
   one additive scalar on the existing record. Verified against the
   pinned 3.8.8 client schemas and rows: `TaskRun.run_count` and
   `FlowRun.run_count` are plain `int` fields on the very rows the
   reader's two existing queries already return, so `run_count` was
   copied onto `TerminalRunRecord` with no new query, argument,
   selector, state class, parameter, or result surface (the static
   field-boundary and query-surface tests pin both). Measured values:
   retried task runs read back `run_count == 2`, first-attempt task
   runs `1`, and flow runs `1` in every scenario. State history stays
   unqueried: no intermediate-attempt status is claimed anywhere —
   the observation is exactly the terminal state plus its recorded
   attempt count, paired with the bounded fixture call count.
6. **Isolation unchanged.** The probe's only socket destination was
   loopback (`127.0.0.1`), the ephemeral service was reaped before a
   natural exit, the process stayed in its isolated empty working
   directory, and the only repository paths opened were the adapter
   source file (plus stale bytecode beside it). No repository state,
   credential, or `data/` path was touched, and the immutable fixture
   DomainJob snapshot and checkpoint prefix stayed byte/value-equal
   around every scenario in the shipped tests.

**Test-surface note.** The three 05A-era assertions that had pinned
single-call outcomes under `retries=0` — the fixed-failure, the
fixture-owned deadline, and the POSIX branch of the native-timeout
characterization — were re-characterized for the frozen bound: the
first two now assert exactly two calls, and a POSIX native-timeout
failure now asserts two calls because the interrupted attempt consumes
the one retry (the Windows branch stays one call; completion never
fails). The frozen-surface static test gained exactly the two retry
constants, a new static test pins the task decorator to the frozen
constant pair with no other keyword surface, and a runtime test pins
`retries == 1`, zero delay, and `retry_condition_fn is None`. After
the Codex run_count revision, the three 05C scenario tests and the
in-process 05B reader test assert the reader-returned `run_count`
values (task 2/2 and sibling 2/1; flow 1; first-attempt task 1), and
the static field-boundary test gained exactly `run_count`. The 05B
reader's argument/selector/query/terminal-filter/redaction contract
and the two-process store counts are untouched.

**Local validation record (after the revision).** Focused POC module
in the throwaway pinned venv (Windows 10, CPython 3.14.2, prefect
3.8.8, fastapi 0.154.0): 40 passed. The same module in the ambient
environment without the extra (static boundary path): 27 passed, 13
Prefect-dependent skips. Ruff check and compilation clean on both
changed code files. The exact-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` runs remain the required
corroborating and full-suite evidence.

**Disposition.** Consumed exactly as the decision section allows: one
explicitly fixture/local-only bounded Prefect task retry
characterization around the existing injected read-only port, with
terminal run and recorded attempt count observation through the 05B
history reader extended only by the permitted `run_count` scalar,
failure isolation, and immutable fixture DomainJob/checkpoint equality.
No CI change was needed: the focused POC job already selects
`tests/test_v3_sidecar_prefect_poc.py` in its per-run pinned venv, and
the full suite (without the extra) skips the Prefect-dependent tests
unchanged. Everything in "Still unconsumed" above stays unconsumed.
