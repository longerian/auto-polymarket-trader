# Missing Signals Register — Versioned Schema Contract

- **Schema version:** 2 (2026-08-21, PR #74 R2)
- **Authority:** this repo-side contract file is the single source of truth
  for the register's column layout and fail-closed rules. The live
  workspace-authority register
  (`~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md`)
  follows this schema; the repo-side rsync copy under
  `memory/patterns/missing-signals.md` may lag and is never edited directly.
- Regression tests (`tests/test_hindsight_gap_contracts.py`) pin the header
  line below verbatim, so the schema cannot drift silently even on machines
  without the OpenClaw workspace.

## Canonical header (v2)

```
| first_seen_at | last_seen_at | occurrence_count | 日期 | 联赛/场景 | missing_signal | pre_match_source_url | published_at | decision_cutoff_at | 赛后证据源 | 分类 |
```

## Columns

| Column | Meaning |
|---|---|
| `first_seen_at` / `last_seen_at` | First / most recent recurrence date of the scenario |
| `occurrence_count` | Recurrence counter; `>= 2` suggests AUTO_TUNING_RULES promotion (still via shadow/eval/human approval) |
| `日期` | Date of the entry |
| `联赛/场景` | League or scenario key used for must-check matching |
| `missing_signal` | The pre-match signal that was publicly available but missed |
| `pre_match_source_url` | URL proving pre-decision publication (required for must-check) |
| `published_at` | Publication timestamp of that source |
| `decision_cutoff_at` | Generated/frozen timestamp of the research artifact the decision actually used (T-2 overrides T-24). **The anti-hindsight boundary.** |
| `赛后证据源` | Post-match evidence source (analysis, presser, report) |
| `分类` | `未查` / `被淹没` / `源质量` / `观察` |

## Fail-closed rules (schema-level invariants)

1. Must-check (`未查`) entries require `pre_match_source_url` present and
   `published_at <= decision_cutoff_at`.
2. `decision_cutoff_at` is the decision-time artifact timestamp — **not
   kickoff**. Signals published after the decision cutoff but before kickoff
   are post-match observations only.
3. Missing or unobtainable `decision_cutoff_at` fails the whole entry closed
   to `观察`. The boundary is **not kickoff** — kickoff is never the rule.
4. Recurrence updates `last_seen_at` + increments `occurrence_count`; never
   duplicates a row for the same scenario.

## Changelog

- v2 (2026-08-21): add `decision_cutoff_at` column; anti-hindsight boundary
  redefined from kickoff to decision cutoff (PR #74 R2 review).
- v1 (2026-08-20): initial register seeded from dual-judge adjudication.
