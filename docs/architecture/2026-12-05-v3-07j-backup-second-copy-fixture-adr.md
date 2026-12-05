# V3-07J fixture backup manifest and second copy verification

**Disposition** `FIXTURE` addendum to the existing L-016 entry.

[07D](2026-12-03-v3-07d-ops-store-scratch-restore-fixture-adr.md) and
[07E](2026-12-03-v3-07e-prefect-restored-state-divergence-fixture-adr.md)
observe a scratch snapshot and its independence from later Prefect state
changes. [07G](2026-12-03-v3-07g-maintenance-backup-read-check-fixture-adr.md)
checks the integrity and full fixture binding of one synthetic backup at a
time. [07H](2026-12-04-v3-07h-prefect-maintenance-read-check-adr.md) invokes
that check in an isolated Prefect schedule.
[07I](2026-12-05-v3-07i-prefect-validation-runtime.md) measures local
validation of existing scheduled tests. None verifies a pair against a
common frozen record of their expected bytes.

The test uses the closed SQLite backup from the 07G producer as its
reference. It freezes an in-memory version 1 manifest with two fixed
relative paths, the expected fixture identity, and the reference SHA-256
for each entry. It creates the primary and second copy as separate files
under a test-owned root. The verifier checks the manifest shape, the
resolved paths, and physical file identity before reading either copy. It
reads each copy separately to match its SHA-256, then invokes the 07G
read-only SQLite `quick_check` and full fixture binding on each file.

The tests require both files to pass. Missing copies, wrong manifest
entries, digest mismatches, incorrect SQLite content, and a second path to
the primary file are refused. Each verification compares the file inventory
and SHA-256 at each present input path before and after the call. The design
assumes closed writers and a stable test-owned directory.

This adds synthetic evidence for L-016 only and creates no ledger entry.
L-014, L-015, and V3-09 remain open. The result does not establish production
recoverability, backup publication, remote or cross-device copy verification,
retention, or cutover readiness.
