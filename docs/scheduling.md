# Unattended Scheduling

How to run the trader without an operator at the keyboard, and the safety
gates that must be in place before you do.

## Three kinds of scheduling state (read this first)

1. **Repository reference (this repo).** `openclaw/cron/cron-manifest.yaml`
   and the checked-in prompts under `openclaw/prompts/` are secret-free
   reference/disaster-recovery copies of the intended OpenClaw cron jobs
   (restore procedure: `openclaw/README-restore.md`). They are exported
   snapshots: the deployed gateway can be ahead of them, or deliberately
   different, and several prompts themselves state that the live cron
   message registered at the gateway is the source of truth. **A schedule
   found in Git is not proof that it is currently deployed.**
2. **Deployed OpenClaw runtime (authoritative).** The OpenClaw gateway's cron
   jobs are the actual production scheduler — currently the base scan
   (every 12 hours at Beijing 08:00/20:00, restored 2026-08-20 and kept
   aligned with the repo reference copies), the fixed T-2 dispatcher (every
   15 minutes, issue #55), the fixed recovery dispatcher (issue #35), and
   the 21:00 daily review. Registering, updating, pausing, or resuming a job
   is an operator-side deployment step at the gateway, mirrored back into
   the repo manifest afterwards.
3. **Legacy Windows/Codex scheduling.** Windows Task Scheduler +
   `scripts/daily-cycle.ps1` and system-crontab examples from the Codex era,
   kept at the bottom of this document for history and alternate
   deployments. Not the current production path.

## Platform support

| Path | Status | Scheduler script | Research driver | Shell |
|---|---|---|---|---|
| **Linux + OpenClaw** (current default) | active | `scripts/daily-cycle.sh` + OpenClaw cron | OpenClaw cron + web_search / Tavily | Bash |
| **Windows + Codex** | legacy / alternate | `scripts/daily-cycle.ps1` | Codex Automation / Kimi CLI | PowerShell |

Both wrappers run the identical safe read-only cycle and share the same
Python engine, SQLite database, and strategy definitions.

## What "unattended" can and cannot do

The `daily-run` state machine orchestrates the deterministic steps (scan,
calculate, preflight) but **pauses whenever it needs research** and **pauses
before submitting any order**. Four things can fill the research pause:

1. **OpenClaw** (current default) — `python scripts/openclaw_research.py --run <RUN_ID>` renders
   the research prompt with OpenClaw-specific instructions, then OpenClaw uses
   its built-in `web_search` (Brave), `web_fetch`, and Tavily skill to conduct
   research and write the JSON files. Validate with `--validate-only`. Suitable
   for unattended operation via OpenClaw cron jobs.
2. **Kimi CLI** — `python scripts/kimi_research.py --run <RUN_ID>` invokes
   Kimi CLI headless (add `--agent-arg=--yolo` for unattended file writes),
   lets the agent's own deep-research capability produce the research JSON,
   then validates every file fail-closed. Chain it between `daily-prepare`
   and `daily-finalize`; see README "Research producers".
3. **Manual** — any AI chat following the README manual path. The run simply
   stalls at `awaiting_research`, which is safe but not unattended.
4. **Codex Automation** (legacy) — the former `polymarket` Automation drove
   `daily-run` from the cloud on a 6-hour cadence and produced the research
   JSON itself. Retained here for history; not the current deployment.

Order submission has exactly two gated paths, selected by `[trading] mode`
in `config.toml` (engine default `manual`):

1. **Manual mode** — a human must explicitly run the execution command with
   `--approve` (for example `python trader.py daily-execute --run RUN_ID
   --approve`, or `python trader.py execute --strategy STRATEGY_ID
   --approve`) against the exact approval snapshot. Without `--approve` the
   command exits with code `2`.
2. **Auto mode** — automation may submit **only** through the dedicated
   `python trader.py daily-auto-execute --workflow WORKFLOW_ID --market
   MARKET_ID --json` path, and only after the exact approval-ready snapshot
   exists and every automatic gate (geoblock, stale market data, allowance,
   balance, risk caps, idempotency, live strategy/schema, minimum size,
   tick size) has passed. There is no manual `--approve` in this path; auto
   mode removes only the manual approval step, never any other gate.

The current deployment runs `mode = "auto"` with `paper_trading = true`
and `[auto_trading] enabled = true` — the paper auto pilot (see "Enabling
auto execution" below). The read-only wrappers and scheduled research
phases in this document never flip the mode and never submit anything.

## Prerequisites before enabling any schedule

Before registering a scheduled task, make sure these are already working by
hand:

- `python trader.py health` returns `ok` or `warn` (not `degraded`).
- `python trader.py notify` is configured (Telegram or webhook) so you can
  actually see what the unattended run did.
- `python trader.py sync`, `settle`, and `report` have been run manually at
  least once and the SQLite state matches Polymarket.
- `preflight-live` passes. A mixed wallet is supported by token-level cash
  reconciliation, but a platform-direct trade in the same condition/outcome is
  intentionally reported as ambiguous.

## Engine-level read-only wrappers

Two equivalent wrappers run the safe read-only cycle in one shot:

```
health -> db-backup -> daily-run --read-only -> sync -> settle -> reconcile -> notify
```

Both abort before `sync`/`settle` if health is degraded, back up the database
first, and never submit, cancel, or approve orders. On the current production
path these are invoked by the OpenClaw cron prompts (or manually); they are
not themselves the scheduler.

### Linux (Bash, current default)

```bash
bash scripts/daily-cycle.sh
# or with a venv:
source .venv/bin/activate && bash scripts/daily-cycle.sh
```

### Windows (PowerShell, legacy)

```powershell
pwsh scripts/daily-cycle.ps1
```

## Fixed T-2 dispatcher (required companion)

Every scan persists future T-2 directives as durable SQLite work; a **fixed
recurring dispatcher job** (every 15 minutes) claims and runs due T-2 work
via `python trader.py t2-dispatch --now --json`. The dispatcher job spec is
defined in [automation.md](automation.md) and must be registered once by the
operator at the OpenClaw gateway. No session ever creates per-match one-shot
cron tasks; scheduling authority lives in the database.

Notes:

- Ensure the venv is activated or the `python` on PATH is Python 3.12+.
- Wallet environment variables (`POLYMARKET_*`) must be available, e.g. via
  `.env.local` in the project directory.
- Keep `[trading] mode = "manual"` unless you deliberately enable the
  auto-mode pilot (see "Enabling auto execution" below). In manual mode the
  schedule only observes and records; in auto mode, submission still goes
  only through the dedicated `daily-auto-execute` path.

## Repo-side reference: OpenClaw cron manifest and prompts

The checked-in reference copies for the deployed OpenClaw cron jobs are:

- `openclaw/cron/cron-manifest.yaml` — the secret-free job manifest (base
  scan, T-2 dispatcher, recovery dispatcher, daily review, plus the retired
  one-shot T-2 templates kept as historical disaster-recovery reference);
- `openclaw/prompts/*.md` — the checked-in prompt for each job (for example
  `scan-6h.md` for the base scan).

These mirror the intended gateway configuration, but **the deployed gateway
runtime is authoritative**: job registration/update/pause/resume happens at
the OpenClaw gateway as an operator-side deployment step, and the prompts
themselves state that the live cron message at the gateway is the runtime
source of truth. Do not assume a schedule is active merely because it
appears in this repository, and do not assume the gateway matches the
manifest without checking.

An early illustrative form of the base-scan cron job (kept for context; the
checked-in prompts above are the maintained copies, and the 6-hour schedule
shown here is the historical form, not the current 08:00/20:00 runtime):

```text
# OpenClaw cron job (isolated agentTurn)
Schedule: every 6 hours (00:00, 06:00, 12:00, 18:00 Asia/Shanghai)
Prompt: "Run the Polymarket daily cycle: cd to ~/Documents/auto-polymarket-trader,
  activate .venv, run 'python trader.py health'. If healthy, run
  'python trader.py daily-run --source automation --read-only --hours 48 --json'.
  Complete research for any awaiting candidates using web_search and web_fetch.
  Run sync, settle, reconcile. Report actionable changes only."
```

This integrates the scheduler, researcher, and engine into one OpenClaw
workflow without needing the legacy Codex desktop or Windows Task Scheduler.
Match-specific T-2 work is **not** scheduled from this prompt: durable T-2
rows in SQLite are consumed by the fixed dispatcher job (see
[automation.md](automation.md)).

### Base scan bounded batches + durable checkpoint/resume (issue #54)

One scan occurrence never carries the whole manifest's research: it completes
only the bounded unfinished batch surfaced machine-readably as `scan_batch` in
the `daily-run --source automation --json` output (at most
`SCAN_RESEARCH_BATCH_LIMIT = 8` candidates, deterministic priority order),
checkpoints each candidate via its written research file, and reports the
progress (completed / remaining / blocker). The next occurrence resumes from
the durable remaining set — never from scratch. Timeouts leave a durable
`base_scan_batch_progress` audit trail, and the read-only
`python trader.py scan-progress --json` command projects the same state for
post-mortems. Full policy and payload contract:
[automation.md "Base scan bounded batches"](automation.md#base-scan-bounded-batches--durable-checkpointresume-issue-54).

Cadence + deadline policy (issue #54 R2, review 4943983201; updated for the
2026-08-20 cadence restoration per PR #73 R1 review 4981962875): the
**deployed runtime cadence** is a base occurrence **every 12 hours at
Beijing 08:00/20:00** (`0 8,20 * * *` Asia/Shanghai, restored 2026-08-20
and synchronized bidirectionally with the live gateway job; the repo
reference copies — `openclaw/cron/cron-manifest.yaml` and
`openclaw/prompts/scan-6h.md` — record the same expression).

**Known runtime-vs-engine drift (explicitly tracked, not hidden):** the
engine still models a 6-hour grid — `BASE_SCAN_SLOT_INTERVAL =
timedelta(hours=6)` in `trader/daily.py`, `BASE_AUTOMATION_RRULE` in
`trader/automation.py`, and the cadence/deadline-tier/batch-drain contract
in [automation.md](automation.md) (8 candidates per 6h slot, the
t₀ → t₀+6h → t₀+12h convergence, and its statement that the 12h schedule
is "retired" predate the 2026-08-20 restoration) all assume the
00/06/12/18 grid. On the 12-hour runtime, the deadline tiers and drain
guarantees those constants compute no longer match what is actually
deployed. This document therefore makes **no claim that exactly one
cadence contract currently exists**; the drift is tracked in
[#75](https://github.com/longerian/auto-polymarket-trader/issues/75),
and reconciling engine and runtime (either moving the engine slot model
to 12h or restoring a 6h deployment)
belongs to a separate follow-up tracking issue — this docs cleanup
intentionally changes neither code nor cron deployment.

Batch ordering itself is deadline-aware and unchanged: a candidate whose
usable cutoff (`kickoff − 60s`) falls before the NEXT scheduled occurrence
is served ahead of stronger-leadership later-kickoff siblings, so an
initially serviceable candidate never expires solely because it sat behind
the bounded research backlog. The queue drains at 8 candidates per engine
slot; the only residual limit is more than 8 candidates whose cutoffs all
fall inside one final slot — a throughput bound, not a ranking starvation
(documented in [automation.md](automation.md), on the engine's 6h model).
Deadline pressure is never solved by raising the 600/900s occurrence
timeout or by dynamic T-2 cron/one-shots. Gateway-level failure alerting
uses the cron jobs' native `failureAlert` block referenced in the repo
manifest — no separate alerting system.

## Enabling auto execution (do this last)

Only after the schedule has run cleanly for several cycles and `notify` is
proven to reach you:

1. Connect research to an unattended source (the OpenClaw research adapter
   above — current default — or the Kimi CLI research wrapper; the legacy
   Codex Automation unpause path is retained only for history).
2. Set `[trading] mode = "auto"` in `config.toml`. Auto mode only skips the
   manual `--approve`; every price, size, fee, geo, and risk gate still
   applies and fail-closes.
3. Watch the first few auto cycles closely via `notify` and `health`.

Short-term winning streaks must never raise limits automatically; risk caps
stay fixed until a real sample (30+ settlements) justifies a change.

## Workflow lifecycle closure (`lifecycle-reconcile`, issue #57)

Non-terminal `workflow_runs` previously only ever grew: historical
`waiting/t24_finalized` rows, approvals whose matches already kicked off,
and credential-era `blocked` rows stayed in every live view forever.
Lifecycle reconciliation is the single deterministic closure path over
that population, driven entirely by stored workflow/manifest/stage
evidence:

* **Pre-trade expiry** — an `active`/`waiting` workflow at any pre-trade
  stage whose manifest candidates are **all** past their real usable
  windows (kickoff − 60 s, the same boundary as issue #53
  kickoff-relative terminality and the issue #55 durable scheduler
  cutoff) transitions to `completed` with the machine-readable terminal
  reason `workflow_expired_all_candidates_terminal`, or
  `approval_expired_no_trade` at the trade-approval gate, after which
  `resume`/`status` no longer advertise `approve_trade`.
* **Retirement TTL** — a `blocked`/`failed` workflow untouched for
  **7 days** (`WORKFLOW_RETIREMENT_TTL`) is retired to `completed` with
  reason `workflow_retired_abandoned_ttl`. Every scheduler-driven retry
  refreshes `updated_at`, so a row this old is deterministically
  abandoned (the credential-era `MissingCredentials` rows are the
  canonical case). Retirement never deletes anything: rows, stage
  attempts, diagnostics events, `last_error`, and the failure counter
  are preserved as history, and retired workflows disappear from
  active/latest selectors and health-facing live views.
* **Fail closed** — a workflow with evidence of remote order state
  (stage `executing`/`monitoring`, or any `execution_approvals` row: an
  unconsumed approval may be mid-submission, a consumed one owns a
  live remote order) is **never** auto-terminalized. It is reported as
  skipped for explicit reconciliation; lifecycle GC is not a shortcut
  around remote-order reconciliation.

### Automatic integration: the background occurrence owns reconcile

There is no separate lifecycle cron. The **base/background occurrence**
(`DailyOperationsService.resume(background=True)` — the entry point for
all base scan occurrences (currently the 08:00/20:00 cadence) and for T-2
dispatcher candidate-scoped
occurrences) runs **one bounded lifecycle reconcile pass before it
selects or reuses any live workflow**. Eligible historical zombies
therefore leave the active/latest selectors by themselves; the pass is
fail-closed by construction (open usable windows, `executing`/
`monitoring` stages, and `execution_approvals` evidence are never
touched), so it cannot interfere with a candidate that is currently
being processed. The `lifecycle-reconcile` CLI command remains for
historical inspection and manual dry-run/apply of the same proposals.

R3 refinements (review 4943797761) close two gaps in that contract:

* **Reconcile before base selection** — a base occurrence invoked
  WITHOUT an explicit workflow id (`daily-run --source automation` with
  no `--workflow`) reconciles BEFORE the reusable base workflow is
  selected (`DailyOperationsService.select_base_occurrence_workflow`).
  One scheduled occurrence therefore both terminalizes an eligible
  stale zombie AND continues on the correct fresh/live workflow (or
  creates a new one); a zombie can never consume the whole base scan
  occurrence by being selected and then merely returned as just-completed
  history. Occurrences WITH an explicit workflow id (the candidate-
  scoped T-2 dispatcher) keep the in-`resume` pass unchanged.
* **Atomic closure audit** — the guarded terminal `UPDATE` and its
  `workflow_lifecycle_closed` audit event (the only machine-readable
  terminal reason; there is deliberately no `ARCHIVED`/reason column)
  commit in the SAME `BEGIN IMMEDIATE` transaction. An audit write
  failure rolls the terminal state back with it, so a workflow is
  never left `COMPLETED` without its closure reason. Per-candidate
  `expired_no_trade` enrichment and workflow-scoped diagnostic
  resolution remain idempotent post-commit follow-up work.

Two related R2 behaviors keep the reconcile honest at the edges:

* **Candidate-scoped expiry** — `status`/`resume` accept the wall clock
  (`now`). A candidate whose own usable window (kickoff − 60 s) has
  closed gets a terminal `expired_no_trade` view instead of
  `approve_trade` (candidate-scoped advertising stops at the candidate's
  own cutoff), while later-kickoff siblings keep advertising. The check
  gates only the approval advertisement; WAITING-lineage transitions
  (new T-24 revision reopen, missing-research fallback) are unchanged.
* **Atomic apply** — proposals are applied through a compare-and-set:
  under one `BEGIN IMMEDIATE` write transaction the workflow row and its
  `execution_approvals` evidence are re-read immediately before the
  terminal `UPDATE`; the observed status/stage/`updated_at` must still
  match the proposal and no execution evidence may have appeared. Any
  mismatch fails closed as a reported skip (`lifecycle_proposal_superseded`)
  and mutates nothing.

Run it as a maintenance command (dry-run lists every proposal —
workflow id, proposed terminal reason, and the evidence that justifies
it — without mutating anything; `--apply` performs exactly those
transitions and is idempotent):

```bash
.venv/bin/python trader.py lifecycle-reconcile --dry-run
.venv/bin/python trader.py lifecycle-reconcile --apply
```

When a workflow is terminalized, its workflow-scoped open diagnostics
are resolved with the terminal reason — the workflow can no longer act,
so their recommendations are provably obsolete. Market- or global-scoped
diagnostics are never touched by this path (general stale-health policy
is issue #56).

## Legacy: registering a Windows Scheduled Task (Codex era)

> Historical reference for the retired Windows + Codex deployment. The
current production scheduler is the OpenClaw gateway runtime (see "Three
kinds of scheduling state" above); do not set up a new production schedule
from this section without a deliberate reason.

This runs the wrapper every six hours at Beijing time 00:00, 06:00, 12:00,
18:00 (the task scheduler uses local time; set the machine timezone to
Beijing or adjust the times). Replace the paths with your real checkout and
Python locations.

```powershell
$action  = New-ScheduledTaskAction `
            -Execute "pwsh.exe" `
            -Argument "-NoProfile -File C:\Users\Administrator\Documents\auto-polymarket-trader\scripts\daily-cycle.ps1" `
            -WorkingDirectory "C:\Users\Administrator\Documents\auto-polymarket-trader"
$trigger = New-ScheduledTaskTrigger -Daily -At "00:00"
$repetition = New-TimeSpan -Hours 6
$duration   = New-TimeSpan -Hours 24
$trigger.Repetition = (New-ScheduledTaskTrigger -Once -At "00:00" `
            -RepetitionInterval $repetition -RepetitionDuration $duration).Repetition
$principal = New-ScheduledTaskPrincipal -UserId "Administrator" -LogonType S4U
Register-ScheduledTask -TaskName "PolymarketDailyCycle" `
            -Action $action -Trigger $trigger -Principal $principal
```

Notes:

- `LogonType S4U` runs whether or not you are logged in. Wallet environment
  variables (`POLYMARKET_*`) must be available to that user context, e.g. set
  as machine/user environment variables rather than only in a shell profile.
- `.env.local` is loaded by the trader; confirm the scheduled user can read it.
- Keep `[trading] mode = "manual"`. The schedule only observes and records.

## Legacy: registering a system crontab entry

> Historical/alternate reference. Production scheduling is OpenClaw cron
> (gateway runtime); the crontab below predates that and is kept for
> deployments without OpenClaw.

This runs the wrapper every six hours at Beijing time 00:00, 06:00, 12:00,
18:00. Edit the crontab with `crontab -e` (set the machine timezone to
Asia/Shanghai or adjust the times):

```bash
# Polymarket daily cycle — every 6 hours at 00/06/12/18 Beijing time
0 0,6,12,18 * * * cd /home/$USER/Documents/auto-polymarket-trader && bash scripts/daily-cycle.sh >> logs/daily-cycle.log 2>&1
```

For OpenClaw-managed scheduling, use an OpenClaw cron job instead of system
crontab — see the repo-side reference section below.

