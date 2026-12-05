# V3-07K readback of synthetic settlement evidence

**Disposition** `FIXTURE`. This is a test within the V3-07 maintenance
sequence in the [implementation plan](2026-09-02-v3-implementation-plan.md).
[07H](2026-12-04-v3-07h-prefect-maintenance-read-check-adr.md) calls a
backup inspector under an isolated Prefect schedule.
[07J](2026-12-05-v3-07j-backup-second-copy-fixture-adr.md) inspects two
independent copies. 07K covers recorded settlement evidence in a separate
test database.

The producer initializes the repository schema in a new temporary
directory, writes fixed synthetic records, and closes its connection.
The independent SQLite reader uses `mode=ro` on the closed rollback-format
database. It uses the existing canonical final lineage selector for this
test and binds the exact market and strategy IDs to a matching persisted
`market_resolutions` and `strategy_results` pair. The positive case exposes
the recorded resolution time, outcome and `not_executed` status. Unresolved,
missing, inconsistent and superseded records produce no evidence. The
producer writes a fixed synthetic value for the existing
`decision_return_per_share` column. The verifier calculates and exposes no
monetary metrics. This fixture covers the `not_executed` observation only.

Tests compare the exact file inventory and SHA-256 of the database and
any present SQLite companion before and after each read. The supplied root
must be an absolute, canonical directory path. A directory alias anywhere in
that path, a database alias or an unexpected SQLite companion triggers a
fixed refusal before SQLite opens the file. The evidence applies to this closed
synthetic fixture. Scheduling, live settlement, recovery and cutover require
their own evidence. This adds no ledger item or determination about L-014,
L-015 or V3-09.
