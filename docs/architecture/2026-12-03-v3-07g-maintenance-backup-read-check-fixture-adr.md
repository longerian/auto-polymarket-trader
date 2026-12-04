# V3-07G maintenance backup read check fixture

**Disposition** `FIXTURE` addendum to L-016. Local validation is recorded below.
Independent exact-SHA review and CI are pending.

The existing V2 `db-backup` path creates timestamped backup files and prunes
older files. The V3 prepare/spawn audit opener serves its own durable audit
repository and validates that repository's schema. Neither is a safe existing
entry for inspecting the integrity and declared identity of a separately
supplied maintenance backup fixture. The 07D and 07E fixtures cover Prefect
operational history. This fixture uses a synthetic equivalent for the narrower
V3 maintenance question. No Prefect scheduled call ran for this fixture.
[07D scratch restore](2026-12-03-v3-07d-ops-store-scratch-restore-fixture-adr.md)
· [07E scratch divergence](2026-12-03-v3-07e-prefect-restored-state-divergence-fixture-adr.md)

The test producer commits a declared fixture ID and a fixed set of synthetic
work rows inside one test-owned temporary directory. SQLite's online backup API
writes a separate scratch file from the committed source. The producer also
creates an invalid-format file, a valid SQLite file with the same work rows
under a different declared fixture ID, and a valid SQLite file with matching
values under a renamed binding column. All writers close before inspection.

The inspector takes a file path and frozen expected binding. It accepts only
closed, rollback-journal format files without journal, WAL, or SHM siblings and
opens SQLite with `mode=ro`. It requires the entire `PRAGMA quick_check` result
to be the single `ok` row. It binds the exact user table set and column names
in order before comparing the declared identity and full known work rows,
including cardinality. It yields two fixed positive fields or a fixed failure
category. The tests compare the exact file inventory and SHA-256 of every input
across each read. The hashes are test assertions for immutability. The boundary
assumes a stable test-owned directory and closed writers.

A pass observes SQLite integrity and fixture binding for the supplied artifact.
It grants no business-health conclusion, recovery, or replay authorization.
L-014, L-015, retention, backup publication, V3-09, D2/C6A, real dispatch,
migration, and production cutover remain open. This addendum allocates no new
ledger number.

## Local validation

Codex ran validation on Ubuntu 24.04 with Python 3.12.14 in a private D-drive
task virtual environment. The focused pytest module,
`tests/test_v3_07g_maintenance_backup_read_check.py`, ran 8 cases successfully in
2.51 seconds. Ruff on the changed files, `py_compile`, and `git diff --check`
passed. Prefect was neither installed nor invoked, and no runtime or service
started.

GPT-6.2 Sol (medium) authored the implementation. Independent exact-SHA review
by GPT-6.2 Astra (high) and CI are pending.
