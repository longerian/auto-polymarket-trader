# Issue #45 Phase 1 — production DB read-only dry-run artifact (R2 re-review)

Sanitized, machine-readable output of `scripts/detect_issue28_duplicates.py`
run against the real production database in **strictly read-only** mode
(`mode=ro` + `PRAGMA query_only=ON`; pure SELECT + read-only text scans of
the evidence roots). No production data was written at any point.

## Provenance

| field | value |
|---|---|
| detector code | commit `960c33d` on `agent/i45-readonly-detector` (parent `c129aa4`, R2 review head) |
| report_version | 3 |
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

## What changed vs. the R1 artifact (report_version 2, `dd8012f`)

This artifact was regenerated from the R2-hardened detector (review
`4977776003` P0-1 residual fix). The lineage identity is now bound on the
full `(run_id, candidate_key, attempt_kind, attempt_fingerprint)` tuple for
strategy↔research ids, plus a DB identity binding (id-encoded phase vs.
`strategies.decision_phase` / `research_runs.phase`, id mode suffix vs.
`strategies.mode`, id version vs. `strategy_definitions.version`). Every
production cohort proves consistent under the stricter binding
(`strategy_research_lineage_consistent` / `db_identity_binding_consistent`
are `true` for all 38 multi-row cohorts), so **the exact proposed deletion
set is unchanged and the counts are identical** — as expected for clean
production lineage. Only the report schema (v3: `attempt_kind` in
`attempt_fingerprints`, the new binding flags) and `generated_at` differ.

## Files

- `trader.db.report.json` — full machine-readable report: summary, evidence
  reference scan, all 38 multi-row cohorts with lineage
  (`distinct_daily_runs`, `candidate_keys`, `attempt_fingerprints` incl.
  `attempt_kind`, `strategy_research_lineage_consistent`,
  `db_identity_binding_consistent`), uniformity, survivor + reason, per-row
  actions/reasons/evidence refs, plus complete per-row listings for
  `strategy_results` and `research_runs` (every row id and its proposed
  action).
- `trader.db.report.md` — rendered human-readable summary (tables only;
  the JSON is authoritative).

## Headline numbers (identical to the R1-reviewed run at `dd8012f`)

| table | total | preserve | delete-safe | requires-human-review |
|---|---|---|---|---|
| `strategies` | 216 | 188 | **13** | 15 |
| `strategy_results` | 165 | 146 | **10** | 9 |
| `research_runs` | 212 | 184 | **13** | 15 |

Cohort classification: 38 multi-row cohorts — 35 `issue28-pattern`
(single daily-run attempt lineage, uniform material decision, consistent
attempt-kind/fingerprint + DB identity binding), 3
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
