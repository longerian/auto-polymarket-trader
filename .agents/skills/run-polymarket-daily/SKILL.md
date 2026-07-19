---
name: run-polymarket-daily
description: Run, resume, diagnose, report, run read-only preflight, synchronize account/orders/fills/settlements, research or report with trading disabled, or explicitly approve this repository's Polymarket 90-minute football workflow. Use when the user asks to scan matches, research a match, compare conservative/balanced/aggressive strategies, check holdings or performance, continue an interrupted daily run, open the dashboard, handle a diagnostic, or approve the exact displayed strategy.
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
   blockers. Keep conservative, balanced, and aggressive comparisons distinct;
   never fall back automatically to a riskier mode.

Load only the reference needed for the current action:

- Read [references/workflow.md](references/workflow.md) to route commands,
  resume state, synchronize account/order/fill/settlement data, run diagnostics,
  report performance, or open the read-only dashboard.
- Read [references/research-schema.md](references/research-schema.md) before
  writing a T-24 or T-2 artifact.
- Read [references/safety-rules.md](references/safety-rules.md) before read-only
  preflight or an exact displayed-snapshot approval.
- Read [references/automation.md](references/automation.md) for a six-hour base
  run or a match-specific T-2 directive.

For research/report-only requests, keep trading disabled and finish after local
artifacts and an evidence-backed summary. For unresolved health or recovery
findings, run `python trader.py diagnostics --open-only --json`, explain the
evidence and recommendation, and leave remote state unchanged.
