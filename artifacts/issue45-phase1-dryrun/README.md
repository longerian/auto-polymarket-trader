# Issue #45 Phase 1 — production DB read-only dry-run artifact (R1 re-review)

Sanitized, machine-readable output of `scripts/detect_issue28_duplicates.py`
run against the real production database in **strictly read-only** mode
(`mode=ro` + `PRAGMA query_only=ON`; pure SELECT + read-only text scans of
the evidence roots). No production data was written at any point.

## Provenance

| field | value |
|---|---|
| detector code | commit `dd8012f` on `agent/i45-readonly-detector` (parent `fe691be`, R1 review head) |
| report_version | 2 |
| run date (UTC) | 2026-08-20 |
| database | `data/trader.db` (path reduced to file name inside the report) |
| DB SHA-256 (before == after) | `e6be129beeb2f956b5e24c8f309bfd38085c3661abfeffbdb58b240b146b6c80` |
| evidence scan | complete = true (all configured roots scanned or legitimately absent) |
| sanitization | credential-shaped strings redacted, DB path reduced to file name |

Reproduce (from the repo root, against your own DB copy):

```bash
python scripts/detect_issue28_duplicates.py \
  --db data/trader.db \
  --json  artifacts/issue45-phase1-dryrun/trader.db.report.json \
  --markdown artifacts/issue45-phase1-dryrun/trader.db.report.md
```

## Files

- `trader.db.report.json` — full machine-readable report: summary, evidence
  reference scan, all 38 multi-row cohorts with lineage
  (`distinct_daily_runs`, `candidate_keys`, `attempt_fingerprints`),
  uniformity, survivor + reason, per-row actions/reasons/evidence refs, plus
  complete per-row listings for `strategy_results` and `research_runs`
  (every row id and its proposed action).
- `trader.db.report.md` — rendered human-readable summary (tables only;
  the JSON is authoritative).

## Headline numbers (vs. the R1-reviewed dry run at `fe691be`)

| table | total | preserve | delete-safe | requires-human-review |
|---|---|---|---|---|
| `strategies` | 216 | 188 (**94**) | **13** (113) | 15 (9) |
| `strategy_results` | 165 | 146 (**65**) | **10** (91) | 9 (9) |
| `research_runs` | 212 | 184 (**90**) | **13** (113) | 15 (9) |

(bold = new, parentheses = previous run at `fe691be`)

Cohort classification: 38 multi-row cohorts — 35 `issue28-pattern`
(single daily-run attempt lineage, uniform material decision), 3
`review-cross-run-lineage` (markets `3130226`, `3130301`, `3176864` span
daily runs `20260807T034207Z` + `20260808T045913Z` → fail closed),
0 `review-mixed-identity`, 0 `review-lineage-unproven`,
0 `review-non-t24-phase`. 126 duplicate-cohort rows are additionally
preserved because durable evidence (audit payload tables, eval traces,
workflow stage outputs) binds their ids.

The exact proposed deletion set is the set of rows with
`"proposed_action": "delete-safe"` in the JSON (13 strategies + their 10
settled result rows + 13 research runs), all inside single-run T24
fingerprint-churn cohorts with no durable execution or evidence reference.
