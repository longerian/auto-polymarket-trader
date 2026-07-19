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

```text
python trader.py daily-run --source interactive --hours 48 --json
python trader.py daily-run --workflow <workflow-id> --source interactive --hours 48 --json
python trader.py daily-status --workflow <workflow-id> --json
python trader.py diagnostics --open-only --json
```

For an unattended run, force both automation source and read-only mode:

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
- `remote_writes_allowed`: outer safety assertion; automation must return false.

## Advance by required action

- For `research_t24`, read the candidate manifest, research brief, and templates;
  write strict T-24 JSON using the research schema, then resume the same workflow.
- For `wait_t2`, report the kickoff and scheduled recheck. Do not fabricate an
  early T-2 result.
- For `research_t2`, refresh evidence for the exact candidate and lineage, write
  only its scoped T-2 JSON, then resume the same workflow.
- For `approve_trade`, show the exact current snapshot and fingerprint. Follow
  the approval procedure in `SKILL.md` and the safety reference.
- For a blocker, run diagnostics, explain the evidence and recommendation, and
  stop. Never switch automatically from conservative to balanced or aggressive.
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
