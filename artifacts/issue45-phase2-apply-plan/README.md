# Issue #45 Phase 2 — production DB read-only dry-run + exact apply plan

Sanitized artifacts of `scripts/detect_issue28_duplicates.py` (Phase 2 head,
guarded-`--apply` capability) run against the real production database in
**strictly read-only** mode (`mode=ro` + `PRAGMA query_only=ON`; pure SELECT
+ read-only text scans of the evidence roots). No production data was
written at any point: the DB SHA-256 was `e6be129b…b6c80` before **and
after** the run. The `--apply` path itself was **not** executed against
production — the Phase 2 hard guard refuses `--apply` on any
`data/trader.db` inside a repo checkout, and the artifact below is the
*plan* for a guarded apply against a restored backup copy.

## Provenance

| field | value |
|---|---|
| detector code | `scripts/detect_issue28_duplicates.py` at the head of `agent/i45-phase2-cleanup` (Phase 2, base `8cee962`) |
| dry-run report_version | 3 (unchanged Phase 1 schema) |
| apply-plan report_version | 1 (new Phase 2 schema) |
| run date (UTC) | 2026-08-20 |
| database | `data/trader.db` (path reduced to file name inside the artifacts) |
| DB SHA-256 (before == after) | `e6be129beeb2f956b5e24c8f309bfd38085c3661abfeffbdb58b240b146b6c80` |
| evidence scan | complete = true (all configured roots scanned or legitimately absent) |
| sanitization | credential-shaped strings redacted, DB path reduced to file name |

Reproduce (from the repo root, against your own DB copy):

```bash
python scripts/detect_issue28_duplicates.py \
  --db data/trader.db \
  --json  artifacts/issue45-phase2-apply-plan/trader.db.report.json \
  --markdown artifacts/issue45-phase2-apply-plan/trader.db.report.md \
  --plan artifacts/issue45-phase2-apply-plan/trader.db.apply-plan.json
```

## Files

- `trader.db.report.json` — full machine-readable detection report (schema
  v3, byte-identical schema to the Phase 1 artifact): summary, evidence
  reference scan, all 38 multi-row cohorts with lineage/uniformity/survivor
  analysis, per-row actions/reasons, complete per-row listings for
  `strategy_results` and `research_runs`.
- `trader.db.report.md` — rendered human-readable summary (the JSON is
  authoritative).
- `trader.db.apply-plan.json` — the **exact apply plan** the guarded
  `--apply` would execute on a restored backup of this DB state: the three
  sorted id lists (`strategy_ids`, `result_strategy_ids`, `research_ids`)
  plus plan counts, sanitized for attachment. Read-only artifact.

## Headline numbers (identical to the Phase 1 artifact — DB unchanged)

| table | total | preserve | delete-safe | requires-human-review |
|---|---|---|---|---|
| `strategies` | 216 | 188 | **13** | 15 |
| `strategy_results` | 165 | 146 | **10** | 9 |
| `research_runs` | 212 | 184 | **13** | 15 |

Cohort classification: 38 multi-row cohorts — 35 `issue28-pattern`,
3 `review-cross-run-lineage`, 0 others. 126 duplicate-cohort rows are
additionally preserved because durable evidence (audit payload tables,
eval traces, workflow stage outputs) binds their ids.

## Apply plan key numbers

| plan item | count |
|---|---|
| strategies to delete | **13** |
| strategy_results rows to delete | **10** |
| research_runs to delete | **13** |

The exact ids live in `trader.db.apply-plan.json` (13 `strategy_ids`, 10
`result_strategy_ids` ⊆ `strategy_ids`, 13 `research_ids`; every id is a
single-run T24 fingerprint-churn duplicate with no durable execution or
evidence reference). Executing this plan requires `--apply --backup PATH`
with a verified backup; applying to production `data/trader.db` is
disabled by the hard guard in this phase.
