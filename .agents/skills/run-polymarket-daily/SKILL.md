---
name: run-polymarket-daily
description: Use when operating or maintaining this repository's Polymarket 90-minute football Agent workflow: scanning or researching matches, comparing strategies, checking holdings or performance, resuming a daily run, handling diagnostics, running preflight or synchronization, operating the bounded automatic T-2 pilot, opening the local read-only dashboard, explicitly approving the exact displayed strategy, or changing this project's OpenClaw prompts, skills, cron/orchestration, or eval behavior.
---

# Run Polymarket Daily

Operate this repository through its audited workflow. Treat Python/SQLite as the
only source of deterministic prices, sizes, costs, risk, workflow state, and
performance numbers. Use Codex web access only for evidence-backed research and
cite every source used in the conversational conclusion.

## Route the operation

1. Read [references/safety-rules.md](references/safety-rules.md) before any
   operation that could approach execution.
2. Run repository commands from the project root and prefer `--json`. Inspect
   current state with `python trader.py daily-status --json`; create or resume an
   interactive workflow with `python trader.py daily-run --source interactive
   --hours 48 --json`.
3. Follow only the returned `required_action`, `artifact_paths`, `blockers`, and
   `automation_directives`. Never infer missing fields or recompute values in
   prose. Stop on every blocker.
4. Present the workflow id, stage, required action, artifacts, freshness, and
   blockers. Use only the configured active strategy key. Never fall back to
   the inactive legacy coverage strategy or another risk mode.
5. For “打开运营面板” or an equivalent request, read the dashboard procedure in
   [references/workflow.md](references/workflow.md), follow its bounded
   health-check/start policy, and open it for the user. Never ask the user to type
   the server command.

Load only the reference needed for the current action:

- Read [references/workflow.md](references/workflow.md) to route commands,
  resume state, synchronize account/order/fill/settlement data, run diagnostics,
  report performance, or open the read-only dashboard.
- Read [references/research-schema.md](references/research-schema.md) before
  writing a T-24 or T-2 artifact.
- Read [references/safety-rules.md](references/safety-rules.md) before read-only
  preflight, the bounded automatic T-2 command, or an exact displayed-snapshot
  approval.
- Read [references/automation.md](references/automation.md) for a twelve-hour base
  run or a match-specific T-2 directive.
- Read [references/evals.md](references/evals.md) when running the Polymarket
  daily review, diagnosing a production anomaly, or changing this repository's
  OpenClaw prompt/skill/cron/orchestration/eval behavior. This eval policy is
  project-scoped and must not be applied to unrelated OpenClaw workspace tasks.

For research/report-only requests, keep trading disabled and finish after local
artifacts and an evidence-backed summary. An auto-enabled T-2 task may use only
the exact `daily-auto-execute` command emitted in its directive; never infer or
broaden that authority. For unresolved health or recovery findings, run `python
trader.py diagnostics --open-only --json`, explain the evidence and
recommendation, and leave remote state unchanged.
