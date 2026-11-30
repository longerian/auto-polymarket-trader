# V3-06O: Prefect atomic child registration characterization

- Date: 2026-11-29
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base `v3` SHA: `6b7274c810cb4ef0f266b748c476a804fe8755c3`
- Scope: one fixture-only loopback Prefect lifecycle shared by the combined 06N/06O characterization, its focused test/readback, and this ADR
- Production disposition: none; the frozen D4C2 application and persistence contracts are called unchanged

## Decision

Add one accepted V3-06O mode to the existing 06A loopback Prefect lifecycle, exercised through the existing 06N Prefect test as one combined characterization: the single one-cycle loopback API/Runner startup runs the O port path, which already executes the complete 06N publication sequence before the D4C2 registration steps, so the 06N publication and 06O registration acceptance facts share one lifecycle and no separate 06O lifecycle or test invocation exists. Reuse the genuine 06N two-unit synthetic C4A/B/C/C4C2 sequence-4 completion and exact replay, fixed running parent, original claim/attempt facts, strict UTC registration fence, and matching d4c1 policy candidates. The scenario uses its own fresh private POSIX input-content root beneath its isolated temporary state root.

Within the same task process, the existing D4B2B2B publisher first commits exactly the preselected ordinal 1. The real `register_sidecar_child_jobs` D4C2 entry then receives that genuine completion, exact durable parent snapshot, freshly derived d4c1 policy, initialized root, and authorization copied from the existing test-owned claim tuple. Its existing read-only publication verifier returns the fixed typed missing-sibling rejection. Before/after counts prove the `jobs`, parent event, and v14 binding state is unchanged.

The scenario then commits ordinal 2 through the same publisher, strictly resolves both canonical contents, and calls the unchanged D4C2 entry with the same genuine inputs. It checks `REGISTERED`, canonical two-unit order, exactly two initially scheduled child jobs, byte-identical policy candidate snapshots and fingerprints in the v14 binding rows, and exact job repository readbacks. It calls D4C2 once more with the identical request and proves `EXACT_REPLAY`, equal durable child and binding snapshots/identities, the same original `registered_at`, and unchanged job/event/binding counts. The parent event chain and complete sequence-4 checkpoint head are independently re-read unchanged; no sequence-5 row is produced.

## Safe Prefect boundary and independent read

The Prefect result adds only the fixed `registered` and `exact_replay` classifications plus the two synthetic child-job identifiers. It does not carry the claim token, source object, content bytes, content root path, input refs/digests, publication records, registration receipt, or binding evidence.

A separate test-owned subprocess opens the same isolated V3 SQLite store through a `mode=ro` URI and `query_only`. Its embedded reader program is delivered over stdin (`python -`, the transport the shared 05F child-spawn helper pins), never as a single `-c` argv element capped by `MAX_ARG_STRLEN`; only the store path and the two synthetic child-job identifiers travel as argv. It independently checks the complete two-row v14 binding set in ordinal order, matching child jobs and their canonical initial snapshots, blob digests, original shared registration time, zero child transition events, and exact table counts. It returns only the ordinals, synthetic child/binding identifiers, timestamp, and counts. The existing strict Prefect reader continues to prove the unchanged parent, event-derived job snapshot, and four-row sequence-4 prefix.

## Boundaries

This is characterization only. It changes no production module, D4C2 contract, schema, migration, scheduler, due selection, queue, child lifecycle, provider, collector, parent terminality, V2, live DB/data, cron, strategy, risk, research, approval, or trading behavior. It performs no child claim, run, renewal, sequence-5 append, collector action, or parent finish. The existing 06A–M no-registration assertions remain unchanged; only the one combined 06N/06O lifecycle expects its own two child jobs and bindings.

## Implementation and review

Claude Code was invoked first from the isolated branch checkout with the operator-configured GLM. It explicitly reported its five-hour quota exhausted (`429`) before editing, so Codex implemented the initial fixture/test/ADR change under the pre-authorized fallback. Independent Codex review passed for implementation commit `2b14abffcae602a3aa6c46d9e4791742f5427e8e` against base `6b7274c810cb4ef0f266b748c476a804fe8755c3`. Subsequent same-head CI found the embedded reader still used capped `-c` argv transport and the focused job hit its 35-minute limit. After the stated quota reset, Claude Code applied the scoped correction in this checkout: stdin reader transport and one shared 06N/06O Prefect lifecycle. Independent Codex review passed for corrected implementation commit `a53db3f8301774353cb3708d18edd882755abed6` against `ae96bc10b350ff5ded771f1f52f83eeefedb6a96`, with no required changes.

## Validation

On Ubuntu 24.04 / Python 3.12.3 with the declared Prefect extra installed outside the checkout:

- The precise stdin-transport guard, combined 06N/06O Prefect scenario, and five adapter / fixture boundary checks passed: `7 passed in 44.75s` (wall clock `45.68s`).
- Ruff passed on both changed Python files.
- `py_compile` passed on both changed Python files.
- `git diff --check` passed.
- The corrected focused collection contains 580 cases, matching the prior 06N-only collection. It shares the existing 06N loopback API/Runner startup with 06O instead of adding another scenario lifecycle.

Same-head CI run `46344382796` for `a53db3f8301774353cb3708d18edd882755abed6` passed all three required checks: `v3-characterization`; `focused-tests` with 580 passed in `33m26s` (the configured 35-minute budget leaves `1m34s`); and `full-suite` with 9,227 passed and 70 skipped in `34m09s` (the configured 40-minute budget leaves `5m51s`). The first full-suite attempt timed out at 78%; retrying only that job on the same head completed successfully. The earlier pre-correction run `46266319647` is historical: it was cancelled during focused tests and failed the full suite because the strict reader still used `-c`; both issues are corrected above.
