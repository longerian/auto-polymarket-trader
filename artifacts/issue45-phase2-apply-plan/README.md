# Issue #45 Phase 2 — production DB read-only dry-run + exact apply plan

Sanitized artifacts of `scripts/detect_issue28_duplicates.py` (Phase 2 head,
guarded-`--apply` capability) run against the real production database in
**strictly read-only** mode (`mode=ro` + `PRAGMA query_only=ON`; pure SELECT
+ read-only text scans of the evidence roots). No production data was
written at any point: the DB SHA-256 was `6684387c…0c3aada` before **and
after** the run. The `--apply` path itself was **not** executed against
production — the Phase 2 hard guard refuses `--apply` on any
`data/trader.db` inside a repo checkout, and the artifact below is the
*plan* for a guarded apply against a restored backup copy.

## Provenance

| field | value |
|---|---|
| detector code | `scripts/detect_issue28_duplicates.py` at the head of `agent/i45-phase2-cleanup` (Phase 2, base `8cee962`, R2-review fixes) |
| dry-run report_version | 3 (unchanged Phase 1 schema) |
| apply-plan report_version | 1 (Phase 2 schema, now with self-describing `repo_root` + `db_sha256`) |
| run generated_at (UTC) | `2026-08-20T04:44:50Z` |
| database | `data/trader.db` (path reduced to file name inside the artifacts) |
| DB SHA-256 (before == after, recorded in the plan artifact) | `6684387c30ec52ba48bf493083f0e1fabddc00f196f932d886f6fbb270c3aada` |
| evidence scan | complete = true (all configured roots scanned or legitimately absent) |
| sanitization | credential-shaped strings redacted, DB path reduced to file name |

The production DB is live and grows between runs (totals below drifted
since the previous refresh), but the **exact delete-safe id set is
byte-identical** to the previously reviewed plan — the reviewed 13 / 10 /
13 cohort is stable.

Reproduce (from the repo root, against your own DB copy):

```bash
python scripts/detect_issue28_duplicates.py \
  --db data/trader.db --repo-root . \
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
  plus plan counts, and the self-describing provenance (`repo_root` +
  `db_sha256` of the scanned DB state), sanitized for attachment.
  Read-only artifact.

## Headline numbers (live-DB totals at the 2026-08-20T04:44:50Z refresh)

| table | total | preserve | delete-safe | requires-human-review |
|---|---|---|---|---|
| `strategies` | 221 | 193 | **13** | 15 |
| `strategy_results` | 178 | 159 | **10** | 9 |
| `research_runs` | 217 | 189 | **13** | 15 |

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
with a verified backup, `--expected-plan PATH` pointing at this reviewed
artifact, and an explicit `--repo-root` matching the artifact's recorded
`repo_root`; applying to production `data/trader.db` is disabled by the
hard guard in this phase.
