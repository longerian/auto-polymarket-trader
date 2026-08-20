# Issue #45 Phase 3 — operator-authorized production apply: plan + backup readiness

Sanitized artifacts of `scripts/detect_issue28_duplicates.py` (Phase 3 head,
`--allow-production-apply` capability) run against the real production
database in **strictly read-only** mode (`mode=ro` + `PRAGMA
query_only=ON`; pure SELECT + read-only text scans of the evidence roots).
No production data was written at any point: the DB SHA-256 was
`6684387c…0c3aada` before **and after** the run. The `--apply` path was
**not** executed against production in this PR — this PR only ships the
explicit-authorization guard, its regression tests, and the refreshed
reviewed plan + verified pre-apply backup described below.

## What this artifact set contains

- `trader.db.report.json` / `trader.db.report.md` — full detection report
  (dry-run schema v3) over the current production DB.
- `trader.db.apply-plan.json` — the refreshed **exact apply plan**
  (apply-plan schema **v2**), regenerated with the Phase 3 tool against the
  current production state. Its id sets are byte-identical to the
  previously ChatGPT-reviewed Phase 2 artifact
  (`artifacts/issue45-phase2-apply-plan/trader.db.apply-plan.json`,
  reviewed deletion set 13 strategies / 10 strategy_results / 13
  research_runs) — see the comparison table below. The schema version bump
  (1 → 2) is why the artifact had to be regenerated: apply now refuses
  `report_version` ≠ 2 plans.

## Provenance

| field | value |
|---|---|
| detector code | `scripts/detect_issue28_duplicates.py` at the head of `agent/i45-production-apply` (Phase 3, base = master `80b2a30`) |
| dry-run report_version | 3 (unchanged) |
| apply-plan report_version | 2 (Phase 3: guards carry `production_db` + `production_apply_authorized`) |
| run generated_at (UTC) | see `"generated_at"` in the artifacts (2026-08-20T05:2x) |
| database | `data/trader.db` (path reduced to file name inside the artifacts) |
| DB SHA-256 (before == after) | `6684387c30ec52ba48bf493083f0e1fabddc00f196f932d886f6fbb270c3aada` (exact value also recorded as `db_sha256` in `trader.db.apply-plan.json`) |
| evidence scan | complete = true (all configured roots scanned or legitimately absent) |
| sanitization | credential-shaped strings redacted, DB path reduced to file name |

## Exact-id comparison vs the reviewed Phase 2 plan (hard gate: any drift ⇒ stop)

| id set | reviewed (v1) | fresh (v2) | result |
|---|---|---|---|
| `strategy_ids` | 13 | 13 | **identical** |
| `result_strategy_ids` | 10 | 10 | **identical** |
| `research_ids` | 13 | 13 | **identical** |
| `repo_root` | `/home/longerian/Documents/auto-polymarket-trader` | same | **identical** |

Comparison performed programmatically (sorted-set equality per key); the
exit-0 record is in the PR description. The production DB was byte-stable
across the whole refresh (SHA-256 unchanged), so the reviewed 13/10/13
cohort is still exactly what a guarded apply would delete.

## Headline numbers (unchanged from the Phase 2 refresh)

| table | total | preserve | delete-safe | requires-human-review |
|---|---|---|---|---|
| `strategies` | 221 | 193 | **13** | 15 |
| `strategy_results` | 178 | 159 | **10** | 9 |
| `research_runs` | 217 | 189 | **13** | 15 |

(cohort classification: 38 multi-row — 35 `issue28-pattern`, 3
`review-cross-run-lineage`; totals identical to the 2026-08-20T04:44:50Z
Phase 2 refresh.)

## Pre-apply production backup (created and verified, NOT committed to git)

| field | value |
|---|---|
| backup path | `~/Documents/auto-polymarket-trader/data/backups/issue45-preapply/trader-20260820T052028Z.db` (gitignored via `backups/`; persistent, outside `/tmp` and outside `artifacts/`) |
| backup sha256 | `10d4cabbd3367305d91eb8c311cdce6b802eb6edb660d6cce8e6d2e3dc55d00f` |
| sidecar | `trader-20260820T052028Z.db.sha256` (`<hex>  <filename>` format, next to the backup) |
| backup bytes | 63,680,512 |
| `PRAGMA quick_check` | ok |
| backup logical sha256 (iterdump) | `4bc0406ffef1e715bd0b70fca3b98c152c1418e95df54d610d97634aa4a838da` |
| target logical sha256 (iterdump) | `4bc0406ffef1e715bd0b70fca3b98c152c1418e95df54d610d97634aa4a838da` (**equal**) |
| target pre-apply sha256 | `6684387c30ec52ba48bf493083f0e1fabddc00f196f932d886f6fbb270c3aada` (unchanged before/after backup creation) |
| created via | sqlite3 backup API with the source opened `mode=ro` (consistent snapshot, zero writes to the target) |
| manifest | `trader-20260820T052028Z.db.manifest.json` next to the backup |

The backup is fresh (created 2026-08-20T05:20:28Z against the exact state
the refreshed plan describes); no older backup is reused. Apply-time guards
re-verify everything anyway: checksum, table set, logical-content equality
and the `BEGIN IMMEDIATE` re-bind all run again at apply time, so a target
that moves after this snapshot fails closed instead of applying.

## How the guarded production apply is meant to be run (NOT run in this PR)

`--allow-production-apply` lifts **only** the `is_production_db()` guard.
Every Phase 2 precondition still applies and must all hold simultaneously:
explicit `--repo-root` matching the plan's recorded root, reviewed
`--expected-plan` whose exact id sets equal the in-transaction computed
plan, verified backup (sha256 sidecar / explicit `--backup-sha256`) whose
logical content equals the target's, backup↔target re-bind under
`BEGIN IMMEDIATE`, `PRAGMA foreign_keys = ON`, in-transaction
convergence = 0 and `PRAGMA foreign_key_check` clean before COMMIT. The
exact operator runbook (commands, expected outputs, rollback) lives in
`PR-BODY.md` in this directory.
