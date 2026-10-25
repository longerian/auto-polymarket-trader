# V3-05D — fixture-only Prefect process-interruption characterization ADR

Status: **FROZEN IMPLEMENTATION BOUNDARY — implementation conditional on the safety probe below**
Base: `v3` at `87a225f7e2b4d6075fb9b824133e3cdb145d2a52` (V3-05C, PR #481)
Behavior change: **yes — fixture/local-only abrupt process-interruption observation, if safe**
Production behavior change: **no**

## Decision

Characterize exactly one local operational question: when a test-owned POC
writer process is abruptly interrupted while its injected read-only fixture
port is in flight, what does a fresh interpreter observe from the same
isolated Prefect 3.8.8 state root through the existing V3-05B
`read_local_terminal_history` reader?

This is a process-interruption characterization only. It is not business crash
recovery, Prefect `CRASHED` state semantics, a recovery policy, an automatic
replay guarantee outside this fixture, or evidence of DomainJob/checkpoint
progress. Do not infer any state type for an interrupted run unless the exact
Prefect 3.8.8 fixture evidence establishes it. A nonterminal state must remain
unreported by the terminal-only reader; an empty terminal result is an
observation, not success.

Implementation may proceed only if a preliminary fixture probe demonstrates
that both the exact writer process and every Prefect-owned ephemeral service
process it starts can be safely terminated and verified as gone using process
identities/handles created and retained by this test. If Prefect 3.8.8 escapes
the test-owned process group without a precise retained handle, reaping is
uncertain, cleanup can only use a port/process-name sweep, or the isolated store
cannot be reopened read-only by a fresh interpreter, stop at this ADR plus the
probe evidence. Do not weaken the boundary or force an implementation.

## Frozen fixture protocol

1. Use one fresh OS temporary state root, outside the checkout, and one empty
   temporary working directory below it. The test parent owns both and removes
   them only after all test-owned processes are verified stopped.
2. Start one Python writer child with a new, test-owned process group/session.
   Give it only the repository adapter source path, the temporary paths, and
   fixed synchronization paths as arguments. It must scrub inherited
   `PREFECT_*`, set exactly the five 05A fixture pins, enter the empty isolated
   cwd before the first Prefect import, and inject only a read-only fake port.
   Load the adapter by source path without importing `trader` or reading
   credentials. Apply the existing repository-open and loopback-socket audit
   boundaries.
3. The fake port records exactly one entry using a test-owned synchronization
   primitive, then blocks without touching business state. Wait for that exact
   signal with a finite deadline. The parent verifies the writer's exact PID
   and owned process-group identity before issuing one interruption to that
   writer/group. Do not enumerate and kill unrelated processes; do not use
   `taskkill /IM`, `pkill`, `killall`, port sweeps, or process-name matching.
4. Retain exact identities/handles for any Prefect ephemeral API process
   created by the writer. Stop only processes started by this fixture, with
   bounded waits. Verify writer and service processes are gone before opening
   the store or deleting its root. If service ownership/reaping cannot be
   demonstrated, abort and preserve diagnostic evidence in the test result;
   cleanup must still only target retained test-owned identities.
5. Start a fresh reader interpreter, with the same isolated root and the 05A
   scrubbed environment/cwd protocol. It must invoke only the existing
   parameter-free, fixed-flow, two-query, terminal-only 05B reader. The reader
   must not invoke the flow/task, import a business writer, or mutate Prefect
   state. Exit naturally, drain/stop/reap only its own ephemeral service, then
   verify the read left the Prefect store unchanged.
6. Keep the exact fixture DomainJob snapshot, checkpoint prefix, and semantic
   outcome snapshot in the parent. Prove they are byte/value-equal before the
   writer and after the reader. Prove the fake port entered exactly once and
   was never automatically replayed; the reader adds no calls. Do not describe
   this as proof that arbitrary restarts cannot replay work.

The writer interruption is abrupt, so its ordinary Python `finally` teardown
must not be assumed to run. The parent is responsible for the bounded cleanup
described above. Every wait (writer-ready signal, process exit, service reaping,
reader completion, store access) must have an explicit finite timeout. A timeout
is a failed characterization and must not be converted into a pass by skipping
the cleanup check.

## Acceptance and veto matrix

| Dimension | Required evidence | Veto / stop condition |
|---|---|---|
| Scope | One local fixture flow/task process, one injected read-only fake port, one abrupt interruption, one new interpreter using the same temporary Prefect root | Deployment, schedule, worker, persistent service, application port, real Agent/Gateway, or any production caller |
| Prefect observation | Capture only what Prefect 3.8.8 actually persisted; read through the existing 05B terminal-only reader; if the interrupted run is nonterminal, it is absent from returned terminal records | Claiming `CRASHED`, `FAILED`, `COMPLETED`, successful recovery, or any unmeasured state; returning nonterminal as terminal or as success |
| No replay | The read-only fake's exact entry count remains one after interruption and reader exit; no new flow/task call appears in the reader process | Any automatic flow/task invocation, second port entry, or unsupported inference from a counter that does not span the child boundary |
| Domain isolation | Immutable fixture DomainJob, checkpoint prefix, and semantic outcome remain equal before/after | Any business write, checkpoint change, new semantic outcome, or GREEN claim |
| Reader isolation | Existing reader API, query count/shape, fixed flow selector, terminal filter, and redaction/parameter/result exclusions remain unchanged | Adding reader selector/state-history/parameters/results, widening terminal types, or exposing secrets |
| Process ownership and cleanup | Exact test-owned PID/process-group identities or retained handles; bounded interruption/reaping; verify every owned process stopped before store reopen/removal | Killing any process not created by this test; broad process/port discovery; escaped/unowned server; unverified child cleanup; timeout treated as success |
| Hermeticity | Fresh temp root outside checkout, isolated cwd, exactly the 05A `PREFECT_*` pins, loopback-only API, fresh interpreter, no external API/credentials/repo state/`data/` access | Configured API/profile/cwd redirect, non-loopback socket, credential read, repo artifact, or any live `data/` access |
| Quality and scope | Only this ADR, the existing POC adapter if required for safe fixture reuse, and its existing focused test module; focused tests, V3 characterization, Ruff, compile, `git diff --check`, and scope review | CI/test selection or timeout budget change, weakened existing assertion, dependency/runtime/production module change, V2/master change, or work outside isolated worktree/temp fixture |

The exact-head Linux `focused-tests`, `v3-characterization`, and `full-suite`
jobs are required; full-suite remains within the existing 35-minute budget.
If the safe-probe gate fails, no code change, PR, merge, or continuation to
another slice is authorized by this ADR.

## Explicit exclusions

No real crash-recovery semantics; no Prefect `CRASHED` claim; no recovery,
resume, retry policy, idempotency, checkpoint, DomainJob attempt, state
transition, schema, migration, or write path; no deployment/schedule/worker,
persistent service, real sidecar phase, Agent/Gateway, trading, semantic GREEN,
C6a/C6b/d5d2 decision, V2/master, production wiring, or live data access. Keep
the 05A-C `PREFECT_*`, cwd-derived config, external API, loopback, credentials,
secret-redaction, reader, and 35-minute test-budget boundaries unchanged.

## Review and delivery gate

Codex owns this frozen architecture boundary and the acceptance decision.
Claude Code implements only after the ADR is committed. Codex independently
reviews the exact PR head adversarially, returns concrete findings to Claude
Code until explicit review PASS, and does not allow the implementer to
self-approve. Merge to isolated `v3` is permitted only after Codex PASS, local
validation, and all three exact-head Linux checks are green. After merge,
update #143 and #181 with consumed/unconsumed semantics and evidence, fast-
forward the primary `v3` checkout, confirm it is clean, and remove only this
task's branch/worktree after verifying it contains no unrelated state. Do not
start a subsequent slice.

## Consumed and unconsumed semantics

Consumed if accepted: one test-owned fixture process was interrupted during a
read-only fake-port call; a fresh interpreter observed only the terminal
operational records available through the 05B reader; the fixture did not
auto-replay and DomainJob/checkpoint/semantic snapshots stayed unchanged.

Still unconsumed: business crash recovery or replay semantics; any claim about
Prefect `CRASHED`; any DomainJob/checkpoint recovery or attempt behavior;
deployment, schedule, worker, production runtime/history; Agent/Gateway trust
or invocation; semantic evidence/GREEN; delivery/cutover; and all
V2/production/trading behavior.
