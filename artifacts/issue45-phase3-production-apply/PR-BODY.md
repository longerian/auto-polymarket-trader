# Draft PR body — feat(#45): Phase 3 operator-authorized production apply (Refs #45)

> DRAFT for the parent session. Title suggestion:
> `feat(#45): Phase 3 — operator-authorized production apply flag + refreshed plan + pre-apply backup readiness (Refs #45)`
> Base: `master` (80b2a30). Branch: `agent/i45-production-apply`.
> This PR does **not** execute the production apply and does **not** close #45.

## What this PR does

Adds the Phase 3 `--allow-production-apply` operator-authorization flag to
`scripts/detect_issue28_duplicates.py`, plus its guard-regression tests, the
refreshed read-only production plan (schema v2), and the verified pre-apply
backup readiness record.

**`--allow-production-apply` lifts ONLY the `is_production_db()` hard
guard.** Nothing else changes. All other preconditions remain mandatory and
must hold simultaneously:

- explicit `--repo-root` (no default in apply mode) whose resolved path
  equals the reviewed plan's recorded `repo_root` (evidence-context match);
- `--expected-plan PATH`: an operator-reviewed `--plan` artifact with
  `tool=detect_issue28_duplicates`, `mode=plan`, `report_version=2`, whose
  exact id sets (`strategy_ids`, `result_strategy_ids`, `research_ids`)
  equal the plan computed by `detect()` **inside** the apply transaction —
  any drift refuses;
- verified backup: exists, non-empty SQLite, `PRAGMA quick_check` ok,
  sha256 sidecar / explicit `--backup-sha256` match, same user-table set,
  logical content (iterdump sha256) equal to the target, **and** the
  backup↔target binding re-verified under `BEGIN IMMEDIATE` (TOCTOU);
- `PRAGMA foreign_keys = ON`, deletes in dependency order with exact
  rowcount accounting, in-transaction convergence = 0 and
  `PRAGMA foreign_key_check` clean before COMMIT, else ROLLBACK;
- VACUUM still opt-in and strictly after the transaction.

The flag alone refuses: with `--allow-production-apply` but a missing
`--expected-plan`, missing `--repo-root`, stale backup or plan drift, apply
still exits 2 with zero writes. Without `--apply` the flag is inert
(read-only dry run + a stderr warning). There is deliberately no path that
bypasses the other guards — e.g. copying a cleaned DB over production still
requires the in-transaction detector to recompute and exactly match the
reviewed plan over that file, so the plan-equality and backup-binding
checks cannot be short-circuited.

`APPLY_REPORT_VERSION` bumps 1 → 2 (guards now record the actual
`production_db` value and the new `production_apply_authorized` field), so
older v1 plan artifacts are refused until regenerated and re-reviewed —
which this PR does for the production plan (see below).

## Guard regression tests (`tests/test_issue28_production_apply.py`)

All run against a production-shaped fixture (`prodrepo/.git` +
`data/trader.db`, `is_production_db() is True`):

1. all preconditions satisfied but no flag → refuse (exit 2, zero writes);
2. flag + missing `--expected-plan` → refuse (parametrized over a
   production-shaped and a plain target — the flag weakens nothing
   anywhere);
3. flag + missing `--repo-root` → refuse;
4. flag + wrong `--repo-root` (evidence-context mismatch) → refuse;
5. flag + stale backup (target drifted after the copy) → refuse;
6. flag + plan drift (new delete-safe #28 sibling after review) → refuse;
7. authorized happy path → exit 0: exactly the delete-safe set deleted,
   survivors/legit rows intact, `report_version=2`,
   `guards={production_db: true, production_apply_authorized: true, …}`,
   FK-clean, converged, "Production apply authorized" on stdout;
8. flag keeps the rollback invariant (forced non-convergence → ApplyError,
   full rollback on the production-shaped target);
9. flag keeps the TOCTOU re-bind invariant (drift after preflight →
   Refused, zero writes);
10. flag without `--apply` → inert read-only dry run + stderr warning.

## Refreshed production plan — exact deletion ids (13 / 10 / 13, unchanged)

Regenerated read-only (`mode=ro` + `PRAGMA query_only=ON`) with the Phase 3
tool against the current `data/trader.db`
(SHA-256 `6684387c30ec52ba48bf493083f0e1fabddc00f196f932d886f6fbb270c3aada`,
byte-identical before and after the run). Programmatic sorted-set comparison
against the ChatGPT-reviewed Phase 2 artifact
(`artifacts/issue45-phase2-apply-plan/trader.db.apply-plan.json`):

| id set | reviewed (v1) | fresh (v2) | result |
|---|---|---|---|
| `strategy_ids` | 13 | 13 | identical |
| `result_strategy_ids` | 10 | 10 | identical |
| `research_ids` | 13 | 13 | identical |

Artifacts: `artifacts/issue45-phase3-production-apply/` (`trader.db.report.json`,
`trader.db.report.md`, `trader.db.apply-plan.json`, `README.md`,
`PR-BODY.md`).

## Pre-apply production backup (created + verified; gitignored, not in this PR)

- path: `~/Documents/auto-polymarket-trader/data/backups/issue45-preapply/trader-20260820T052028Z.db`
  (+ `.sha256` sidecar + `.manifest.json`), created 2026-08-20T05:20:28Z via
  the sqlite3 backup API with the source opened `mode=ro` — fresh, no old
  backup reused;
- backup sha256 `10d4cabbd3367305d91eb8c311cdce6b802eb6edb660d6cce8e6d2e3dc55d00f`;
- `PRAGMA quick_check` = ok; 63,680,512 bytes;
- backup logical sha256 (iterdump) == target logical sha256 ==
  `4bc0406ffef1e715bd0b70fca3b98c152c1418e95df54d610d97634aa4a838da`;
- target sha256 unchanged across plan regeneration and backup creation
  (`6684387c…0c3aada`).

## Operator runbook — executing the production apply (after this PR merges + plan re-review)

```bash
cd ~/Documents/auto-polymarket-trader
BACKUP=data/backups/issue45-preapply/trader-20260820T052028Z.db

# 0) (Optional but recommended) quiesce DB writers, then confirm the target
#    still matches the prepared snapshot; if anything moved, re-create the
#    backup (step A) and re-verify before applying.
sha256sum data/trader.db          # expect 6684387c30ec52ba…c3aada

# 1) Verify the restore point independently:
sha256sum -c "$BACKUP.sha256"     # expect OK

# 2) Guarded, operator-authorized apply (delete-safe 13/10/13 only):
python scripts/detect_issue28_duplicates.py \
  --db data/trader.db \
  --repo-root ~/Documents/auto-polymarket-trader \
  --apply --allow-production-apply \
  --backup "$BACKUP" \
  --expected-plan artifacts/issue45-phase3-production-apply/trader.db.apply-plan.json \
  --apply-report /tmp/issue45-phase3-apply-report.json \
  --json /tmp/issue45-phase3-post-report.json \
  --vacuum   # optional: strictly after the correctness transaction
```

Expected output: `Production apply authorized: …`, `Deleted:
strategy_results=10, strategies=13, research_runs=13`,
`foreign_key_check: 0 violation(s)`, `converged=True`, exit 0.

Any refusal (exit 2) means a guard tripped — most likely the live target
drifted after this snapshot (writers added rows). In that case **do not
force anything**: re-run the read-only `--plan` refresh, re-review the ids
(must still equal the reviewed 13/10/13 or be re-reviewed via a new
report), re-create the backup with the same procedure
(`sqlite3 backup API`, source `mode=ro`, sidecar + logical-digest check),
and re-apply.

Rollback / restore: stop writers, then restore the snapshot:

```bash
sqlite3 data/trader.db "VACUUM INTO '/tmp/check.db'" 2>/dev/null  # optional sanity
cp "$BACKUP" data/trader.db.restore-point   # never overwrite in place first
mv data/trader.db.restore-point data/trader.db
sha256sum data/trader.db                    # == backup sha256
```

## Testing

- `tests/test_issue28_production_apply.py` (new, 12 test cases incl.
  parametrization), `tests/test_issue28_apply.py` (guards-dict schema
  assertion updated to v2), `tests/test_blocker_fixes.py` — all green
  locally (50 passed across the three files).
- Full exact-head suite: zero new failures (final numbers recorded in the
  PR/issue thread by the operator when pushing).
- `ruff check` clean on all changed files.

Refs #45
