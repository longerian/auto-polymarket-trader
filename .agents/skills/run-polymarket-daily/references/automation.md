# Automation contract

The twelve-hour base task and every research/preflight phase are limited to remote
reads, evidence-backed web research, deterministic preflight, and local project
writes. A future auto-enabled T-2 directive may additionally invoke only the
dedicated deterministic `daily-auto-execute` command described below. No other
scheduled remote mutation is permitted.

## Scheduling authority (Issue #55)

Project SQLite is the single source of truth for T-2 scheduling:

- The moment a scan prepares candidates, every future T-2 directive is
  persisted durably as a `scheduled` row in `automation_runs` — before any
  research runs, so an Agent timeout can never lose the occurrence.
- One **fixed recurring dispatcher job** (created once at the OpenClaw gateway
  level by the operator, never by an isolated session at runtime) claims due
  work via `python trader.py t2-dispatch --now --json` — one candidate per
  claim (default batch 1; the lease protects started work only) — and runs
  each claimed candidate's read-only research loop, re-invoking the tick for
  the next due sibling only when the processed output's state-driven
  `session_action` is `"continue"` (a clearly successful terminal durable
  outcome). Any retry-later requeue, investigate/blocker, deterministic
  `failed`, or `missed` stops the dispatcher session — no further
  `t2-dispatch` call — so the next fixed 15-minute tick owns any reclaim.
- Agents must **not create, modify, or delete any platform cron or one-shot
  task** for T-2 directives. Isolated sessions never need cron-write
  permission; scheduling lives entirely in the database.
- Claiming is idempotent: a row moves `scheduled → running` under an atomic
  claim guarded by a 60-minute lease. Overlapping dispatcher ticks can never
  double-claim one candidate. An expired lease re-arms the row for a later
  tick, bounded by at most three claims; after that the row fails closed as
  missed with the normal `t2_recheck_missing` blocker. A candidate that
  passes its kickoff unexecuted resolves as `expired_without_execution`.
- `python trader.py t2-dispatch --inspect --json` shows the durable scheduler
  state read-only for observability.

## Twelve-hour base task

Schedule the recurring base task at Beijing `08:00` and `20:00` in
`Asia/Shanghai` (production cron `0 8,20 * * *`) using:

```text
RRULE:FREQ=DAILY;BYHOUR=8,20;BYMINUTE=0;BYSECOND=0
```

Use this exact base prompt:

```text
Use $run-polymarket-daily to resume or create today's workflow in automation read-only mode. Scan the next 48 hours, complete due T-24/T-2 research and read-only preflight, update local SQLite/reports/diagnostics, and report only actionable changes. Never submit, cancel, replace, close, or reprice a real order. Every future T-2 directive is already persisted as durable scheduled work in project SQLite; the fixed recurring T-2 dispatcher job claims and runs due work via `python trader.py t2-dispatch --now --json`. Do not create, modify, or delete any platform cron or one-shot task for T-2 directives. For T-24 research, consume the machine-readable scan_batch block of the daily-run JSON output: complete exactly the candidates listed in scan_batch.batch_keys (the bounded unfinished occurrence batch, at most 8, deterministic priority order), writing each research/<candidate>.json file before moving on — every written file is a durable checkpoint, so never redo a candidate listed in scan_batch.completed_keys. Immediately before researching one candidate and right after its research JSON lands, record a durable local progress marker: `python trader.py scan-note --workflow <workflow-id> --candidate <key> --stage started|completed` (append-only audit row, never a scheduler; scan-progress uses it to report the candidate/stage in flight at a hard kill). After the batch, rerun the same daily-run command so finalize covers the finished candidates, then report the returned scan_batch progress (completed / remaining / blocker) and stop researching for this occurrence — the next scheduled occurrence resumes from the durable remaining set. If approval is required, display the exact snapshot and tell the user to reply in that match-specific task.
```

Run the deterministic entry as:

```text
python trader.py daily-run --source automation --read-only --hours 48 --json
```

Treat `remote_writes_allowed: false` as mandatory. An unchanged healthy run may
update its local heartbeat without generating a noisy finding.

### Bounded T-24 research batches (Issue #54)

One base occurrence never researches the whole manifest. The daily-run JSON
carries a machine-readable `scan_batch` block: `batch_keys` is the bounded
unfinished occurrence batch (at most 8 candidates — `SCAN_RESEARCH_BATCH_LIMIT`
— in the deterministic leadership ranking), `completed_keys` the durably
checkpointed candidates. Each written `research/<candidate>.json` file is a
per-candidate durable checkpoint: a timeout or failure keeps every finished
file, the next occurrence resumes from `remaining_keys`, and completed
candidates are never redone. Around each candidate's web research the Agent
records a durable local progress marker — `python trader.py scan-note
--workflow <workflow-id> --candidate <key> --stage started|completed` — an
append-only audit row (never a scheduler); `scan-progress` combines those
markers with the file checkpoints to surface the candidate/stage in flight
at a hard gateway kill (`in_flight`), so a timed-out session leaves a
machine-readable post-mortem trail at every boundary, not only when the
final daily-run rerun returns. After the batch, rerun the daily-run command so
the idempotent `finalize_t24` covers the finished candidates, report the
returned progress (`completed / remaining / blocker`), and stop researching
for this occurrence. `python trader.py scan-progress --json` projects the same
durable state read-only for post-mortems, and every base occurrence records a
`base_scan_batch_progress` audit event.

The T-2 directives surfaced by `daily-run` are limited to the next 24 hours and
include all active workflow lineages, not only the workflow created by the
current scan; the durable scheduler rows cover every future candidate
regardless of horizon. Each durable row's identity is derived from
workflow id plus market id plus the exact scheduled time, so repeated scans
and base occurrences never duplicate work. Directive `rrule` fields are
descriptive metadata only — they are never materialized into platform
tasks.

The production recurring base job and the fixed T-2 dispatcher job are bound to
the primary checkout at the OpenClaw gateway (see `docs/automation.md` for the
exact job specs). Both share the same SQLite and run artifacts as interactive
operation. Pausing the dispatcher never authorizes any pending trade, and
resuming it never converts ordinary conversation into trade approval.

## Match-specific T-2 dispatched work

Durable T-2 work is claimed at kickoff minus two hours (the stored
`scheduled_for`). Convert the timezone-aware kickoff to UTC before subtracting
two hours. The claimed job carries this exact prompt template, replacing only
the two braced identifiers:

```text
Invoke $run-polymarket-daily for workflow {workflow_id} and market {market_id} in background-read-only mode. Remote reads and local project writes are permitted. Never perform any remote write: do not submit, cancel, replace, close, or reprice an order.
```

Run or resume the named workflow, refresh only the named candidate, perform its
T-2 research and read-only preflight, and record the result. Do not approve a
trade. If claiming or execution fails or is missed, the durable row records
`t2_recheck_missing`; execution stays blocked until a successful current T-2
recheck is recorded.

The dispatcher occurrence must drive the returned state machine to a terminal
read-only decision. After the first command, if `required_action` is
`research_t24`, this candidate's T-24 research is missing (it was deferred by a
bounded base batch whose T-2 window opened before the next base slot): the
dispatcher session must NEVER write `research/<candidate>.json` directly —
direct authoritative writes are quarantined into `.routing-violations/` by the
#112/#114 routing validator. The only sanctioned channel is the
single-candidate catch-up producer:

```text
python trader.py k3-dispatch --workflow <workflow-id> --candidate-key <key> --run-started-at-epoch $(date +%s) --json
```

which routes through the SAME `delegate_t24_candidate()` envelope →
specialist staging → schema/provenance validation → atomic promote lifecycle
as the batch dispatch (issue #121). After a successful promote, rerun the
**original candidate-scoped daily-run command from this directive (NOT
k3-dispatch)** so `finalize_t24` covers its digest, then continue the ladder below.
If the producer fails, times out, or reports an insufficient budget, leave the
candidate pending for the next occurrence (retryable durable checkpoint),
report the blocker, and never fabricate research success. The durable row
stays non-terminal `running`, so the same dispatcher session keeps working the
same claimed row and must not re-invoke `t2-dispatch`. If `required_action` is
`research_t2`, read the returned scoped
candidate, research brief, and template; complete the candidate's local-language
source ladder; write the exact research JSON; and rerun the same command. Do not stop merely because preparation created a
template. Continue until the result is `approve_trade`, a terminal
`no_trade`/`none` result, or a blocker. If the source ladder genuinely
cannot be completed, leave the artifact missing and report that blocker rather
than fabricating research.
When a valid approval snapshot is produced, display it in that match-specific
dispatched run. Tell the user to reply `批准当前策略` in the same task. The
dispatched turn itself remains read-only; only the later explicit user reply is
interactive approval.

Use this exact deterministic command for each claimed T-2 occurrence:

```text
python trader.py daily-run --workflow <workflow-id> --market <market-id> --source automation --read-only --hours 48 --json
```

Replace both identifiers with the claimed job's named workflow and market. Never
use an unnamed workflow or omit the market scope for a T-2 job; either could
refresh the wrong lineage or leave the workflow waiting without running the
match-specific recheck.

### Future auto-enabled T-2 variant

Changing configuration never rewrites a durable scheduled row's authority. A T-2
directive emitted after both `[trading].mode = "auto"` and
`[auto_trading].enabled = true` includes an explicit automatic tail. Its
research and preflight phase still uses the exact read-only command above. Only
after it reaches an exact `approve_trade` snapshot may it run:

```text
python trader.py daily-auto-execute --workflow <workflow-id> --market <market-id> --json
```

Use the claimed job's exact workflow id and market id; never substitute a latest
workflow or another candidate. Never call generic `execute` or `daily-approve`.
The dedicated command must independently re-prepare the immutable snapshot and
return `eligible` plus a remote order id before reporting a submission.

The deterministic pilot policy automatically submits only at or below the lower
of 1% of equity or 8 USDC fee-inclusive maximum loss. A candidate above that
limit but at or below the lower of 2% or 16 USDC returns `manual_review` and the
exact snapshot must be shown for explicit approval. Anything above the hard
limit is rejected. Automatic daily additions and unresolved-risk additions are
each capped at the lower of 3% or 24 USDC, with no more than three automatic
orders per UTC day.

For `manual_review`, display the exact snapshot. For `disabled`, `rejected`,
`halted`, or any error, make no remote mutation and report the reason. Never
cancel, replace, close, reprice, chase, top up, or retry from automation. A
submission error or failed post-submit synchronization opens
`auto_execution_halted`; all later automatic attempts must stop until the remote
state is diagnosed and the halt is explicitly resolved.

## Runtime boundary

Bind production automation to the primary project checkout so interactive and
dispatched runs share SQLite, run artifacts, and environment configuration.
Keep the computer powered on and the OpenClaw gateway running. Do not create
any platform scheduling state by reading this reference; the base job and the
fixed dispatcher job are created once by the operator (see `docs/automation.md`).

Report automatic submissions, actionable changes, manual approval requests,
blockers, missing T-2 checks, or repeated failures in the delivery channel.
A genuinely empty dispatcher tick (first `t2-dispatch` claims nothing, no
`missed`, nothing processed earlier in that session) must end with the
literal final response `NO_REPLY` — gateway structural suppression — while
a session that already performed work reports it normally; healthy
unchanged cycles stay quiet apart from their local heartbeat.
Pause or resume the fixed jobs through OpenClaw gateway configuration. Pausing
the base task does not authorize any pending T-2 work or trade, and resuming it
never converts ordinary conversation into trade approval.
