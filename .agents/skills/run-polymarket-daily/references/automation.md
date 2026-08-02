# Automation contract

The six-hour base task and every research/preflight phase are limited to remote
reads, evidence-backed web research, deterministic preflight, and local project
writes. A future auto-enabled T-2 directive may additionally invoke only the
dedicated deterministic `daily-auto-execute` command described below. No other
scheduled remote mutation is permitted.

## Six-hour base task

Schedule the recurring base task at `00:00, 06:00, 12:00, 18:00` in
`Asia/Shanghai` using:

```text
RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0
```

Use this exact base prompt:

```text
Use $run-polymarket-daily to resume or create today's workflow in automation read-only mode. Scan the next 48 hours, complete due T-24/T-2 research and read-only preflight, update local SQLite/reports/diagnostics, and report only actionable changes. Never submit, cancel, replace, close, or reprice a real order. Materialize every returned future T-2 automation directive as exactly one idempotent local one-shot Scheduled task using the directive's rrule verbatim; never rebuild the schedule or turn it into a recurring task. Complete at most the first three unfinished candidates from the research brief's automation priority batch per occurrence before considering lower-priority candidates. If a legacy brief lacks that batch, rank unfinished candidates by clearer market leadership and then earlier kickoff, and complete at most three. If approval is required, display the exact snapshot and tell the user to reply in that match-specific task.
```

Run the deterministic entry as:

```text
python trader.py daily-run --source automation --read-only --hours 48 --json
```

Treat `remote_writes_allowed: false` as mandatory. An unchanged healthy run may
update its local heartbeat without generating a noisy finding.

The returned T-2 directives are limited to the next 24 hours and include all
active workflow lineages, not only the workflow created by the current scan.
Use a stable task identity derived from workflow id plus market id. Before
creating a task, inspect existing Scheduled tasks and update the matching task
instead of creating a duplicate. A T-2 task must have one-shot semantics and
must be removed or archived after its only run.

Each T-2 directive includes a date-anchored `rrule` using `FREQ=YEARLY`,
`COUNT=1`, and the exact Beijing month, day, hour, minute, and second. Pass this
field verbatim to Scheduled tasks. Never reconstruct a T-2 rule as
`FREQ=DAILY;COUNT=1`; that form can consume the only occurrence one day early.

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

The scheduled task must drive the returned state machine to a terminal read-only
decision. After the first command, if `required_action` is `research_t2`, read
the returned scoped candidate, research brief, and template; complete the
candidate's local-language source ladder; write the exact research JSON; and
rerun the same command. Do not stop merely because preparation created a
template. Continue until the result is `approve_trade`, terminal `no_trade` or
`none`, or a blocker. If the source ladder genuinely cannot be completed, leave
the artifact missing and report that blocker rather than fabricating research.

When a valid approval snapshot is produced, display it in that match-specific
Scheduled run. Tell the user to reply `批准当前策略` in the same task. The scheduled
turn itself remains read-only; only the later explicit user reply is interactive
approval.

Use this exact deterministic command for the T-2 occurrence:

```text
python trader.py daily-run --workflow <workflow-id> --market <market-id> --source automation --read-only --hours 48 --json
```

Replace both identifiers with the directive's named workflow and market. Never
use an unnamed workflow or omit the market scope for a T-2 directive; either
could refresh the wrong lineage or leave the workflow waiting without running
the match-specific recheck.

### Future auto-enabled T-2 variant

Changing configuration never rewrites an existing Scheduled task. A T-2
directive emitted after both `[trading].mode = "auto"` and
`[auto_trading].enabled = true` includes an explicit automatic tail. Its
research and preflight phase still uses the exact read-only command above. Only
after it reaches an exact `approve_trade` snapshot may it run:

```text
python trader.py daily-auto-execute --workflow <workflow-id> --market <market-id> --json
```

Use the directive's exact workflow id and market id; never substitute a latest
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
scheduled runs share SQLite, run artifacts, and environment configuration. Keep
the computer powered on, Codex desktop running, and the project available. Do
not create the Scheduled task merely by reading this reference; task creation is
a separate explicit setup step.

Each occurrence appears in the Codex Scheduled inbox. Report automatic
submissions, actionable changes, manual approval requests, blockers, missing
T-2 checks, or repeated failures there;
healthy unchanged cycles should be quiet apart from their local heartbeat. Pause
or resume the recurring task through Codex Scheduled tasks. Pausing the base task
does not authorize any pending one-shot or trade, and resuming it never converts
ordinary conversation into trade approval.

Generated dry-run scheduling artifacts belong under `automation-runs/` (or
`.codex/automation-runs/`) and are local-only. Archive and remove fake one-shot
artifacts after testing; the checked-in `.agents/skills/run-polymarket-daily/`
skill remains version controlled.
