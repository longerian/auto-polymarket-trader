# V3-06I — Prefect terminal spawn-proof characterization

- Date: 2026-11-28
- Base: `v3` at `89e34c7776ecbfb7587fa65756a09b9e1f44ed7c`
- Parent: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only verification through the existing 06G/06H loopback
  Prefect paths
- Status: implementation evidence recorded; independent review passed for the
  implementation commit; exact-head hosted CI pending
- Implementation: Codex, with the operator's authorization to continue after
  the configured Claude Code model reached its usage limit

## Evidence added

The existing 06G path proves `terminal_original` / `accepted` from one genuine
C4B2 authorization and immutable accepted outcome. The existing 06H path proves
`terminal_reconciled` / `rejected` from the retained immutable C4B2 `UNKNOWN`
outcome and exactly one C4B3A rejected observation. Before reconciliation, a
separate C4B3B verification rejects the unresolved `UNKNOWN` with the fixed
unresolved-terminal-truth error and mints no proof.

Each B3B invocation uses the real read-only verifier over the same-process
strict durable authorization/outcome pair and a counting source that delegates
exactly one authorization read, one outcome read, and one bounded reconciliation
history read. Value-equal before/after snapshots cover the prefix-3 checkpoints,
manifest, DomainJob and lease, requested attempt, semantic projection, and
provider authorization/outcome/history. The C4B2 `UNKNOWN` remains unchanged.
The C4B3A service disposition `appended` and durable observation state
`rejected` are checked independently.

The prerequisite chain still uses only its bounded in-memory fixture stubs: 06G
has one authorized spawn call (the replay makes none); 06H has one UNKNOWN spawn
call and one separate reconcile-only stub call. Those calls precede or perform
the existing C4B2/C4B3A writes. The B3B proof invocations add no provider call,
spawn, reconcile-only stub query, write, observation, child DomainJob,
sequence-4 checkpoint, or additional Prefect scheduling. Proofs, capabilities,
and full records stay in the task process. The Prefect flow result exposes only
the fixed seven-string classification/identifier tuple. No production effect or
execution authority is established.

## C4C1 inventory disposition

C4C1 inventory verification is deferred. The existing genuine 06G/06H C4A path
commits a two-unit descriptor and requests terminal truth for ordinal 1 only.
C4C1 requires one genuine terminal proof for every descriptor unit, so that
proof cannot form a complete inventory. The current fixture has no clean
one-unit committed descriptor path. Building a new manifest/descriptor fixture
or dispatching ordinal 2 would add a separate construction path or another
bounded provider effect; neither is part of this characterization. This
disposition is specific to the existing fixture and does not claim that a
one-unit descriptor is impossible under every valid manifest.

Under the frozen C4C1 contract, a future `rejected_units` inventory blocks
successful SPAWN eligibility. This slice does not mint an inventory or claim
that eligibility result.

## Validation and gate

On an independent Ubuntu 24.04 checkout with separate Git metadata and an
external virtual environment, the focused Linux selection passed **42 tests**
in 129.44 seconds against implementation commit
`c597e879683db74b5a9193755916c2f99ddc5035`. It covered the frozen
06A/06B/06C boundaries, the real 06G and 06H loopback Prefect paths, and the
focused C4B3B proof suite. Independent Codex review of that implementation
commit passed with no actionable findings. No full suite was run locally;
exact-head `v3-characterization`, `focused-tests`, and `full-suite` hosted CI
remain required. No V2 or production behavior change is included in this
record.
