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

## Review appendix — inherited descendant guard and exact process ownership

Evidence recorded for the Codex review findings across the 05F review
rounds; no frozen plan above changes.

1. **Inherited enforcement, not an executor-only patch.** An
   executor-interpreter monkeypatch or audit hook cannot reach the separate
   Python processes Prefect starts (the ephemeral uvicorn API server and
   the flow-run `python -m prefect.engine` process). Each scenario
   therefore writes one test-owned guard directory inside its temporary
   state root (`descendant-guard/sitecustomize.py`) and launches the
   executor with `PYTHONPATH` pinned to exactly that directory —
   replacing, never extending, any ambient `PYTHONPATH`. Every Python
   process of the owned tree imports the guard at interpreter startup and,
   before any OS socket call, refuses non-loopback
   `connect`/`connect_ex`/`bind`/`listen`; the only permitted binding in
   this tree is loopback, used solely by the test-owned ephemeral API. The
   guard reads no environment variable, no repository file, and no
   credential — its only inputs are its own `__file__`, `/proc/self`
   (pid, ppid, an argv prefix truncated to 160 bytes so a caller
   argument such as the scenario's secret marker, which travels in the
   executor's argv, can never reach the evidence, and the process's
   start-time ticks recorded in every `start` record per item 8), and
   the four wrapped
   socket methods. If the wrappers cannot be installed it replaces them
   with always-denying stubs (fail closed) and records `guard_error`.
   Evidence is a sibling JSONL file of `start`/`bind`/`listen`/
   `network_violation`/`guard_error` records with flock-serialized
   appends; the parent asserts no violation and no guard error, exactly
   one `listen` — the reported API server pid and port — only loopback
   binds from the executor or the API server, and that the guard-start
   set is exactly the executor pid, the reported API server pid (its
   start argv must be uvicorn-role), the pids of the executor's own
   read-only `/proc` census of its process group (which must show the
   uvicorn-role API server, per the 05D-probed group membership, and
   whose every member must have activated the guard), and exactly one
   `prefect.engine` flow-run process — start records are the
   session-independent identity, so a second flow-run process anywhere
   in the tree fails, while the census tolerates only that Prefect may
   start the engine in its own session. OS-internal event-loop
   socketpair use never reaches the wrapped methods, per the frozen
   boundary.
2. **Natural-exit owned-process gates.** After each spawned child
   returns naturally, the parent bounded-waits — a finite monotonic
   deadline via this module's existing exact-group `/proc` helpers — on
   the child's exact process group (each child is its own group leader
   through `start_new_session`) and fails the test with per-PID
   `/proc` state facts if any live member remains. Because the census
   tolerates only that Prefect may start the flow-run engine in its
   own session, the same gate also bounded-waits every guard-recorded
   descendant identity — item 1's per-process `start` records are the
   retained exact-ownership evidence for exactly those allowed
   detached children — until each is gone or provably no longer the
   recorded identity (per item 8, each `start` record carries the
   guarded process's Linux `/proc` start-time ticks; a live pid whose
   start-time ticks differ from the recorded ones means PID reuse —
   not ours, never a signal target — so reuse is proven by kernel
   identity evidence, never inferred from command text). Either gate
   failing preserves the scenario's temporary state root — evidence
   for the retained process — instead of
   letting the caller remove a root that may still be in use. This
   path never signals anything; `killpg` and the pidfd-delivered kills
   stay confined to the `communicate` timeout branch (item 7), so an
   unverified process can never be swept.
3. **Assertion audit.** One-port-call boundedness is enforced fail-closed
   inside the flow-run process by the fixture module's own invocation
   guard and observed as exactly one task-run row with the frozen task
   name plus the terminal state types; it is not claimed as an
   independently counted observation. Executor-interpreter surfaces (the
   audit hook's connect-host and repository-open observations) are
   documented as executor-interpreter-only, with cross-process coverage
   carried entirely by the inherited guard evidence above. No-retry and
   no-second-occurrence claims rest on the store counts (one flow-run
   row, one task-run row, successor window identical) and the fresh
   reader's identical repeated read.
4. **Fail-closed evidence recording (second review round).** The guard
   no longer swallows evidence-write errors. Any record that cannot be
   appended completely — including the per-process ``start`` record and
   every ``network_violation`` record — sets a process-local
   evidence-failure flag, makes one best-effort
   ``guard_error{evidence_write_failed}`` record, and terminates the
   whole guarded process immediately with the fixed exit code 86 via
   ``os._exit``, printing nothing (no host, credential, message,
   traceback, or log); every later record attempt in that process exits
   too, and short/partial appends count as failures (write counts are
   checked under the flock). Because the guard is inherited by every
   Python process of the tree, this works from the API server and the
   flow-run engine as well as the executor: an unrecordable ``start``
   kills the process at interpreter startup, and an unrecordable denial
   kills the caller before the OS socket call, so a lost
   ``network_violation`` can never surface as the controlled-failure
   row's expected terminal FAILED (an engine process that dies is
   CRASHED, which fails the scenario's terminal-state assertions). The
   scenario rejects exit code 86 explicitly and then requires both
   children to exit 0.
5. **Call-time single-listener policy (second review round).** The
   guard refuses listeners before the OS call, not only after the
   fact: ``listen`` is permitted only for (a) a loopback bound
   address, (b) the API-server role — the caller's 160-byte argv
   prefix contains ``uvicorn``, the same role token the post-run
   start-record assertions use — and (c) the single tree-wide grant:
   under one exclusive flock on the evidence file, no ``listen``
   record may already exist in any process of the tree, and the one
   granted ``listen`` record is appended BEFORE the OS listen call
   (durable even if the process dies mid-listen; it is exactly the
   record the unchanged post-run exact-API-pid/port assertions read).
   ``bind`` keeps the non-loopback denial and additionally permits
   non-API-role callers only an OS-assigned port-0 probe (the pinned
   ``SubprocessASGIServer`` free-port reservation inside the
   executor); a fixed-port bind by any non-API process is denied
   before the OS call. Stated limits, without overclaiming:
   call-time "intended API server" is role-based, so a hypothetical
   second uvicorn-role process would be refused by the single grant
   but identified only post-run via the guard-start set assertion;
   and if the exact pinned runtime evidence ever shows a different
   bind/listen shape (for example a parent-process listener), the
   record must be revisited with that evidence rather than weakened.
6. **No raw child output on failure surfaces (second review round).**
   The spawn helper's timeout failure and every scenario child-status
   assertion report only fixed bounded metadata: the fixed role label,
   the integer return code, payload-marker presence, and at most the
   child's fixed safe payload error class, length-bounded and
   secret-redacted; raw stdout/stderr tails are no longer attached
   anywhere. Both child programs replace the interpreter excepthook
   with a class-only abnormal-exit line, so an unhandled exception can
   never print a traceback, message, or argument into child output;
   the payload line is still printed only after the child's own
   secret-marker check; and the timeout branch fails the test
   explicitly if the output recovered by its bounded post-kill drain
   contains the secret marker, surfacing nothing. The late
   surface checks follow the same rule on the assertion side (third
   review round): the forbidden-marker checks over the full guard
   evidence text and over the concatenated raw child output/payload
   surface never place that surface in the assertion expression or
   message, because pytest's assertion rewriting would print the full
   operand on failure; each computes a boolean first and asserts only
   the boolean with a fixed non-sensitive message ("surface
   suppressed"). One spawn-blocking defect found in this review and
   fixed with it: the executor census read ``/proc/<pid>/cmdline``
   with a single-backslash ``\0`` split inside the ``python -c``
   program string, which embeds a real NUL byte into the child's argv
   and would make ``subprocess.Popen`` reject the spawn outright; it
   now carries the two-character escape the child parses itself.
7. **Exact timeout ownership (third review round).** The timeout
   branch no longer claims reaping it has not proved. It signals
   exactly two kinds of target and nothing else: (a) one `SIGKILL` to
   the direct child's own process group — the group this parent
   created through `start_new_session`, whose id is the un-reaped
   child's own pid, so no unrelated group can share it — and (b) for
   every guard-recorded descendant sitting outside that group (the
   only tolerated shape being Prefect's flow-run engine in its own
   session) one `SIGKILL` delivered through an exact pidfd handle per
   item 8; the earlier exact-pid form — `/proc` state plus a
   cmdline-prefix comparison followed by a bare `os.kill(pid, …)` —
   was superseded in the fourth round because it still races PID
   reuse between the comparison and the signal. A recorded identity
   that cannot be verified (unreadable evidence file, or missing or
   unequal start-time identity evidence) is never signalled — the
   cleanup proof fails closed instead, and no `setpgid`-style sweep of
   any other session or group ever exists. The direct child is then
   reaped through its retained handle with a bounded monotonic
   `wait()` that is independent of pipe EOF, so a detached survivor
   holding the stdout/stderr pipes open can no longer turn an
   unreaped child into a false "reaped" claim. A bounded output drain
   runs afterwards solely for the fixed secret-marker check (item 6),
   and a drain that times out or fails is itself treated as an
   unproven owned-tree cleanup (fourth review round): a process still
   holding the stdout/stderr pipes open after the kills above may be
   a non-Python detached descendant that no guard record covers (the
   stated limit below), so neither the group settle wait nor the
   tracked detached-identity waits can prove it gone and removing the
   root under it would be unsafe — the cleanup proof fails closed
   with one fixed diagnostic (output drain/pipe EOF unproven, never
   raw output), the secret-marker check applies only to output
   actually recovered, the temporary state root is preserved, and the
   unknown holder is never discovered or signalled.
   Finally the exact group and every signalled detached identity are
   bounded-waited settled gone-or-provably-reused by the same
   start-time identity (item 8). When every owned identity is proven
   reaped the failure reports only fixed facts — role, deadline,
   signal kinds, counts, the direct child's integer return code; when
   any identity cannot be verified or reaped the failure carries only
   fixed PID/state/verification facts — no stdout/stderr, no argv,
   no secret value — and the scenario's temporary state root is
   preserved (the owning test skips its removal) because a retained
   owned process may still hold it. Stated limits, without
   overclaiming: exact-handle termination covers guard-recorded
   Python identities only — the pinned 3.8.8 path starts only the
   uvicorn API server (a group member, per the 05D probe) and the one
   `prefect.engine` process, both of which activate the guard — and a
   hypothetical non-Python, non-group descendant would be neither
   recorded nor swept, so it would have to surface through the
   guard-start-set/census assertions instead; and the reader child
   runs no guard and starts no process of its own, so for it the
   single group kill plus direct-child reap is the complete ownership
   proof.
8. **Start-time identity and exact-handle detached termination
   (fourth review round).** Guard `start` records now also carry the
   guarded process's Linux `/proc` start-time ticks (field 22 of
   `/proc/self/stat`, read once at interpreter startup, while the pid
   provably belongs to that process), and detached-process identity
   for every cleanup decision is pid + those start-time ticks — never
   command text: an unrelated process that reuses a pid cannot
   reproduce the original start time, while it could trivially
   reproduce a 160-byte argv prefix, which is why the earlier pid +
   argv-prefix identity was insufficient to justify a bare
   `os.kill(pid, SIGKILL)`. Classification compares the recorded
   ticks against the live `/proc/<pid>/stat` value: a mismatch is
   proven PID reuse (not ours, never a signal target, not an owned
   leak), a match is the recorded process itself still live at that
   pid (one pid cannot carry the same start time twice within a
   boot), and any missing recorded or live start-time evidence is
   "unverifiable" and fails the cleanup proof closed — as does a
   guard record that carries no integer ticks, which the scenario now
   also rejects up front. Absent-versus-unreadable is classified
   fail-closed as well (fifth review round): `"gone"` is claimable
   only from confirmed absence — the stat open raising `ENOENT` — or
   from the stat's own state letter `Z` (a zombie holds no handle);
   a permission denial, a transient I/O error, or any other `OSError`
   on the open or read, and equally a malformed or truncated stat
   payload — including an extant pid whose process-group or start-time
   field cannot be parsed — is `"unverifiable"`: never `"gone"`,
   never signalled, never counted toward a cleanup proof, and the
   bounded identity settle wait holds it unsettled through its
   deadline so the proof fails closed rather than mistaking an
   unobservable process for a reaped one. Timeout termination of a
   detached candidate goes through an exact pinned handle only:
   `os.pidfd_open` first
   (the handle refers to one exact kernel process object and no later
   PID reuse can retarget it), then — while holding the handle —
   re-verification that the live start-time ticks still equal the
   recorded ones, and only then `signal.pidfd_send_signal(pidfd,
   SIGKILL)` on the handle itself; a
   `ProcessLookupError` after verification means the pinned process
   exited on its own. If pidfd support is unavailable on this
   runtime/kernel or the identity evidence is unavailable, the
   candidate is never signalled and no bare-pid signal is ever the
   fallback: the cleanup proof fails closed, the scenario's temporary
   state root is preserved, and the failure reports only safe
   PID/state/classification metadata (no argv, no start-time value,
   no output, no secret). Signalled detached identities are then
   bounded-waited settled with the same start-time classification
   (gone, or provably reused — a reused pid is not misread as a
   surviving owned process), and the group `SIGKILL` remains confined
   to the exact retained child-created group whose id is still the
   un-reaped child's own pid, with no other signaling broadened:
   `killpg` for the group, pidfd handles for verified detached
   guard-recorded identities, and nothing else. An unproven post-kill
   output drain follows the same rule (fourth review round): a pipe
   holder that is neither guard-recorded nor group-confined — the
   hypothetical non-Python detached descendant of item 7's stated
   limit — is never discovered or signalled, and the cleanup proof
   fails closed instead of claiming a reaped tree it cannot see.
9. **Fixed allowlisted stage locator, canonical Runner import, and
   cached-integer return-code assertions (sixth review round).** The
   first isolated Linux runs of both `scheduled_execution` scenarios
   reached the executor child and failed deterministically with the
   safe payload error class `AttributeError`, but the class-only
   payload could not identify the responsible boundary. Three changes,
   none of which alters the frozen plan above. (a) *Stage locator.*
   The executor program now carries one fixed allowlisted `stage`
   payload label — exactly `imports-settings`, `db-fixture-setup`,
   `docket-scheduler`, `scheduled-row-observation`,
   `runner-start-stop`, `terminal-observation`, `server-teardown` —
   advanced only by its own fixed code before each major boundary and
   retained verbatim on every caught-exception path, so a failed
   child's payload names the boundary that raised. The allowlist is
   enforced inside the child (an unallowlisted label is refused
   fail-closed before it can reach the payload), mirrored parent-side
   as a literal, checked against the child program before launch
   (every label must appear in it, and the program must publish the
   retained marker), and a successful run is asserted to end on the
   final stage. On any caught exception the retained label plus
   `type(error).__name__` remain the only error-identifying payload
   content — no message, traceback, log, argv, raw output, or
   data-derived text is ever added. `_v3_05f_child_status` was
   extended to carry exactly that fixed allowlisted stage (or the
   fixed `unknown` token) beside the class name, length-bounded and
   secret-redacted as before. (b) *Return-code assertion shape.* The
   scenario assertions no longer place a `Popen`/`CompletedProcess`
   attribute in any assertion expression: pytest's assertion
   rewriting renders the full object chain on failure — `args`
   embeds the fixture secret and the object carries the captured
   child stderr — so both children's return codes are cached as
   plain integers first and only those integers are asserted, with
   the fixed safe status message. A full audit of the 05F section
   confirmed the only remaining uses of the process objects are those
   cached-integer reads and the boolean-wrapped forbidden-marker scan
   of the concatenated output surface, which is never an assertion
   operand (item 6). (c) *Boundary correction.* At the runner
   boundary — the only new Prefect surface this stage adds over the
   Linux-verified 05E3 scheduler path — the Runner class is imported
   from its canonical pinned module `prefect.runner`
   (`prefect/runner/runner.py`, the pinned source the frozen path
   itself cites) instead of through the top-level `prefect.Runner`
   attribute lookup. That lookup is the one new, unverified
   re-export on the deterministic failure path: if the pinned
   installation exposes no such re-export it is exactly the observed
   pre-constructor `AttributeError`, and it now surfaces inside the
   observable `runner-start-stop` stage. Should the re-run still
   report `AttributeError` at `runner-start-stop` (or any other
   stage), the retained fixed stage plus class pinpoints the exact
   responsible call for the next exact-source correction; no
   assertion was weakened and no failure path was converted to a
   pass.
10. **Exact-source Runner constructor and existing-deployment
   registration (seventh review round).** The first safe-stage Linux
   runs of both scenarios failed deterministically at
   `runner-start-stop` with the safe payload error class `TypeError`;
   inspecting the exact installed Prefect 3.8.8 source (the
   ADR-pinned tag) showed two boundary mismatches, both corrected
   without changing the frozen scheduled execution path. (a)
   *Constructor.* `inspect.signature(prefect.runner.Runner)` at 3.8.8
   is `(name=None, query_seconds=None, prefetch_seconds=10,
   heartbeat_seconds=None, limit=..., pause_on_shutdown=True,
   webserver=False)` — no `concurrency_limit` parameter exists — so
   concurrency one is expressed exactly as the pinned `limit=1` kwarg
   beside the unchanged finite `prefetch_seconds=300`; no other
   constructor behavior changed. (b) *Registration.* The pinned public
   registration `Runner.add_deployment(self, deployment:
   RunnerDeployment) -> UUID` is decorated `async_dispatch`; its
   `aadd_deployment` body calls `deployment.aapply()` — applying a new
   `RunnerDeployment` through the API — then reads its `storage` and
   `name` and registers the applied id, so it cannot register the
   already-created synthetic row: passing the existing `UUID` is
   invalid, and applying would be an extra API/database mutation that
   breaks the frozen one-deployment/one-schedule assertion. No public
   API at 3.8.8 registers an existing deployment row without
   reapplying it, so the scenario uses the pinned source's own
   registration sink — `Runner._deployment_registry.register_deployment(
   deployment_id, name)` in `prefect/runner/runner.py`, the exact call
   `aadd_deployment` itself ends with and the one the normal
   `start(run_once=True)` poller's registry filter reads — passing the
   existing synthetic deployment id and its fixed name literal, with
   no API call and no second row. Stated boundary, without
   overclaiming: that sink is a pinned-version private attribute, so
   the child guards it fail-closed (one fixed-class `RuntimeError`
   with a class-only surface) if the pinned installation lacks it, per
   the frozen stop-on-mismatch rule; a future Prefect pin must
   re-derive the narrowest registration path from its own exact
   source. (c) *Stage refinement.* The runner boundary's single
   `runner-start-stop` label in item 9's enumeration is superseded by
   four individual allowlisted labels — `runner-construction`,
   `runner-deployment-registration`, `runner-start`, `runner-stop` —
   advanced around exactly the Runner construction, the
   existing-deployment registration, the one `start(run_once=True)`
   cycle, and `stop()` in the retained `finally`; the stop advance is
   skipped while a cycle exception is already propagating (an explicit
   caught-re-raise flag), so a start failure is never mislabeled as a
   stop failure, and a stop failure on an already-failing cycle keeps
   the cycle's label — conservative localization. No assertion was
   weakened and no failure path was converted to a pass; the one-row,
   one-poll, one-port-call, cleanup, and secret controls are
   unchanged.
11. **Expected Prefect Runner control-channel listener refusal (eighth
    review round; frozen listener boundary clarified from exact
    Prefect 3.8.8 source).** The next isolated Linux run localized
    both scenario failures to `runner-start` with the fixed payload
    class `RuntimeError`. Exact pinned source inspection identifies
    the additional operation: `Runner.__aenter__` unconditionally
    enters `self._control_channel`, whose
    `prefect/runner/_control_channel.py::ControlChannel.__aenter__`
    calls `asyncio.start_server(..., host="127.0.0.1", port=0)` and
    thereby attempts a second loopback TCP listener. This listener is
    outside the frozen one-API-listener boundary and must not be
    allowed to reach the OS. The same pinned source provides a
    fail-closed compatible path for this POC: `ControlChannel.__aenter__`
    catches `OSError` from listener setup, leaves `_server` and
    `_port` unset, and returns in its documented kill-only-cancellation
    fallback; the Runner's flow-run submission path catches the
    resulting `RuntimeError` from `ControlChannel.register()` and
    skips control registration. The POC performs no cancellation,
    recovery, or retry, so this disables only the unused control
    listener while retaining the normal `Runner.start(run_once=True)`
    scheduled-run consumer.

    The inherited socket guard shall therefore continue to deny every
    non-API `listen` before the OS call, but for this exact
    `ControlChannel` attempt it records one fixed
    `expected_listener_refusal` event and raises `OSError` (not the
    guard's generic `RuntimeError`) so the pinned Runner takes its
    explicit fallback. The attempt is pinned to the very socket
    object its own non-API port-0 `bind` created — the guard retains
    that socket object plus its exact bound name and requires object
    identity plus the tuple match before classifying a `listen` as
    the expected refusal — because a bare socket id can be recycled
    onto a different socket that the OS may later reassign the same
    ephemeral port; the retained references keep the probe sockets
    alive only until the short-lived guarded process exits. The
    executor asserts exactly one such refusal from its own pid, on
    loopback; any second refusal, any refusal by another process, any
    unexpected guard violation, or any listener other than the single
    reported API listener fails the scenario.
    No additional listener is permitted or created. If the pinned
    runtime does not take the documented fallback or `run_once=True`
    fails without the control channel, the POC stops with that exact
    fixed stage/class evidence rather than allowing a second listener
    or substituting another execution path.
12. **Test-owned OS-assigned API port; the executor's pinned
    `get_client()` fixed-port probe is the blocker, not the control
    channel (ninth review round; frozen from exact Prefect 3.8.8
    source).** With item 11's refusal in place, the next runner-boundary
    failure is a different, earlier listener-adjacent operation whose
    shape was verified against the pinned source. The executor pins
    `PREFECT_API_URL` to unset; the pinned
    `prefect/runner/runner.py::Runner.__aenter__` therefore assigns its
    client from `prefect/client/utilities.py::get_client()`, which —
    with no configured API URL and the ephemeral profile active —
    constructs `SubprocessASGIServer(port=find_available_port())` and
    starts it. `prefect/server/api/server.py::find_available_port`
    does not request an OS-assigned port: it binds RANDOM FIXED
    loopback ports in 8000–8999 inside the caller, i.e. inside the
    executor process, until one bind succeeds. Item 5's guard
    correctly denies every fixed-port non-API bind before the OS
    call, so `get_client()` raises before the `_client` assignment.
    Decision, explicitly: that executor-side probe is NOT permitted
    and NOT relabeled. Broadening the guard to allow fixed-port
    8000–8999 executor binds would let the pinned client construct a
    second API process the scenario does not own, occupy un-scoped
    fixed ports in the shared loopback range, and blur the item 5
    fixed-port rule; and classifying the denial as the item 11
    control-channel refusal would misattribute a `get_client()` probe
    to a listener attempt that is a different call in a different
    method. The denial stays an ordinary fixed-port `network_violation`
    shape and the approved fix removes the need for the probe at all:

    - Before the runner boundary, the executor performs one test-owned
      TCP bind of `127.0.0.1:0`, reads the OS-assigned port, and
      closes the probe socket (it never listens; the guard records it
      as one ordinary non-API port-0 bind whose socket object is
      retained for the item 11 identity policy and can therefore
      never borrow the expected refusal).
    - It then starts the single test-owned
      `SubprocessASGIServer(port=<that exact port>)` — the pinned
      `start(timeout=...)` returns no value, so it is called as a
      statement — and retains that handle for the existing bounded
      teardown and ownership checks: the server's uvicorn child is the
      one tree-wide listener (API role is the only permitted
      fixed-port binder), its API URL — read from the pinned `api_url`
      property, `f"{address}/api"` in the 3.8.8 source — its running
      state, and its process pid are observed when it starts, and its
      still-running state is re-observed after the whole runner cycle;
      the frozen teardown (worker drain while it still serves, then
      `stop()` by that exact handle, then the no-second-server check)
      is unchanged.
    - `PREFECT_API_URL` is scoped to that server's exact loopback URL
      with Prefect's own `prefect.settings.temporary_settings`, which
      takes a single mapping of setting to value — the pinned
      implementation forwards it to `Settings.copy_with_update`, which
      reads `updates.items()` — entered here with exactly one entry,
      `PREFECT_API_URL` mapped to that URL, ONLY around the
      creation and awaited execution of the one
      `Runner.start(run_once=True)` task: `asyncio.create_task` copies
      the current settings context into the task, so the pinned
      `get_client()` in `Runner.__aenter__` resolves a configured API
      URL and constructs no `SubprocessASGIServer` at all, and the
      pinned process worker builds the flow-run subprocess
      environment from the current settings
      (`get_current_settings().to_environment_vars()` beside the
      inherited `PREFECT_*` names), so the single
      `python -m prefect.engine` process inherits the same loopback
      URL. Outside the scope nothing changes: the ambient/configured
      API URL stays unset — asserted by the executor before the
      boundary and re-observed unset after the scope — and the
      isolated DB/profile/settings contract is untouched because the
      scope sets exactly one setting and no environment variable.
    - The executor gains one fixed allowlisted stage label,
      `api-server-start`, between `scheduled-row-observation` and
      `runner-construction` (mirrored parent-side), so a failure of
      the probe, the server start, or the URL observations localizes
      to exactly that boundary; `server-teardown` remains the final
      stage and now only proves the retained handle still the one
      running server.

    Every existing evidence assertion is retained unchanged:
    exactly one `expected_listener_refusal` — the item 11 control
    channel's own attempt, identified by exact socket identity and
    bound-name tuple — from the executor pid; exactly one `listen`
    record at the reported API pid and the exact probe port; zero
    violations and guard errors (so any fixed-port executor probe
    would still fail the scenario); loopback-only bind/connect
    evidence; and the full process/census, store-count, terminal
    state, business-snapshot, and secret-boundary assertions. Stated
    limits, without overclaiming: the pinned `temporary_settings`
    mapping form, `SubprocessASGIServer(port=...)`, `start(timeout=...)`
    called as a statement (it returns `None` in the pinned source), and
    the `api_url` property (`f"{address}/api"`) are used exactly as
    3.8.8 defines them, and any pinned-runtime mismatch (a
    `temporary_settings` argument that is not a mapping, a `start` that
    does not accept the timeout, an `api_url` that is not that address
    plus `/api` at the exact probe port) fails the fixed
    `api-server-start` stage with a class-only payload and stops the
    POC for review rather than broadening the guard or weakening an
    assertion. Source references
    read against Prefect tag `3.8.8` for this item:
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/client/utilities.py>,
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/server/api/server.py>,
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/workers/base.py>,
    beside item 11's `runner.py`/`_control_channel.py` citations.
13. **Pinned Runner lifecycle: no post-completion `stop()` (tenth
    review round; frozen from exact Prefect 3.8.8 source).** The
    latest isolated Linux run carried both scenarios through the
    entire runner cycle — construction, existing-deployment
    registration, context entry with its setup milestones, the
    poller's `run_once`, and a clean context exit — and then failed
    deterministically at `runner-stop` with the fixed payload class
    `RuntimeError`: the explicit `await runner.stop()` that item
    10(c)'s stage map had placed after `Runner.start(run_once=True)`
    had already returned. Exact pinned source inspection proves that
    call invalid and redundant by construction:
    `Runner.start(run_once=True)` in `prefect/runner/runner.py`
    executes `async with self`, so normal completion calls
    `Runner.__aexit__`, which sets `self.started = False`, and
    `Runner.astop()` — the coroutine `stop()` dispatches to —
    immediately raises `RuntimeError("Runner has not yet started")`
    whenever `not self.started`. The approved correction removes the
    post-completion `stop()` call together with item 10(c)'s
    `runner-stop` stage label and its caught-re-raise guard (which
    existed only so a failing `stop()` could not steal the failing
    cycle's label). The normal `Runner.start(run_once=True)` context
    exit — already observable through the retained clean
    `runner-context-exit` stage label — is the lifecycle/cleanup
    boundary for this bounded consumer and remains intact; the
    process census, the runner completion/state/store checks, and
    the API-server teardown are unchanged. One fixed allowlisted
    completion marker, `runner-run-once-complete` (mirrored
    parent/child in the stage label literals), advances only in the
    sequential code after the awaited run-once task returns
    (`runner_task.result()`), so a failure anywhere inside the
    runner boundary keeps its own label; `stop()` is called on no
    path. No assertion was weakened and no failure path was
    converted to a pass; the one-row, one-poll, one-port-call,
    cleanup, and secret controls are unchanged. Source reference
    read against Prefect tag `3.8.8` for this item:
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/runner/runner.py>,
    beside item 12's citations.
14. **Engine-child death before its task run: failed baseline,
    safe source path, two disposable diagnostics, and the applied
    fixture correction — the earlier overclaims withdrawn (eleventh
    review round, revised against the verified evidence).** After
    item 13's lifecycle correction, the latest isolated Linux run
    carried both scenarios through the entire pinned runner boundary
    — the executor reached the fixed `runner-run-once-complete`
    marker and then failed the unchanged store-count assertion — and
    a disposable diagnostic copy that read only safe SQLite
    counts/state types (no logs, exception messages, state payloads,
    task inputs, or results) recorded exactly one flow run in state
    `CRASHED`, zero task-run rows, and guard evidence showing exactly
    three guarded processes: the owned executor, one uvicorn-role API
    server, and one `python -m prefect.engine` flow-run child, with
    zero `network_violation` and zero `guard_error` records.

    What that evidence proves is narrower than this item first
    claimed, and the two unsupported inferences are withdrawn: zero
    guard violations prove only that no guarded Python process
    attempted a denied non-loopback/fixed-port socket operation
    through the wrapped methods — they do NOT prove the engine child
    received the scoped API URL, because a child that dies before
    constructing its client, or before any socket call, produces the
    same empty records; and the child's guard `start` record proves
    only that the guard directory reached it through its `PYTHONPATH`
    — it records no other environment name, so it establishes
    nothing about `LD_LIBRARY_PATH` (which was in any case absent in
    the parent Linux process). No environmental cause is excluded by
    this evidence; the only safe conclusions are that the one
    Prefect actor writing the observed `CRASHED` terminal type here
    is the pinned exit handling of a submitted flow-run process that
    died without a terminal state (item 4), that the pinned
    `run_once` cycle waits for exactly that process, and that the
    child therefore exited abnormally after start, before the first
    task-run row could be created, with the cycle then completing
    cleanly to the marker — a Python-level death inside the narrow
    flow-engine window (argv parse, client construction,
    `read_flow_run`, `read_deployment`, loading the flow from the
    deployment entrypoint, beginning the run).

    The pinned source for exactly that window was then read against
    tag `3.8.8` — the engine launcher `src/prefect/engine.py` (the
    `python -m prefect.engine` entrypoint), the flow-load path it
    drives (`src/prefect/flows.py::load_flow_from_flow_run` and the
    entrypoint loader it dispatches to), and the Runner's exact
    engine-command/environment lines in `src/prefect/runner/runner.py`
    (`Runner._submit_run`) —
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/engine.py>,
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/flows.py>,
    <https://raw.githubusercontent.com/PrefectHQ/prefect/3.8.8/src/prefect/utilities/importtools.py>,
    beside item 13's `runner.py` citation — and the decisive facts
    are: the pinned flow-run loading resolves the deployment
    entrypoint from the deployment row's `path` root, and this POC's
    synthetic raw-ORM deployment row set no `path` at all.

    Two disposable Linux diagnostics, each reading only the same safe
    SQLite counts/state types/name fields, then closed the diagnosis:

    - With the exact synthetic fixture unchanged except
      `path=<repo_root>` added to the ORM deployment row — no
      `PREFECT__FLOW_ENTRYPOINT`, no other change — the run
      progressed through the real scheduled Runner and engine path,
      created the task-run row, and reached every terminal-state and
      count assertion; the only remaining mismatch was Prefect's
      default task-run name — the frozen literal plus a generated
      suffix (`daily-review-sidecar-<suffix>`) — against the frozen
      exact-name assertion.
    - An explicit environment-override diagnostic setting
      `PREFECT__FLOW_ENTRYPOINT` to the fixture entrypoint also
      created the task-run row — but that override is REJECTED as
      the correction: it is the launcher-provided shortcut that
      bypasses deployment entrypoint loading, so it would stop
      characterizing the deployment-driven execution path this POC
      exists to characterize.

    The applied correction is therefore the faithful one and nothing
    else: the synthetic ORM deployment row's `path` is set to the
    repository root the fixture entrypoint lives under (so the pinned
    flow-run loading resolves the entrypoint from its intended
    root), with the entrypoint, scheduling, process/network/store
    gates, and every assertion unchanged; and the fixture's success
    and failure tasks set the pinned task decorator's supported
    `task_run_name` parameter — a plain-string template needing no
    parameters — to the frozen literal, so the task-run name is
    exactly `daily-review-sidecar` with no generated suffix and the
    unchanged exact-name assertion matches; the assertion is not
    loosened to accept a suffix. Not validated yet: this round is
    implemented only — the validation gate is Codex's isolated Linux
    run of the unchanged assertions, and any further mismatch there
    surfaces with the fixed stage label plus safe error class only.
    No frozen assertion was weakened and no failure path was
    converted to a pass, and nothing in this round read or surfaced
    a message, log, parameter, result, state payload, or task input.
15. **Pinned Python emits ``sqlite3.connect`` — not ``open`` — for the
    reader's read-only store connection; the reader audit hook now
    observes it (twelfth review round; frozen from the verified
    pinned-runtime evidence).** The first isolated Linux validation
    after item 14's corrections carried both scheduled scenarios
    through the full executor boundary to their expected terminal
    states: each flow run and its sole exactly-named task reached the
    row's expected terminal state type, every store count matched,
    and all scheduled-run/task identifier, deterministic task-name,
    terminal-state-type, count, and repeated-read assertions passed —
    and each scenario then failed exactly ONE unchanged assertion:
    the fresh reader's ``state_opens`` was empty, so the unchanged
    non-empty and within-exact-store-path assertion failed even
    though the reader had opened and read exactly that store. Cause,
    verified in the pinned Python 3.12/Prefect venv: the reader's
    unchanged
    ``sqlite3.connect("file:" + str(db_path) + "?mode=ro", uri=True)``
    is not a Python ``open`` — an isolated read-only connection in
    that interpreter emitted the audit event ``sqlite3.connect`` with
    exactly that URI as args[0], then ``sqlite3.connect/handle``, and
    no ``open`` event at all — so the reader's ``open``-only audit
    hook was structurally blind to the one store read that assertion
    exists to cover. The correction stays inside that hook (and the
    reader child's own imports): it additionally observes the
    ``sqlite3.connect`` event's database argument — args[0] only,
    never the ``sqlite3.connect/handle`` connection object —
    recognizes ONLY a ``file:`` URI whose query carries exactly one
    ``mode`` parameter with the value ``ro`` (SQLite's sole read-only
    mode), parses and percent-decodes it with the standard-library
    URI parser/decoder, and appends the decoded, normalized
    filesystem path to the existing ``state_opens`` (and, with the
    same one gate, to the existing ``repo_opens`` for a
    repository-under path — nothing broader) only when it lies under
    the respective root; a malformed, non-file, non-local-host, or
    writable SQLite URI fails closed — it is not counted as a state
    read — and no URI, query text, connection object, or SQLite
    content is ever retained or reported in any child payload. The
    ``open`` event handling, the read-only URI itself, the reader's
    permissions, and every existing assertion (``state_opens``
    non-empty and inside the exact store path, ``repo_opens`` empty,
    no socket events) are unchanged. Not validated yet: this round is
    implemented only — the validation gate is Codex's isolated Linux
    run of the unchanged assertions, and any further mismatch there
    surfaces with the fixed safe payload shape only. No frozen
    assertion was weakened and no failure path was converted to a
    pass, and nothing in this round read or surfaced a message, log,
    parameter, result, state payload, or task input.
16. **Codex decision recorded: REVIEW PASS for the V3-05F scoped
    scheduled-execution POC after focused isolated-Linux validation
    (thirteenth review round; append-only — item 15's own "not
    validated yet" statement above remains the historically accurate
    record of that round and is superseded, not rewritten, here).**
    Codex reviewed the full bounded V3-05F scheduled-execution
    changes and then validated the two focused scheduled cases in the
    isolated `auto-polymarket-v3-ci` WSL distro on Prefect 3.8.8 /
    Python 3.12. Exact command selection, run against the isolated
    validation copy:
    `pytest -q tests/test_v3_sidecar_prefect_poc.py -k scheduled_execution`
    — result `2 passed, 52 deselected in 84.33s`. Both the success and
    the controlled-failure scheduled flows passed with every unchanged
    assertion intact: strict deployment-root loading (item 14's
    root-path fixture correction, no `PREFECT__FLOW_ENTRYPOINT`
    shortcut), the deterministic exact task-run name
    `daily-review-sidecar` with no generated suffix, the expected
    terminal states, the store-count and read-only reader path
    (item 15's `sqlite3.connect` audit correction observed as
    intended), listener/process cleanup, the network/loopback guard
    evidence, the secret boundary, and the unchanged-domain
    assertions. `git diff --check` is clean. Precise scope and limits,
    stated without overclaiming: this is focused validation of exactly
    the two 05F scheduled cases — it is NOT a claim that all 54 cases
    ran, nor that the broader CI selections
    (`focused-tests`, `v3-characterization`, `full-suite`) of the
    delivery gate ran or are green. There is no merge and no PR in
    this work; the worktree stays unmerged exactly as recorded here,
    and the delivery gate's pre-merge conditions remain unmet and
    unchanged. No frozen assertion was weakened and no failure path
    was converted to a pass by this validation.
17. **Runner temp-storage isolation corrected after the first
    exact-head GitHub CI run: the focused failure's safe stage and
    error class only, the pinned Runner constructor and
    first-`__aenter__`-mkdir source lines, why the isolated WSL
    validation could not expose the dependency, the disposable
    `TMPDIR=state_root` success diagnostic, and the applied
    environment pin plus post-construction proof — implemented, not
    yet CI-validated (fourteenth review round; append-only).** The
    exact-head `focused-tests` run for PR #505 at head
    `838bb99a203788df5fb3ded9b0bb0712f6945acc` failed the two
    scheduled 05F cases (530 other cases passed) on identical safe
    surfaces — executor return code 1, payload present, retained
    stage `runner-context-entry`, payload error class
    `PermissionError` — and nothing else was surfaced or read: those
    surfaces carry no message, log, traceback, or process output, and
    none was fetched for this record. The `v3-characterization` check
    passed at the same head; `full-suite` was still running when this
    item was recorded and its outcome is deliberately not claimed
    here. Codex's pinned-source diagnosis (Prefect 3.8.8):
    `Runner.__init__` sets
    `_tmp_dir = Path(tempfile.gettempdir()) / "runner_storage" /
    str(uuid4())`, and the FIRST operation of `Runner.__aenter__` is
    `self._tmp_dir.mkdir(parents=True, exist_ok=True)` — before the
    `_loop` assignment and every later client/context setup milestone
    — so the retained opening stage label correctly localized the CI
    runner environment's shared temp location being unwritable, that
    one `mkdir` being exactly the work item 9's stage map places
    under `runner-context-entry`. The thirteenth-round isolated WSL
    validation (item 16) could not expose this because that distro's
    shared temp location is writable: the executed code path was
    identical and only the environment differed, so both scheduled
    cases passed there while leaving the scenario silently dependent
    on an ambient environment property it never asserted. Codex
    confirmed the diagnosis with one disposable Linux copy that
    changed only the executor child's `TMPDIR` to the scenario's
    existing `state_root`: the success scheduled case passed there
    (`1 passed`), and no state-root or external runner-temp data was
    touched by that diagnostic. The applied correction makes the
    dependency an owned scenario property instead of an ambient one:
    `_spawn_v3_05f_child` gained an explicit `temp_root` keyword
    whose value — the scenario `state_root`, passed at both the
    executor and the reader call site — REPLACES any ambient `TMPDIR`
    in the child's copied environment (this function creates only
    this scenario's children), so the pinned Runner constructor
    resolves its storage directory beneath the isolated state root
    and the ephemeral API server and flow-run engine descendants
    inherit the same pin through their copied environments; and the
    executor now proves the isolation rather than assuming it, with
    one boolean-only assertion immediately after the pinned Runner's
    construction that the resolved `_tmp_dir` lies beneath the
    resolved `state_root`, carrying fixed no-path failure text.
    Nothing was suppressed or weakened: `PermissionError` remains a
    hard failure, every existing parent state-root/temp/repository
    separation check, guard gate, cleanup proof, and assertion is
    unchanged, and no failure path was converted to a pass. Status,
    stated without overclaiming: the change is implemented in the
    worktree only; it still awaits Codex's exact-head Linux
    validation and the outcomes of all three PR checks
    (`focused-tests`, `v3-characterization`, `full-suite`) at the new
    head — this item claims no CI result as fixed or passed, no
    commit or push has been made for it, and the delivery gate's
    pre-merge conditions remain unmet and unchanged.
18. **Temp-root correction validated at the exact head: the two
    scheduled cases pass local isolated Linux validation, all three
    exact-head GitHub checks pass, and Codex records REVIEW PASS for
    the code correction — this appended record itself still awaits a
    final exact-head Codex check (fifteenth review round; append-only
    — item 17's own "not yet CI-validated" status above remains the
    historically accurate record of that round and is superseded, not
    rewritten, here).** Item 17's applied correction was committed as
    `b123fda3481f9cada857f891b2968dec6b998705` (the exact current
    head of this work). Codex's local isolated Linux validation of
    the same focused scheduled selection as item 16 —
    `pytest -q tests/test_v3_sidecar_prefect_poc.py -k
    scheduled_execution` — passed at that exact head with result
    `2 passed, 52 deselected in 127.71s`: both scheduled cases passed
    with every unchanged assertion intact, including item 17's new
    checks — the `temp_root` environment pin replacing ambient
    `TMPDIR` at both the executor and reader call sites, and the
    boolean-only post-construction proof that the pinned Runner's
    resolved `_tmp_dir` lies beneath the resolved `state_root`.
    GitHub workflow run `41357543264` ran on exactly that head and
    passed all three PR checks: `focused-tests`,
    `v3-characterization`, and `full-suite` — so the correction's new
    checks are green at the exact head. The earlier head's focused
    failure is carried here only through the previously approved safe
    surfaces item 17 already recorded — executor return code 1,
    payload present, retained stage `runner-context-entry`, payload
    error class `PermissionError` — and nothing beyond those surfaces
    was fetched, read, or repeated for this record. Codex reviewed the
    code correction itself (the `temp_root` keyword, the environment
    replacement, the boolean post-construction proof, and the
    unchanged assertions) and determined REVIEW PASS; no frozen
    assertion was weakened and no failure path was converted to a
    pass. Precise scope and limits, stated without overclaiming: this
    item records validation and check outcomes at the exact head
    `b123fda3481f9cada857f891b2968dec6b998705` only — it is not a
    merge record, no merge has occurred, and the final appended
    record itself (this item) still receives a final exact-head Codex
    check before any delivery-gate disposition; nothing in this round
    read or surfaced a message, log, traceback, parameter, result,
    state payload, task input, or process output.
