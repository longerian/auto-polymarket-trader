# V3-07H scheduled Prefect maintenance backup read check

**Disposition** Local fixture validation passed for L-016. Independent
exact-head review and CI are pending. This addendum adds no ledger number.

V3-07G established the read-only SQLite integrity and fixture-binding check
over closed synthetic artifacts. V3-07H adds one Linux-only case to the
existing V3-05F scheduled-run characterization so the same inspector is
exercised through the pinned Prefect scheduler and worker. The existing
memory Docket scheduler materializes one pending run in the isolated
operational database. One Runner cycle consumes that run through the existing
guarded loopback API and one flow-run process.

The scheduled flow calls two tasks in sequence. The first calls the 07G
inspector against the scratch backup and requires both integrity and binding
confirmation. The second calls the same inspector with the same expected
binding against a valid SQLite fixture with a different declared identity.
Only the exact unchained binding rejection becomes the fixed Prefect task
state name BackupBindingMismatch. That failed task state leads the flow to
return a failed Prefect state. Both tasks and the flow use zero retries and
disable result persistence.

The fresh reader compares the scheduled run ID and expected UTC time with
those observed before the Runner starts. It requires one attempt for the
failed flow and each task, and ties the completed positive task and the
failed negative task to that exact run. The executor and all owned
descendants must exit before the fresh reader opens the store. The reader
accepts the fixed failure label only for the named failed maintenance task in
this scenario. After the executor and its owned descendants are proven gone,
the parent hashes the original database and every present SQLite companion
and rejects a nonempty rollback journal. It copies the database and any WAL
under their original basenames into a private subdirectory of the test state
root. The fresh reader and the before/after table counts use SQLite's
standard read-only mode on that copy. SQLite can rebuild shared memory in
the private directory and read committed frames from the copied WAL. The
parent verifies the copy's initial database and WAL hashes and the original
store's file inventory and hashes after both copying and reading. It also
checks that the synthetic backup inputs are regular files and compares
their exact inventory and SHA-256 hashes across the scheduled inspection.
The isolated operational store and the synthetic backup inputs occupy
separate files.

The observation concerns the operational outcome of inspecting these
synthetic artifacts. Business health, replay authorization, recovery,
retention, backup publication, V3-09, L-014, L-015, D2/C6A, real dispatch,
migration, and production cutover remain open.

## Validation

The two changed Python modules and both embedded child programs compiled in
a fresh task-owned WSL virtual environment. The environment used Ubuntu
24.04.5 LTS, Python 3.12.3, SQLite 3.45.1, and pip 24.0. Ruff 0.15.21 passed
on both Python files from Windows, and Git's whitespace check passed.

The first offline install could not acquire Prefect 3.8.8. After that pin
became available and the declared POC stack was installed, the scheduled
case reached the post-executor snapshot. It failed when the snapshot
rejected a nonempty SQLite journal after the owned processes had exited. A local
SQLite probe showed that the immutable URI missed committed rows stored
only in the WAL. The probe read those rows using standard read-only mode
with the database and WAL copied together and confirmed that the originals
were unchanged.

On Ubuntu 24.04 in WSL, the revised scheduled maintenance case, the existing
scheduled success and controlled-failure cases, and all eight V3-07G
read-only fixture tests passed. Pytest reported 11 passed in 185.74 seconds
with zero skips. The local run used Prefect 3.8.8, FastAPI 0.154.0,
SQLAlchemy 2.0.44, and pydocket 0.27.1.
