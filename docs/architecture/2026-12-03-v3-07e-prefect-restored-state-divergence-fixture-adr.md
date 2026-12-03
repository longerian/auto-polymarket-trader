# V3-07E — Prefect restored-state divergence fixture

**Status:** Codex implementation boundary frozen; Claude Code implementation complete; independent exact-SHA review pending.

**Disposition:** `FIXTURE`. This additive scenario extends the already-covered V3-05G Linux restart-before-claim case with one SQLite scratch-history observation. It is evidence for #143 isolation/rollback planning and #181 L-016 only. It does not complete L-014 or formal V3-09A/B.

## Decision and evidence gap

V3-05G creates one scheduler-produced pending `SCHEDULED` run in its isolated Prefect source store, lets phase A and its fresh reader fully exit, then has the existing phase-B runner consume that same row once in the original source. V3-07D separately uses SQLite online backup to produce an independent scratch database and verifies a scheduler-created pending row, but does not combine that snapshot with the 05G source's later real fixture advancement.

V3-07E adds the combination at the single existing 05G restart scenario: after phase A and its read-only reader have fully exited, and before phase B starts, create and validate one scratch backup from the exact test-owned source. After the unchanged phase-B source runner and its final reader fully exit, independently read the scratch again and prove it still records that same run as historical `SCHEDULED` with no task run, while the original source records `COMPLETED` with one task run. The same run ID, schedule origin, and pre-consumption persisted snapshot bind the observation.

This is a held-aside historical scratch observation after real fixture execution. It does not restore or run the scratch copy and makes no claim about starting a recovery copy, cross-copy deduplication, claimed/`RUNNING` recovery, real concurrent writes, failover, or production recovery.

## Frozen scope and safety boundary

Only these files may change:

- `tests/test_v3_sidecar_prefect_poc.py`: additive assertions/helpers used by the existing Linux-only 05G restart-before-claim scenario; no separate scenario or test entry.
- This ADR: append factual implementation, validation, review, and delivery evidence without rewriting this frozen plan.

The implementation must preserve every existing 05G assertion and sequence: the real synthetic schedule produces exactly one pending run; phase A and its reader fully exit; phase B opens only the original source using the same existing loopback one-cycle fixture and completes the identical run exactly once; one task run, attempt 1, no successor, and unchanged business/semantic sentinels; existing cleanup, process ownership, fresh readers, root/CWD isolation, path checks, and listener guard remain intact.

Between the two existing phases, the additive bounded verification must:

1. Open the exact fixture source operational SQLite database read-only after the phase-A reader has exited.
2. Use Python `sqlite3.Connection.backup` to create one new scratch file inside the same test-owned temporary root. Do not copy database files or author/modify Prefect rows.
3. Independently verify scratch `PRAGMA quick_check == ('ok',)`, exact expected table counts, and full persisted schedule/run row parity with the source snapshot. Assert the exact pending flow-run ID, `SCHEDULED` state, scheduled UTC time, schedule/deployment identity and origin, and zero task runs.
4. Prove backup and verification did not change the source by comparing a fresh read-only source snapshot with its pre-backup snapshot. Close every added source, scratch-writer, and scratch-reader connection before phase B starts.
5. Leave phase B unchanged and explicitly prove it still uses the original source path and original isolated Prefect root, with the existing loopback-only one-cycle fixture and root restrictions.

After phase B, its API/Runner teardown, and the existing final reader have fully exited, use a fresh read-only scratch connection to verify `quick_check`, the exact same complete pre-consumption snapshot and run ID, original schedule origin, `SCHEDULED` state, and zero task runs. The final source must independently remain the existing asserted `COMPLETED` state with exactly one task run. Scratch is never configured as a Prefect home/database and is never opened by a worker, runner, or service.

Retain only fixed scenario/stage labels, counts, required synthetic IDs, and time assertions in machine-visible test evidence. Do not print filesystem paths, environment values, SQLite row payloads, parameters, or raw logs. No additional worker, runner, service, listener, subprocess, external connection, or unbounded wait may be introduced. Keep added `quick_check`/readbacks bounded and small enough not to materially increase the current Linux CI budget.

Do not change production code, config, schema, CI, runner, timeout, dependencies, test isolation/guards, or any master/V2 material. Do not touch protected 06I files or any preserved/archived 06K–07D workspace. No V2/live/production DB/data/cron/credentials, business/trading/risk/research, D2 real dispatch, or C6A changes. No master↔v3 merge/cherry-pick.

## Review and delivery gate

Claude Code using the operator-configured model implements only within this boundary; no model override. Codex reviews the exact final SHA independently and does not self-approve. Retry any quota response only with minimal safe receipts and a bounded observable mode. Codex takes over implementation only if this batch's quota exhaustion is explicit and the original writer is confirmed stopped.

Run only the requested focused Linux 05G test, relevant existing 07D/safety guards as needed, targeted Ruff, Python compilation, and diff checks. Do not rerun the local full suite. Before merge require independent exact-SHA review PASS and the same exact-SHA Linux `focused-tests`, `v3-characterization`, and `full-suite` checks green, reusing in-progress runs without retriggering. Push one exact SHA and open one PR; merge only into `v3` after all gates pass.

After merge, append separate `FIXTURE` handoffs to #143 and #181 (extend L-016; do not invent a new semantic-port ledger number), clean only this batch's refs and temporary Linux environment, and leave the Windows clone clean for coordinator archival.

## Evidence interpretation

A pass demonstrates only that the exact 05G fixture's pending scheduled run was copied through SQLite's backup API into a separate scratch database, that read-only checks verified the scratch as historical pending before and after the original-source run completed, and that the original source followed the already-covered 05G path once. It is not a restored-runtime test and must not be described as one.

## Implementation record

Implemented exactly as frozen, additively, in the only allowed test module, confined to the existing Linux-only 05G restart-before-claim scenario helper (plus one fixed scratch file name and parent-side helpers beside it, and a docstring mention in the existing test entry):

- The helpers (final consolidated shape: two small parent-side helpers beside the scenario, reduced from the earlier three): `_v3_07e_snapshot` — one always-closed strictly read-only SQLite URI connection capturing the `PRAGMA quick_check` rows, the exact five-table counts, and every complete `deployment_schedule`/`flow_run` row as column-name dicts, with any `sqlite3.Error` surfaced only as one fixed `AssertionError` label — and `_v3_07e_assert_pending_run_snapshot` — one fixed-label boolean binding the exact run ID, persisted `SCHEDULED` state type, `auto_scheduled`, cron/timezone, expected UTC time (ISO-8601 parsed and UTC-normalized before comparison, with any unparseable JSON or ISO-8601 column failing first on its own fixed label), deployment/schedule identity, scheduler origin (`SCHEDULE` type with the schedule ID), and zero task runs.
- Strictly between the phase-A reader's full exit (after the existing phase-A guard snapshot) and the unchanged phase-B spawn: one read-only source snapshot asserted as the pending shape, one `sqlite3.Connection.backup` into one new scratch database inside the same test-owned temporary state root (no database file copy, no Prefect row authored or modified on either side), then a fresh read-only scratch read proving `PRAGMA quick_check == ('ok',)` and whole-snapshot equality with the pre-backup source snapshot, then a fresh read-only source re-snapshot proven identical to the pre-backup one. The source reader, scratch writer, scratch reader, and source re-reader connections are all closed before phase B starts; phase B and every existing phase-B assertion are untouched and still bind to the original source path and original isolated root.
- Strictly after the unchanged phase B, its teardown, and the existing final reader (whose source `COMPLETED` / exactly-one-task-run assertions are retained verbatim): one fresh read-only scratch connection re-proves `quick_check`, re-asserts the identical complete pre-consumption snapshot — the same run ID still `SCHEDULED` with the same expected UTC time and scheduler origin and zero task runs — and proves whole-snapshot equality with the pre-consumption scratch read.
- The scratch is never configured as a Prefect home/database and is never opened by a worker, runner, or service. No child program, guard, phase behavior, existing assertion, cleanup, process-ownership proof, reader, isolation/path check, timeout, dependency, production code, config, schema, CI, or other test changed. Every added failure message is a fixed string; no filesystem path, environment value, SQLite row payload, parameter, or raw log was added to any failure surface.
- Final consolidation: the earlier separate strictly-read-only connection opener and the shared fixed-message `_v3_07e_quick_check` helper were folded into `_v3_07e_snapshot`, which now opens the read-only URI connection itself, records the quick_check rows in the returned snapshot, and closes the connection in a `finally`. Both scratch checkpoint reads (pre-consumption and post-consumption) still assert `quick_check == ('ok',)` from that one snapshot, so a sqlite error during either read still surfaces only the fixed `AssertionError` label and cannot expose database details; the asserted comparisons, the connection `finally`-close behavior, and the additive-only boundary are unchanged, and nothing outside the two allowed files was touched.

No test, command, commit, push, or publication was performed in this step; validation, review, and delivery remain as frozen above.

## Local validation record (2026-12-03)

A fresh task-specific Ubuntu 24.04 venv used Python 3.12, Prefect 3.8.8, FastAPI 0.154.0, SQLAlchemy 2.0.44, pydocket 0.27.1, pytest 9.1.1, and Ruff 0.16.5. Only these targeted checks were run:

- Existing 05G `test_scheduled_execution_restart_before_claim_consumes_one_persisted_run`: passed.
- Existing 07D `test_prefect_operational_store_online_backup_restores_to_independent_scratch`: passed.
- Initial combined targeted pytest call: **2 passed in 35.62 seconds**. After the independent review corrections below, both targeted cases were rerun on the corrected code: **2 passed in 72.57 seconds**.
- Target-file Ruff, Python compilation, and `git diff --check`: passed.

No local full suite or other test entry was run. Independent exact-SHA Codex review, commit, push, PR, and exact-head Linux CI remain open.
