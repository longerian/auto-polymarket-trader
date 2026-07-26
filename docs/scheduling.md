# Unattended Scheduling

How to run the trader without an operator at the keyboard, and the safety
gates that must be in place before you do.

## What "unattended" can and cannot do

The `daily-run` state machine orchestrates the deterministic steps (scan,
calculate, preflight) but **pauses whenever it needs research** and **pauses
before submitting any order**. Three things can fill the research pause:

1. **Codex** — the active `polymarket` Automation drives
   `daily-run` from the cloud on a 6-hour cadence and produces the research
   JSON itself.
2. **Kimi CLI** — `python scripts/kimi_research.py --run <RUN_ID>` invokes
   Kimi CLI headless (add `--agent-arg=--yolo` for unattended file writes),
   lets the agent's own deep-research capability produce the research JSON,
   then validates every file fail-closed. Chain it between `daily-prepare`
   and `daily-finalize`; see README "Research without Codex".
3. **Manual** — any AI chat following the README manual path. The run simply
   stalls at `awaiting_research`, which is safe but not unattended.

Order submission is always gated by `execution.mode` in `config.toml`
(default `manual`) plus a manual `--approve`. The wrapper below never flips
that and never approves.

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

## The wrapper

`scripts/daily-cycle.ps1` runs the safe read-only cycle in one shot:

```
health -> db-backup -> daily-run --read-only -> sync -> settle -> reconcile -> notify
```

It aborts before `sync`/`settle` if health is degraded, backs up the database
first, and never submits, cancels, or approves orders. Run it manually to
verify:

```powershell
pwsh scripts/daily-cycle.ps1
```

## Registering a Windows Scheduled Task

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
- Keep `execution.mode = "manual"`. The schedule only observes and records.

## Enabling auto execution (do this last)

Only after the schedule has run cleanly for several cycles and `notify` is
proven to reach you:

1. Connect research to an unattended source (Codex Automation unpause, or
   the Kimi CLI research wrapper above).
2. Set `execution.mode = "auto"` in `config.toml`. Auto mode only skips the
   manual `--approve`; every price, size, fee, geo, and risk gate still
   applies and fail-closes.
3. Watch the first few auto cycles closely via `notify` and `health`.

Short-term winning streaks must never raise limits automatically; risk caps
stay fixed until a real sample (30+ settlements) justifies a change.
