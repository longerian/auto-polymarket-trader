---
name: run-polymarket-daily
description: Run, resume, diagnose, report, or explicitly approve this repository's Polymarket 90-minute football workflow. Use when the user asks to scan matches, research a match, compare conservative/balanced/aggressive strategies, check holdings or performance, continue an interrupted daily run, open the dashboard, handle a diagnostic, or approve the exact displayed strategy.
---

# Run Polymarket Daily

Operate this repository through its audited workflow. Treat Python/SQLite as the
only source of deterministic prices, sizes, costs, risk, workflow state, and
performance numbers. Use Codex web access only for evidence-backed research and
cite every source used in the conversational conclusion.

## Start safely

1. Read [references/safety-rules.md](references/safety-rules.md) before every
   operation that could approach live execution.
2. Run repository commands from the project root and prefer their `--json`
   output. Never infer missing fields or calculate replacement numbers in prose.
3. Run `python trader.py daily-status --json` to inspect an existing workflow.
   Run `python trader.py daily-run --source interactive --hours 48 --json` to
   create or resume today's interactive workflow.
4. Follow `required_action`, `artifact_paths`, `blockers`, and
   `automation_directives` from the returned JSON. Stop on any blocker.
5. Present a concise result with the workflow id, stage, required action,
   artifacts, freshness, and blockers. Keep conservative, balanced, and
   aggressive comparisons distinct; never fall back automatically to a riskier
   mode.

Read [references/workflow.md](references/workflow.md) for command and state
routing. Read [references/research-schema.md](references/research-schema.md)
before writing T-24 or T-2 research. Read
[references/automation.md](references/automation.md) for the six-hour base task
or a match-specific T-2 task.

## Research matches

Use web research to verify current injuries, suspensions, likely or confirmed
lineups, schedule and travel, weather, tactical context, and credible late news.
Prefer primary team, competition, and official sources, then reliable reporting.
Use distinct sources where practical. Record contrary evidence as seriously as
supporting evidence. Do not invent probabilities: this workflow trusts market
prices and uses research to rank the three 90-minute outcomes and decide whether
to veto a trade.

Write only the strict artifact requested in `artifact_paths`, validate it, then
resume the same workflow with `python trader.py daily-run --workflow
<workflow-id> --source interactive --hours 48 --json`.

## Diagnose and report

Run `python trader.py diagnostics --open-only --json` for unresolved recovery or
health findings. Explain the evidence and recommended action without repairing
or mutating remote state. Use the workflow's report artifacts for holdings and
performance; keep actual cash P&L separate from non-cash decision evaluation.

When asked to open the dashboard, use the repository's read-only localhost
dashboard entry once available, bind it only to `127.0.0.1`, and never expose a
mutation control or authenticated gateway.

## Approve exactly one snapshot

Treat ordinary confirmations such as “continue”, “okay”, or “confirmed” only as
requests to continue read-only work. For a trade request, retrieve the current
`daily-status --json`, show the complete approval snapshot and fingerprint, and
require one exact approval phrase from the safety reference. Invoke
`daily-approve` only for the same workflow, strategy, and fingerprint. If fresh
preflight changes anything, show the new snapshot and require a new approval.

## Run automation read-only

Run the base path only as `python trader.py daily-run --source automation
--read-only --hours 48 --json`. Follow every automation directive as
background-read-only. Remote reads and local project writes are permitted;
remote mutations are never permitted. Surface a finding for a recommendation,
approval request, blocker, missing T-2 check, mismatch, or repeated failure.
