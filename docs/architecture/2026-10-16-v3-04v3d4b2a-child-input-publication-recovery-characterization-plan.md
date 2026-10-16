# V3-04V3d4b2a child-input publication and recovery boundary

- Status: **FROZEN CODEX ADR — hermetic characterization; write policy pending**
- Date: 2026-10-16
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `6bcd641046a4af73482808e67e2d87d3c82099fd` (PR #419)
- Plan, threat model, acceptance, and independent review: Codex
- Concrete test implementation: local Claude Code, operator-configured model

## Decision

This slice characterizes the exact boundary left by d4b1: exact bytes can be
read from a canonical content path, but that observation cannot establish who
published them, whether publication committed, or whether a crash interrupted
publication. It adds no publisher. The complete write protocol is intentionally
split into a later d4b2b gate after d4b2a records the evidence showing which
durable state and recovery policy must be chosen.

The 2026-10-16 audit in #143 comment 6215964096 and #181 comment 6215958049 is
binding context: preserve byte-exact content without Git/EOL normalization;
d4b1 remains read-only; a matching path or digest is not publication authority;
and C2b's Agent-output publication proof is a different source authority and
must not be reused. This PR treats all filesystem contents as untrusted,
including exact expected bytes pre-seeded at the canonical path. The threat
model includes partial writes, crashes between filesystem operations, hostile
or stale pre-existing content, path replacement, and ambiguous post-crash
state. It does not claim defense from a privileged actor that can rewrite the
store after verification.

## Bounded deliverable

Claude Code may add one hermetic characterization test module and indispensable
test-local helpers. Tests use genuine c4c2 committed original/reconciled
completion fixtures, derive the exact d3b bytes and d4b1 reference, and use
only `tmp_path`. They demonstrate that the same resolver result is observable
for byte-identical files produced through distinct histories, including direct
pre-seeding and an atomic temporary-file rename; the same resolver also returns
the expected bytes after a modeled crash boundary where content exists but a
separate hypothetical commit record does not. Therefore none of those reads
can be named `published`, `owned`, `committed`, or `recovered` based on d4b1
evidence alone. Include byte vectors with CRLF/LF differences where the exact
source encoding permits a controlled test-local vector; compare bytes directly
and never decode/re-encode or normalize them.

The test must keep the evidence categories explicit: d4b1 proves only an
instantaneous exact-byte read; fixture construction proves only test setup; a
modeled crash position proves no historical commit fact. Include negative
controls for missing, partial, and byte-drifted files and show they fail the
existing resolver without creation or repair. Do not add a marker grammar,
publication state enum, ownership token, public seam, writer, cleanup/recovery
routine, storage API, schema/migration, caller, or new authority in this slice.

## Explicitly unresolved d4b2b decisions

The following decisions are not made here and must be frozen in a new Codex ADR
before implementation: (1) how a writer proves pre-publication authority from
the genuine c4c2/c4d1/d3b source and binds the exact bytes; (2) the durable
ownership/commit record or atomic object layout and versioned canonical byte
format; (3) no-replace/collision behavior for pre-existing exact or differing
content; (4) the durability boundary across file and directory metadata; (5)
how each crash point is classified and whether it can be retried, replayed,
quarantined, or only left unresolved; (6) how recovery proves ownership without
adopting bytes written by an unrelated actor; and (7) byte-exact restore and
platform guarantees. No `COMMITTED` result may be inferred from a content hash,
canonical pathname, successful d4b1 read, or presence of a hypothetical marker
whose format/authority has not been specified.

The child envelope's `created_at`, `scheduled_at`, deadline, attempt count,
policy version, replay/invalidation semantics, DomainJob registration,
scheduling, claim/lease, phase execution, Agent runtime, and every V2/production
or trading surface remain separate future gates. This PR grants none of them.

## Acceptance and review

Use only the exact d4b1 public resolver for reads; all roots and files live
under `tmp_path`, with no `data/` or SQLite access. Verify same-byte reads across
the distinct histories, byte-level newline sensitivity, and fail-closed
missing/partial/drift cases. Assert the fixtures are unchanged by resolver
calls. Run the focused d4b2a+d4b1+d3b/c4d1/c4c2 tests, packaging/scope guards,
all V3 tests, V3 characterization, actual fixture Agent smoke only if
orchestration was touched (not expected), Ruff, compilation, and diff checks.
Codex independently reviews the exact Claude head, sends concrete corrections
to that same Claude Code session if needed, and alone records review PASS. The
exact final PR head requires Linux `focused-tests`, `v3-characterization`, and
`full-suite` green before merge only to `v3`.

## Codex independent implementation review — PASS (local; Linux CI pending)

Codex independently reviewed exact Claude test head `c7aac1f` and records
**review PASS**. The initial R1 finding was a scope overstatement: root-local
snapshots do not establish absence of an unspecified record outside the
selected root. Claude corrected the same session in `c7aac1f`; the final
wording now limits the modeled crash fixture to its selected content root and
explicitly states that d4b1 cannot classify external/unspecified records or
historical ownership. The implementer did not self-approve.

Independent Windows validation on the exact executable test content at
`c7aac1f`:

- New d4b2a module: **6 passed**.
- d4b2a plus d4b1/d4a/d3b/c4d1/c4c2 focused set: **395 passed, 1 skipped**.
- Packaging/scope guards: **139 passed**.
- V3 characterization: **16 passed, 5,559 deselected**.
- All V3 files: **5,564 passed, 11 skipped**.
- Changed-file Ruff check/format, Python compilation, and diff checks: PASS.

An attempt to collect the entire `tests/` directory for marker selection on
Windows encountered four pre-existing POSIX-only `fcntl` import collection
errors; running the repository's V3 file selection directly passed. This is
not a Windows full-suite claim. The exact final PR head still requires Linux
`focused-tests`, `v3-characterization`, and `full-suite` green before merge to
`v3`.

Rollback removes only this ADR and its characterization tests. After merge,
update #143/#181 with the consumed evidence and the remaining d4b2b gate,
fast-forward the clean primary `v3`, and safely remove only the merged feature
branch/worktree after verifying no `data/` or protected contents are present.
