# V3-07D — Prefect operational SQLite scratch-restore fixture

**Status:** fixture implementation and local Linux validation complete; independent exact-head review pending.

**Disposition:** `FIXTURE`. This bounded test records one independent scratch restore observation for later V3-09 planning. It does not implement or close L-014, and it does not begin the V3-09A/B work.

## Purpose

V3-05G proves that a future `SCHEDULED` Prefect flow run can remain in its original isolated store and be consumed after a process restart. V3-07A–C characterize pinned scheduler activation, stop/resume, and API-handler cleanup. None of those observations verifies that a committed operational SQLite snapshot can be written to a separate scratch database and independently read back with the same pending work.

This fixture asks only whether one test-owned Prefect schedule and its scheduler-created pending run survive SQLite's online backup API into one new scratch file.

## Test-owned producer and isolation

The Linux-only scenario is added to the existing `tests/test_v3_05e3_prefect_scheduler.py` entry. It invokes the unchanged 05E3 `probe` mode as its source producer. That path creates one synthetic flow, deployment, UTC schedule, and one future `SCHEDULED` row attributed to that schedule through the pinned Prefect scheduler. It runs the existing one-task Docket/Worker boundary once, without an API server, listener, flow/task execution, or external connection. The fixture does not call a manually seeded row scheduler-created.

The test creates a fresh OS temporary root for every run. The source path is derived only from that root and the existing pinned filename; after the child exits, an independent read-only connection confirms the committed table counts, schedule identity, and pending run before backup. That source connection remains open during backup. The committed row proves source state existed at backup time; the fixture makes no concurrent-writer or crash-recovery claim.

## Backup and verification

Python's `sqlite3.Connection.backup` writes the source connection into one new scratch database inside the same test root. No file-copy API is used. Independent read-only SQLite connections compare source and scratch:

- `PRAGMA quick_check` returns `ok` for the scratch database;
- counts match the exact fixture shape: one flow, one deployment, one schedule, one flow run, zero task runs;
- the complete persisted schedule row and complete persisted flow-run row match, including IDs, schedule expression and UTC rule, active state, `SCHEDULED` state, expected UTC start, schedule attribution, and auto-scheduled evidence.

After that positive comparison, one test-only SQL update changes only the scratch schedule's `active` value. A fresh source read remains identical to the pre-change snapshot, while scratch reflects the fixed change and still passes `quick_check`. This is an independence negative contrast, not a tamper policy or restore workflow.

Assertions and evidence output use fixed messages and do not emit filesystem paths, environment values, credentials, or row payloads. The new scenario records its measured runtime after Linux validation.

## Limits and non-goals

This fixture does not establish concurrent-write consistency, process-crash recovery, atomic restore into a running service, recurring backup, restore publication, cross-device or remote-copy integrity, manifests, digests, retention, production Prefect state recovery, business/domain data backup, or automated disaster recovery. It creates no production schema or manifest, does not touch a real Prefect store or V2/V3 runtime DB, and does not start a real sidecar flow. It changes no production source, config, CI, runner, dependencies, strategy, research, risk, approval, or trading behavior.

The fixture is a narrow input to future V3-09 planning; it is not L-014 completion, formal V3-09A/B acceptance, a production recovery rehearsal, or a cutover gate result.

## Validation record

Pinned Linux validation used Prefect 3.8.8, FastAPI 0.154.0, SQLAlchemy 2.0.44, and pydocket 0.27.1 in a fresh task-specific venv.

- New scratch-restore scenario: **1 passed**; measured call time **9.02 s** in the complete existing 05E3/07A–C module run.
- Existing focused entry and all its static guards: **21 passed in 52.79 s**.
- Existing 05G restart-before-claim scenario: **1 passed in 40.27 s**.
- Targeted Ruff, Python compilation, and `git diff --check`: passed.

No full suite, CI changes, or runner changes were made. Independent exact-head review, push, PR, and same-head CI remain pending.
