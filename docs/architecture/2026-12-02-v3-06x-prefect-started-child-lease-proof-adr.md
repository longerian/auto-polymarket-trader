# V3-06X: Prefect started-child lease proof

Status: **Codex implementation takeover after configured GLM quota exhaustion; local validation passed; independent review passed on implementation head; exact-head CI pending**
Date: 2026-12-02
Parent / semantic ledger: #143 / #181
Base and sole merge target: `v3` at `ed88ed667db3999fffbd4980d2a3ec409d4bd447`
Feature branch: `codex/v3-06x-started-child-lease-proof`

## Decision and evidence boundary

Extend the existing 06N–U synthetic Prefect lifecycle by continuing its one exact sequence-4 scene after the original 06R no-intent and 06S never-STARTed sibling reclaim/expiry assertions. On the fixed ordinal-1 registered child, which remains the exact D4C4 `RUNNING` attempt-1 child, use the unchanged D4C6B mint path once to observe its genuine START event head. Then use the unchanged D4C7A registered-child renewal entry with the exact current owner, attempt, and token, a fixed UTC instant inside the live lease, and a legal strict extension.

The one fresh renewal must append exactly one RENEW event and change only the named child's `lease_until`. Status, attempt, owner, token, `started_at`, both registrations and publications, the expired sibling, parent, C5B/C5C evidence, and sequence-4 checkpoint prefix remain unchanged. Replay the identical request with zero writes. A separately keyed request at equality with the renewed lease expiry must raise the existing fixed typed value-free rejection and leave all rows unchanged. Finally, use the existing strict child-chain read to prove the new persisted event head differs from the original mint observation while the immutable original observation retains its value. Do not re-mint or invoke a consumer.

This is fixture characterization only. A stale D4C6B value is observed, not presented to a rejection/acceptance API (none exists). No dispatch, provider/Agent/runtime call, claim/reclaim, acceptance bridge, result handling, parent progression, sequence 5, GREEN, or production authority is established.

## Frozen scope

Change only this ADR, the existing test-owned 06A fixture's 06N–U composition, its Prefect characterization assertions/readback, and the minimum import/scope guard entries. Reuse one Prefect lifecycle and the existing real synthetic source, two publications, complete registration, D4C3/D4C4, C5B/C5C, C5D1, D4C7B/D4C7C, E1D/E1E2, and 06U read-only opener. Do not change implementation modules, schema, CI, timeouts, runtime, provider, dispatch, V2/master, live DB/data, credentials, strategy, or trading behavior. Keep the independent 06V process-interruption case and 06U stdin transport unchanged.

## Acceptance

1. D4C6B mints exactly one observation from the authentic STARTED child through the existing strict proof; no caller-supplied head or lease observation is passed to renewal.
2. D4C7A commits one unchanged-kernel RENEW, exact replay adds zero events, and the old-expiry-equality rejection is typed, fixed-text/value-free, and zero-write.
3. In-process comparisons prove exact child field preservation, one RENEW event, changed persisted strict event head, unchanged old observation, and whole-row isolation for every other job/event/binding/checkpoint/evidence fact. Token values remain in-process only.
4. The final strict readback and 06T/06U audit reflect the one renewed RUNNING chain; original 06R/06S assertions remain present at their original phases, 06U remains independently read-only after writer exit, and 06V remains unchanged.
5. Prefect returns only fixed classifications, bounded counts, and existing synthetic child identifiers. No capability, token, lease detail, proof, path, fingerprint, raw event, or reference crosses its boundary.
6. On an isolated Linux environment, run focused D4C6B/D4C7A, combined 06N–U, 06U, 06V (if affected), relevant scope/stdin/import guards, embedded compilation, Ruff and diff checks. Record the focused-CI elapsed-time estimate. The exact final SHA requires all three Linux CI jobs before merge.

## Implementation and review record

- Claude Code using the configured GLM model could not start implementation: its CLI returned HTTP 429, explicitly reporting the five-hour quota exhausted through 2026-12-03 01:19:40 Asia/Shanghai. No writer process was running. Under the task handoff, Codex took over implementation.
- Implementation author: Codex (quota fallback).
- Linux local validation in the isolated task environment: **351 passed, 3 skipped** across the D4C6B capability, D4C7A renewal, strict chain proof, and prepare/spawn audit suites; combined 06N–U Prefect lifecycle **1 passed**; independent 06V interruption lifecycle **1 passed**; scope/read-only opener guards **35 passed**. Linux `py_compile`, Ruff, and `git diff --check` passed.
- The 06N–U run first exposed that the inherited isolation helper froze the selected RUNNING child even when that child was the named renewal target. The fixture now checks the other child remains unchanged and retains the full-row, event-prefix, and exact one-row/one-event mutation assertions. The final rerun passed.
- Focused-CI elapsed-time estimate: **about 34 minutes**, based on the prior exact-head V3-06V `focused-tests` job (33m53s, CI run 46884714397). The prior `v3-characterization` job took 55s and `full-suite` took 35m42s. Final CI remains required on the exact feature SHA.
- Independent exact-head review: **PASS** for implementation commit `927a1b92667217c406b8cb3ca823eeb1ffad82a8`; no blocking findings. The final review record will also identify the final PR head.
- Exact-head CI and merge: pending.
