# V3-07L scheduled readback of settlement evidence

**Disposition** `FIXTURE`. This is a test within the V3-07 maintenance
sequence in the [implementation plan](2026-09-02-v3-implementation-plan.md).
[07K](2026-12-05-v3-07k-settlement-evidence-fixture-adr.md) verified the
recorded settlement evidence readback in isolation. 07L observes the same
reader under a real Prefect schedule, following the
[07H](2026-12-04-v3-07h-prefect-maintenance-read-check-adr.md) pattern: one
additive `settlement-read` runner mode in the frozen bounded 05F harness
re-routes only the deployment entrypoint, at the new test-only
`tests/fixtures/v3_07l_prefect_settlement_read_fixture.py`. The existing
05F/05G/07H rows and their routing are unchanged.

The entrypoint's two read-only tasks call the existing 07K
`read_settlement_fixture` over the closed synthetic fixture the test
producer wrote under a pytest temporary root before any scheduled process
exists. The exact canonical recorded pair (`resolved`/`selected`) returns
the recorded resolution time, outcome and `not_executed` status. The
mismatched pair (`resolved`/`previous`, the superseded lineage sibling)
returns no evidence and the task settles terminal FAILED under the fixed
`SettlementPairMismatch` name; the flow run ends terminal FAILED like the
07H row. The scenario proves the actual scheduled execution — the single
cron-materialized SCHEDULED row, one bounded Runner cycle, one flow run
with exactly two task runs — plus the exact fixture inventory and SHA-256
before and after, checked at executor exit and again after the fresh
read-only store readback against a copy.

One disclosed boundary: the 07K reader imports the `trader` package (the
existing canonical final lineage selector) inside the flow-run process, so
the entrypoint makes its own repository root importable for that import
and nothing else. The package initializer reads, parses, and retains a
checkout-root `.env.local` when one is present, and no executor-side file
auditor covers the scheduled engine process, so the scheduled entrypoint
resolves its checkout root strictly first and refuses, with one fixed
token, before any 07K/trader import whenever that resolution fails or the
resolved root contains any `.env.local` node (file, symlink, or directory,
detected by `lstat` alone and never opened). A focused guard test verifies
this with an inert scratch canary under pytest `tmp_path`: any attempted
canary read and any module-spec load before the refusal each fail the
test, the test asserts zero read attempts, and the canary bytes and
SHA-256 are compared only after the guard is disabled. The scheduled
entrypoint's safety therefore does not rely on this clone lacking
`.env.local`; the guarded flow-run process surfaces only terminal state
names.

The evidence applies to this closed synthetic fixture under the pinned
isolated runtime. Live settlement, recovery and cutover require their own
evidence. Validation runs on Linux/WSL with the pinned `v3-prefect-poc`
extra. This adds no ledger item or determination about L-014, L-015 or
V3-09.
