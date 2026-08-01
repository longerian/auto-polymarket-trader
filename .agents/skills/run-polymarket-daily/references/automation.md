# Automation contract

Use automation only for remote reads, evidence-backed web research, deterministic
preflight, and local project writes. Never approve or perform a remote mutation.

## Six-hour base task

Schedule the recurring base task at `00:00, 06:00, 12:00, 18:00` in
`Asia/Shanghai` using:

```text
RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0
```

Use this exact base prompt:

```text
Use $run-polymarket-daily to resume or create today's workflow in automation read-only mode. Scan the next 48 hours, complete due T-24/T-2 research and read-only preflight, update local SQLite/reports/diagnostics, and report only actionable changes. Never submit, cancel, replace, close, or reprice a real order. If approval is required, display the exact snapshot and wait for the user in an interactive task.
```

Run the deterministic entry as:

```text
python trader.py daily-run --source automation --read-only --hours 48 --json
```

Treat `remote_writes_allowed: false` as mandatory. An unchanged healthy run may
update its local heartbeat without generating a noisy finding.

Keep the production recurring task **PAUSED** while this feature branch is not
integrated into the primary checkout. A development dry run may be triggered
manually against the feature worktree, but it must remain read-only. After
integration, bind the recurring task to the primary checkout and resume it from
Codex Scheduled tasks so its SQLite and run artifacts are the same ones used by
interactive operation.

## Match-specific T-2 one-shot

Schedule exactly one current-lineage one-shot at kickoff minus two hours. Convert
the timezone-aware kickoff to UTC before subtracting two hours. Use this exact
prompt template, replacing only the two braced identifiers:

```text
Invoke $run-polymarket-daily for workflow {workflow_id} and market {market_id} in background-read-only mode. Remote reads and local project writes are permitted. Never perform any remote write: do not submit, cancel, replace, close, or reprice an order.
```

Run or resume the named workflow, refresh only the named candidate, perform its
T-2 research and read-only preflight, and record the result. Do not approve a
trade. If scheduling or execution fails or is missed, record
`t2_recheck_missing`; execution stays blocked until a successful current T-2
recheck is recorded.

Use this exact deterministic command for the T-2 occurrence:

```text
python trader.py daily-run --workflow <workflow-id> --market <market-id> --source automation --read-only --hours 48 --json
```

Replace both identifiers with the directive's named workflow and market. Never
use an unnamed workflow or omit the market scope for a T-2 directive; either
could refresh the wrong lineage or leave the workflow waiting without running
the match-specific recheck.

## Runtime boundary

Bind production automation to the primary project checkout so interactive and
scheduled runs share SQLite, run artifacts, and environment configuration. Keep
the computer powered on, Codex desktop running, and the project available. Do
not create the Scheduled task merely by reading this reference; task creation is
a separate explicit setup step.

Each occurrence appears in the Codex Scheduled inbox. Report actionable changes,
approval requests, blockers, missing T-2 checks, or repeated failures there;
healthy unchanged cycles should be quiet apart from their local heartbeat. Pause
or resume the recurring task through Codex Scheduled tasks. Pausing the base task
does not authorize any pending one-shot or trade, and resuming it never converts
ordinary conversation into trade approval.

Generated dry-run scheduling artifacts belong under `automation-runs/` (or
`.codex/automation-runs/`) and are local-only. Archive and remove fake one-shot
artifacts after testing; the checked-in `.agents/skills/run-polymarket-daily/`
skill remains version controlled.
