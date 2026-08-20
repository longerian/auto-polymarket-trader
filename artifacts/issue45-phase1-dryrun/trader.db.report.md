# Issue #28 duplicate cohort — read-only dry-run report

- DB: `trader.db`
- Generated (UTC): 2026-08-20T00:18:01.505436+00:00
- Reference fix commit: `888764cd4ed34e2594ab2bef9d58aeb983b308fd` (2026-08-09T14:34:22Z, informational only)

## Proposed actions by table

| table | total | preserve | delete-safe | requires-human-review |
|---|---|---|---|---|
| `strategies` | 216 | 188 | 13 | 15 |
| `strategy_results` | 165 | 146 | 10 | 9 |
| `research_runs` | 212 | 184 | 13 | 15 |

## Cohorts

- total (market, phase) cohorts: 94
- multi-row cohorts: 38
- `issue28-pattern`: 35
- `review-cross-run-lineage`: 3
- `review-lineage-unproven`: 0
- `review-mixed-identity`: 0
- `review-non-t24-phase`: 0

## Evidence reference scan

- complete: **True** (incomplete ⇒ delete-safe demoted to requires-human-review)

| source | kind | status | files/rows | errors |
|---|---|---|---|---|
| `audit_events` | db-payload | scanned | 696 | — |
| `workflow_stage_attempts` | db-payload | scanned | 70 | — |
| `diagnostics` | db-payload | scanned | 32 | — |
| `diagnostic_events` | db-payload | scanned | 419 | — |
| `eval-traces` | file-root | scanned | 95 | — |
| `evals` | file-root | absent | 0 | — |
| `eval-reports` | file-root | scanned | 2 | — |
| `evolution` | file-root | scanned | 1 | — |
| `research-bench` | file-root | scanned | 16 | — |
| `continuous-eval-candidates` | file-root | scanned | 16 | — |
| `lessons-learned` | file-root | scanned | 1 | — |

## Duplicate cohorts detail

| market | phase | class | rows | lineage runs | survivor | delete-safe | review | window (pre/post fix) |
|---|---|---|---|---|---|---|---|---|
| 3130191 | T24 | `issue28-pattern` | 4 | 20260808T045913Z | `daily-20260808T045913Z-m001-t24-59fd8adece33-1_1_1-conservative` | 2 | 1 | 4/0 |
| 3130226 | T24 | `review-cross-run-lineage` | 7 | 20260807T034207Z, 20260808T045913Z | `daily-20260808T045913Z-m004-t24-59fd8adece33-1_1_1-conservative` | 0 | 6 | 7/0 |
| 3130301 | T24 | `review-cross-run-lineage` | 4 | 20260807T034207Z, 20260808T045913Z | `daily-20260808T045913Z-m003-t24-59fd8adece33-1_1_1-conservative` | 0 | 3 | 4/0 |
| 3176864 | T24 | `review-cross-run-lineage` | 8 | 20260807T034207Z, 20260808T045913Z | `daily-20260808T045913Z-m009-t24-59fd8adece33-1_1_1-conservative` | 0 | 4 | 8/0 |
| 3176907 | T24 | `issue28-pattern` | 5 | 20260808T045913Z | `daily-20260808T045913Z-m011-t24-59fd8adece33-1_1_1-conservative` | 1 | 0 | 5/0 |
| 3176935 | T24 | `issue28-pattern` | 5 | 20260808T045913Z | `daily-20260808T045913Z-m012-t24-59fd8adece33-1_1_1-conservative` | 1 | 0 | 5/0 |
| 3176961 | T24 | `issue28-pattern` | 4 | 20260808T045913Z | `daily-20260808T045913Z-m013-t24-59fd8adece33-1_1_1-conservative` | 1 | 0 | 4/0 |
| 3176986 | T24 | `issue28-pattern` | 2 | 20260808T045913Z | `daily-20260808T045913Z-m015-t24-59fd8adece33-1_1_1-conservative` | 0 | 0 | 2/0 |
| 3177005 | T24 | `issue28-pattern` | 3 | 20260808T045913Z | `daily-20260808T045913Z-m016-t24-0a3b1bc151bb-1_1_1-conservative` | 1 | 0 | 3/0 |
| 3269339 | T24 | `issue28-pattern` | 2 | 20260812T000017Z | `daily-20260812T000017Z-m002-t24-84f7dd9bff56-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3269363 | T24 | `issue28-pattern` | 2 | 20260812T000017Z | `daily-20260812T000017Z-m011-t24-84f7dd9bff56-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3269366 | T24 | `issue28-pattern` | 7 | 20260814T120042Z | `daily-20260814T120042Z-m001-t24-f7e4b7f9f634-1_1_1-conservative` | 1 | 1 | 0/7 |
| 3291140 | T24 | `issue28-pattern` | 8 | 20260814T120042Z | `daily-20260814T120042Z-m006-t24-51361fdd48eb-1_1_1-conservative` | 1 | 0 | 0/8 |
| 3291143 | T24 | `issue28-pattern` | 8 | 20260814T120042Z | `daily-20260814T120042Z-m015-t24-51361fdd48eb-1_1_1-conservative` | 1 | 0 | 0/8 |
| 3303693 | T24 | `issue28-pattern` | 4 | 20260814T120042Z | `daily-20260814T120042Z-m009-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/4 |
| 3304197 | T24 | `issue28-pattern` | 4 | 20260814T120042Z | `daily-20260814T120042Z-m010-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/4 |
| 3304346 | T24 | `issue28-pattern` | 4 | 20260814T120042Z | `daily-20260814T120042Z-m014-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/4 |
| 3304498 | T24 | `issue28-pattern` | 7 | 20260814T120042Z | `daily-20260814T120042Z-m013-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/7 |
| 3304655 | T24 | `issue28-pattern` | 7 | 20260814T120042Z | `daily-20260814T120042Z-m017-t24-51361fdd48eb-1_1_1-conservative` | 1 | 0 | 0/7 |
| 3304824 | T24 | `issue28-pattern` | 8 | 20260814T120042Z | `daily-20260814T120042Z-m016-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/8 |
| 3304918 | T24 | `issue28-pattern` | 6 | 20260814T120042Z | `daily-20260814T120042Z-m019-t24-51361fdd48eb-1_1_1-conservative` | 1 | 0 | 0/6 |
| 3305046 | T24 | `issue28-pattern` | 8 | 20260814T120042Z | `daily-20260814T120042Z-m018-t24-51361fdd48eb-1_1_1-conservative` | 2 | 0 | 0/8 |
| 3316703 | T24 | `issue28-pattern` | 7 | 20260814T120042Z | `daily-20260814T120042Z-m005-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/7 |
| 3316731 | T24 | `issue28-pattern` | 8 | 20260814T120042Z | `daily-20260814T120042Z-m012-t24-51361fdd48eb-1_1_1-conservative` | 0 | 0 | 0/8 |
| 3342138 | T24 | `issue28-pattern` | 2 | 20260816T102012Z | `daily-20260816T102012Z-m004-t24-eacaec18a39f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3381391 | T24 | `issue28-pattern` | 2 | 20260818T040214Z | `daily-20260818T040214Z-m001-t24-9d741f337acd-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3381689 | T24 | `issue28-pattern` | 2 | 20260818T040214Z | `daily-20260818T040214Z-m008-t24-9d741f337acd-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3381762 | T24 | `issue28-pattern` | 2 | 20260818T040214Z | `daily-20260818T040214Z-m009-t24-9d741f337acd-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3381908 | T24 | `issue28-pattern` | 2 | 20260818T040214Z | `daily-20260818T040214Z-m011-t24-9d741f337acd-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3381948 | T24 | `issue28-pattern` | 2 | 20260818T040214Z | `daily-20260818T040214Z-m015-t24-9d741f337acd-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3382039 | T24 | `issue28-pattern` | 2 | 20260818T040214Z | `daily-20260818T040214Z-m014-t24-9d741f337acd-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608301 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m005-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608304 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m001-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608324 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m004-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608335 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m002-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608352 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m007-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608355 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m006-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
| 3608358 | T24 | `issue28-pattern` | 2 | 20260818T220051Z | `daily-20260818T220051Z-m010-t24-acf468e9fe6f-1_1_1-conservative` | 0 | 0 | 0/2 |
