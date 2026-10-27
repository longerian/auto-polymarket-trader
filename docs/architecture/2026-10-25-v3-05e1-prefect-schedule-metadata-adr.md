# V3-05E1 — fixture-only Prefect schedule metadata characterization ADR

Status: **FROZEN IMPLEMENTATION BOUNDARY — implementation conditional on the local-only probe**  
Base: `v3` at `65c5e61ab511a42cc5cc2bf97ba9115533944552` (V3-05D, PR #484)  
Behavior change: **yes — fixture/local-only schedule metadata and next-fire observation, if safe**  
Production behavior change: **no**

## Decision

Characterize one bounded Prefect 3.8.8 question: can one explicitly synthetic,
future-only schedule be represented by Prefect's pinned schedule schema,
persisted as metadata in the isolated local Prefect runtime store, and read by a
fresh process with the same deterministic next-fire interpretation, without
starting a worker/serve/agent or executing any flow/task?

This is schedule-description characterization only. A persisted Prefect
deployment/schedule is operational metadata. It is not a `DomainJob`,
candidate, workflow occurrence, approval, trade, or execution authority. No
Prefect state may create, modify, infer, or promote business state or semantic
GREEN. No real sidecar phase or production cron is in scope.

Before adding or changing adapter code, Claude Code must first run a bounded
probe in the existing optional `v3-prefect-poc` environment, using only an
independent temporary Prefect state root and empty cwd. It must establish that
Prefect 3.8.8 can persist and read back a synthetic schedule descriptor without
launching any workflow/deployment serving runtime (serve, worker, agent) or
executing any flow/task — the explicitly test-owned Prefect loopback API
process behind the direct local client is the permitted exception: it starts
and is stopped/reaped. If persistence
requires an API, use only Prefect's direct local API against the ephemeral
loopback service already permitted by 05A–05D, create a uniquely named
test-only flow/deployment inside that temporary store, and retain exact
test-owned process handles for bounded cleanup. The synthetic schedule must be
far enough in the future that it cannot become due during the bounded probe.
No long-lived server, deployment CLI, `flow.deploy`, `serve`, `work`, worker,
agent, or production profile is allowed. If the exact local API path starts a
worker/serve/agent, executes a flow/task, schedules a due run, writes outside
the temporary root, or cannot be reaped precisely, stop at this ADR plus probe
evidence; do not synthesize a weaker proof.

The next-fire interpretation must be derived only from the persisted schedule
metadata plus an explicit fixed, timezone-aware observation instant supplied
by the fixture. Never use wall-clock time as an implicit anchor. Cross-process
reads must return the same normalized schedule fields and next-fire instant.
Any runtime-defaulted or non-deterministic anchor must be rejected or
explicitly frozen in the synthetic schedule before persistence. If Prefect
3.8.8 exposes no stable read-only way to interpret next fire without invoking
the scheduler, report that exact gap and stop at characterization.

## Frozen fixture protocol

1. Use a new OS temporary state root outside the checkout, with an empty cwd
   below it, and set the exact existing five Prefect environment pins from
   05A. Remove every inherited `PREFECT_*` variable before applying those
   pins. Keep the root separate from V3 business storage and production `data/`
   without enumerating or opening `data/`.
2. Construct one explicit `CronSchedule` (or another schedule type only if the
   probe shows it is required) with a literal cron expression, named IANA
   timezone, and an explicit fixed observation instant. Freeze `day_or`,
   timezone, and any schedule-specific fields. Do not derive any field from
   current time, environment, config files, local machine timezone, or a
   production schedule.
3. Persist only a uniquely named synthetic flow/deployment schedule in the
   temporary Prefect store if the probe demonstrates that direct local API
   persistence is necessary. Use no business flow body and no worker or
   executor. Keep API access loopback-only; capture and verify destinations
   and the exact Prefect service process identity. If a deployment API is not
   necessary, use the least capable Prefect schema serialization supported by
   3.8.8 and document the persistence limitation precisely.
4. In a fresh interpreter, reopen the same temporary root under the same
   scrubbed environment/cwd rules. Read only the exact synthetic metadata
   record. Normalize the schedule type and all behavior-bearing fields; omit
   parameters, results, credentials, deployment storage/build/infrastructure
   configuration, and unrelated runs.
5. Compute/observe a bounded next-fire instant from the persisted descriptor
   and the explicit fixture observation instant using only the pinned
   Prefect-supported path. Repeat the read in the same process and in another
   fresh process and require identical normalized fields and UTC instant.
   Capture at most the first next fire; do not poll or wait for it to occur.
6. Cover a DST-observing IANA timezone around a frozen DST boundary, repeated
   reads, and malformed/unsupported schedule configuration. Invalid, missing,
   ambiguous, or timezone-naive schedule inputs fail closed without defaulting
   to host timezone or `now()`. Verify the documented Prefect 3.8.8 DST
   interpretation against an independently fixed expected UTC instant; do not
   turn a discrepancy into a softened expectation.
7. Keep immutable fixture `DomainJob`, checkpoint-prefix, and semantic-outcome
   snapshots in the parent and prove they remain value/byte equal. Verify the
   Prefect store contains only the synthetic operational metadata needed by
   this fixture and no flow/task execution occurred. Stop/reap only exact
   test-owned services with bounded waits before removing the temporary root.

## Acceptance and veto matrix

| Dimension | Required evidence | Veto / stop condition |
|---|---|---|
| Schedule metadata | Exact Prefect 3.8.8 schedule schema/type and normalized behavior fields survive a writer exit and are readable by a fresh interpreter from the same temp Prefect root | In-memory-only object represented as persisted metadata; defaults from wall clock/host timezone; data from any non-test deployment |
| Deterministic next fire | Same explicit timezone-aware anchor and persisted schedule produce the exact same first UTC fire instant in repeated and cross-process reads, including a frozen DST boundary | No stable pinned-version path; implicit `now()`; timezone-naive result; unexplained DST mismatch; waiting for a real fire |
| Invalid configuration | Bad cron, invalid timezone, missing/ambiguous input, or unsupported schedule fails closed before returning a fire time | Silent fallback, coerced timezone, or fabricated next-fire time |
| Execution boundary | No workflow/deployment serving runtime (serve/worker/agent) starts; no flow/task is invoked; no business port or production entrypoint is imported | Any execution, worker, workflow/deployment serving runtime, agent, or due flow run |
| API and process isolation | If local API is required, it is loopback-only, rooted in the explicit temp state, and every test-owned process is verified stopped using retained identities/handles | External URL, credentials, repository or live data access, process-name/port sweep, or unverified cleanup |
| Domain isolation | Immutable DomainJob/checkpoint/semantic snapshots are equal before and after all reads; no GREEN or approval is emitted | Business state change or any operational state interpreted as business authority |
| Repeatability | Repeated same-process and fresh-process observations are byte/value identical for normalized metadata and first UTC fire time | Unstable ordering/defaults, hidden clock dependence, or reader mutation |
| Quality and scope | Only this ADR, the existing POC adapter if required, and its existing focused test module; focused tests, V3 characterization, Ruff, compile, `git diff --check`, scope audit | CI test selection change, dependency change, weakened assertion, V2/master or out-of-scope file change |

Exact-head Linux `focused-tests`, `v3-characterization`, and `full-suite` are
required. The full-suite selection stays unchanged. A timeout change beyond
the explicitly approved amendment below, test skip/removal, weakened
assertion, or out-of-scope implementation is a veto.

## Allowed implementation surface

- This ADR, including a concise probe/evidence disposition appendix.
- `trader/runtime/sidecar_prefect_poc.py` — additive, narrow fixture-only
  schedule metadata/observation helper only if necessary and safe; never
  imported by production/domain modules.
- `tests/test_v3_sidecar_prefect_poc.py` — synthetic fixture-only persistence,
  timezone/DST, repeated/cross-process read, state invariance, no-execution,
  process/network/path isolation, static boundary and redaction checks.
- `.github/workflows/ci.yml` — only the `full-suite` job timeout specified by
  the user-authorized amendment below; test commands, selections, and every
  other job setting remain frozen.

No dependency, CI selection, timeout beyond the amendment below, normal
runtime, database/schema, production caller, production schedule, V2/master,
strategy, risk, research, Agent/Gateway, approval, execution, or business
write changes are in scope.
Preserve all 05A–05D environment scrubbing, cwd-derived config isolation,
loopback, credential and secret redaction, fixed read-only history surface,
test-owned process identity and exact cleanup boundaries.

## Review and delivery gate

Codex owns this frozen boundary, the acceptance decision, and independent
exact-head adversarial review. Claude Code implements only within this ADR and
must repair concrete Codex findings until Codex explicitly records review PASS.
The implementer may not self-approve. Merge only into isolated `v3` after
local focused/static validation and all three required exact-head Linux checks
are green. After merge, update #143 and #181 with precise consumed/unconsumed
semantics and evidence, fast-forward the clean primary `v3`, verify it is
clean, and remove only this task's branch/worktree after confirming no
unrelated state is present. Do not start V3-05E2.

## Consumed and unconsumed semantics

Consumed if accepted: one future-only synthetic Prefect schedule description
can be persisted/read locally and its first fire time interpreted
deterministically across processes for the frozen timezone/DST fixtures. This
remains an operational observation only.

Still unconsumed: production cron/deployment registration or replacement,
worker/serve/agent operation, flow/task execution, real sidecar scheduling,
business-job creation/claim/approval/trading authority, retry/recovery,
semantic GREEN, production history/observability, V2/production behavior, and
all strategy/research/risk/execution semantics.

## Appendix: probe evidence disposition (2026-10-25)

The bounded probe ran before any adapter change, in a fresh disposable
interpreter environment holding only the pinned `v3-prefect-poc` pair
(Prefect 3.8.8, FastAPI 0.154.0), against a fresh independent OS
temporary state root with an empty isolated cwd under it, every
inherited `PREFECT_*` variable removed before the exact five 05A pins
were applied. One writer process persisted the fixture; one fresh
reader process — launched with hostile `PREFECT_*` overrides in its
environment and a hostile configured working directory holding a
`.env` — reopened the same root under the same scrub/pin/cwd rules.
No workflow/deployment serving runtime (serve, worker, agent), deployment
CLI, `flow.deploy`, or flow/task invocation ran. The explicitly test-owned
Prefect loopback API process behind the direct local client did start against
the temporary store — the one 05A–05D permit — and both processes drained the
background workers, stopped and reaped that exact service, and the root was
removed and confirmed gone. Measured results:

- **Persistence works through the direct local API.** The pinned
  local store keeps schedule metadata only on a deployment, so a
  deployment was necessary: `create_flow_from_name` plus
  `create_deployment` (paused, one schedule, no entrypoint,
  no parameters) against the ephemeral loopback service left exactly
  `flow=1`, `deployment=1`, `deployment_schedule=1` and
  `flow_run=0`, `task_run=0` rows — metadata only, no execution. The
  fresh reader read the identical record back (same deployment id and
  name, `paused=true`, one active schedule, identical cron/timezone/
  `day_or`), and its two reads left every table count unchanged.
- **The pinned read-back schedule object carries no date path.**
  `read_deployment_by_name` returns the client transport
  `CronSchedule` (`prefect.client.schemas.schedules`), which is a
  pydantic model with validators but no `get_dates`; the pinned
  date-interpretation path is the server
  `CronSchedule`(`prefect.server.schemas.schedules`, async
  `get_dates(n, start, end)`), reconstructed from the persisted
  normalized fields — the same reconstruction the pinned server
  performs on persisted deployment schedules. Both schemas share the
  exact `cron`/`timezone`/`day_or` field surface.
- **First-fire interpretation is deterministic and DST-explicit.**
  The frozen fixture (cron `30 1 1 * *`, `America/New_York`,
  `day_or=true`, first fire at least days away) interpreted at two
  explicit fixed timezone-aware anchors — 2026-10-25T00:00Z and
  2026-11-02T12:00Z, spanning the 2026-11-01 fall-back boundary —
  produced exactly `2026-11-01T05:30:00+00:00` and
  `2026-12-01T06:30:00+00:00` in the writer, on repeat in the same
  process, and in the fresh reader process. Both instants match an
  independent stdlib `zoneinfo` derivation (the ambiguous 01:30 local
  time on 2026-11-01 resolves to its first occurrence, the EDT side),
  so the DST interpretation is explained, not accommodated.
- **Two pinned-version fail-closed gaps measured.** The pinned schema
  itself raises `ValidationError` for a malformed cron and for an
  invalid timezone name, but it *accepts* a missing timezone
  (`timezone=None` round-trips as null) and its `get_dates` *accepts*
  a timezone-naive `start` (and defaults an omitted one to the wall
  clock). The implemented surface therefore validates and rejects
  both itself: a naive observation instant, a timezone-naive record,
  an unsupported schedule type, and a malformed cron/timezone never
  reach a fire time.
- **Isolation held.** No API URL was configured in either process,
  the resolved sqlite store stayed inside the explicit temporary root
  despite the reader's hostile overrides and configured cwd, every
  socket destination stayed on loopback, and both ephemeral services
  were confirmed stopped and reaped before root removal.

Disposition: the probe question is answered YES within this ADR's
bounds, so implementation proceeded in exactly the three allowed
files; nothing above weakens any veto, and the two measured schema
gaps are carried as explicit fail-closed obligations in the adapter
surface and its tests.

## Appendix: user-authorized full-suite timeout amendment (2026-10-27)

The operator explicitly approved raising only the Linux `full-suite` job's
GitHub Actions `timeout-minutes` from 35 to 40. The original timeout veto is
superseded only for this exact job and value; the test command and selection
remain unchanged, and no other job timeout or CI behavior may change.

Evidence: repeated full-suite attempts completed `pytest -q` successfully in
approximately 34:25–34:43, with no test failures, but the enclosing job was
cancelled at its 35-minute limit during post-test completion. The preceding
#484 baseline completed in about 34:36.
The five-minute increase provides bounded job-level completion margin for the
already-passing suite and cleanup; it does not relax acceptance or remove
coverage. Exact-head `focused-tests`, `v3-characterization`, and `full-suite`
must all conclude green before merge.

The implementation change is limited to this ADR and the `full-suite`
`timeout-minutes: 35` to `timeout-minutes: 40` line in
`.github/workflows/ci.yml`. Test files, test selection, dependencies, other
timeouts, runtime code, production behavior, and V2 remain out of scope.
