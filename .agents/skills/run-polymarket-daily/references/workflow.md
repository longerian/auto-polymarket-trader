# Workflow routing

## Use the stable JSON entry points

Run commands from the repository root. Prefer JSON because the operations
envelope is the stable interface.

On Windows, explicitly read research and workflow artifacts as UTF-8 instead of
using the current ANSI code page:

```powershell
Get-Content -Raw -Encoding UTF8 <artifact-path>
$env:PYTHONUTF8='1'
```

Keep Python UTF-8 mode enabled when validating a file containing the Chinese
approval phrase. Do not alter or transliterate that phrase after reading it.

## Open the read-only operations dashboard

When the user says “打开运营面板” or asks to open the operations dashboard:

1. Health-check `http://127.0.0.1:8765/api/meta` with a 2-second timeout.
2. If it is unavailable, start `python trader.py dashboard --host 127.0.0.1
   --port 8765` from the repository root with PowerShell `Start-Process` and
   `-WindowStyle Hidden -PassThru`; retain the child process handle and do not
   attach a visible terminal.
3. Poll the same health endpoint every 500 milliseconds for at most 20 attempts
   and 10 seconds overall. Limit each request to the remaining deadline and stop
   early if the child process exits when that state is observable.
4. On success, continue. On child exit or deadline expiry, report only a
   sanitized local startup failure and stop; do not retry indefinitely. Do not
   load wallet credentials or substitute a non-loopback host.
5. Navigate the in-app browser to `http://127.0.0.1:8765/`.
6. Report the `generated_at` data timestamp and `freshness` returned by
   `/api/meta`. Never present unavailable or stale data as current.

Never ask the user to type the dashboard command. The dashboard is GET-only and
must never submit, cancel, replace, close, or reprice a real order. It must not
provide a trade-approval or mutation control.

```text
python trader.py daily-run --source interactive --hours 48 --json
python trader.py daily-run --workflow <workflow-id> --source interactive --hours 48 --json
python trader.py daily-status --workflow <workflow-id> --json
python trader.py diagnostics --open-only --json
```

For an unattended research/preflight run, force both automation source and
read-only mode:

```text
python trader.py daily-run --source automation --read-only --hours 48 --json
```

Read these common envelope fields without substituting guessed values:

- `workflow_id`, `stage`, and `status`: durable SQLite workflow state.
- `required_action`: the one next action, such as `research_t24`, `wait_t2`,
  `research_t2`, `approve_trade`, or `none`.
- `artifact_paths`: exact files to read or write.
- `blockers`: fail-closed conditions; do not bypass any item.
- `approval_snapshot` and `fingerprint`: immutable trade-approval boundary.
- `automation_directives`: event-specific scheduling requests.
- `remote_writes_allowed`: outer safety assertion. `daily-run` automation must
  return false. Only a successful, explicitly auto-enabled
  `daily-auto-execute` result may return true together with its remote order id.

## Advance by required action

- For `research_t24`, read the candidate manifest, research brief, and templates;
  write strict T-24 JSON using the research schema, then resume the same workflow.
- For `wait_t2`, report the kickoff and scheduled recheck. Do not fabricate an
  early T-2 result.
- For `research_t2`, refresh evidence for the exact candidate and lineage, write
  only its scoped T-2 JSON, then resume the same workflow in the same turn. An
  automation occurrence must not stop after creating the template; continue to
  `approve_trade`, terminal `no_trade`/`none`, or a blocker.
- For `approve_trade`, show the exact current snapshot and fingerprint. Follow
  the approval procedure in `SKILL.md` and the safety reference.
- For a blocker, run diagnostics, explain the evidence and recommendation, and
  stop. Never switch away from the configured active bounded-loss strategy.
- For `none`, report the final stage and relevant report paths.

Resume completed stages rather than replaying commands manually. Same-input
completed stages are idempotent; changed market, research, account, price, or
preflight inputs create a new attempt and may invalidate approval.

## Present results

Report deterministic values exactly as returned by Python/SQLite. Preserve
Decimal values as strings and timestamps as UTC; show Beijing time only as a
clearly labeled rendering. Distinguish current market data from stale, unknown,
or unavailable data. Keep actual cash P&L separate from decision-evaluation
metrics labeled `not cash P&L`.
