# V3-06O: Prefect atomic child registration characterization

- Date: 2026-11-29
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base `v3` SHA: `6b7274c810cb4ef0f266b748c476a804fe8755c3`
- Scope: one fixture-only loopback Prefect lifecycle, its focused test/readback, and this ADR
- Production disposition: none; the frozen D4C2 application and persistence contracts are called unchanged

## Decision

Add one accepted V3-06O mode to the existing 06A loopback Prefect lifecycle. Reuse the genuine 06N two-unit synthetic C4A/B/C/C4C2 sequence-4 completion and exact replay, fixed running parent, original claim/attempt facts, strict UTC registration fence, and matching d4c1 policy candidates. The scenario uses its own fresh private POSIX input-content root beneath its isolated temporary state root.

Within the same task process, the existing D4B2B2B publisher first commits exactly the preselected ordinal 1. The real `register_sidecar_child_jobs` D4C2 entry then receives that genuine completion, exact durable parent snapshot, freshly derived d4c1 policy, initialized root, and authorization copied from the existing test-owned claim tuple. Its existing read-only publication verifier returns the fixed typed missing-sibling rejection. Before/after counts prove the `jobs`, parent event, and v14 binding state is unchanged.

The scenario then commits ordinal 2 through the same publisher, strictly resolves both canonical contents, and calls the unchanged D4C2 entry with the same genuine inputs. It checks `REGISTERED`, canonical two-unit order, exactly two initially scheduled child jobs, byte-identical policy candidate snapshots and fingerprints in the v14 binding rows, and exact job repository readbacks. It calls D4C2 once more with the identical request and proves `EXACT_REPLAY`, equal durable child and binding snapshots/identities, the same original `registered_at`, and unchanged job/event/binding counts. The parent event chain and complete sequence-4 checkpoint head are independently re-read unchanged; no sequence-5 row is produced.

## Safe Prefect boundary and independent read

The Prefect result adds only the fixed `registered` and `exact_replay` classifications plus the two synthetic child-job identifiers. It does not carry the claim token, source object, content bytes, content root path, input refs/digests, publication records, registration receipt, or binding evidence.

A separate test-owned subprocess opens the same isolated V3 SQLite store through a `mode=ro` URI and `query_only`. It independently checks the complete two-row v14 binding set in ordinal order, matching child jobs and their canonical initial snapshots, blob digests, original shared registration time, zero child transition events, and exact table counts. It returns only the ordinals, synthetic child/binding identifiers, timestamp, and counts. The existing strict Prefect reader continues to prove the unchanged parent, event-derived job snapshot, and four-row sequence-4 prefix.

## Boundaries

This is characterization only. It changes no production module, D4C2 contract, schema, migration, scheduler, due selection, queue, child lifecycle, provider, collector, parent terminality, V2, live DB/data, cron, strategy, risk, research, approval, or trading behavior. It performs no child claim, run, renewal, sequence-5 append, collector action, or parent finish. The existing 06A–N no-registration assertions remain unchanged; only the new 06O mode expects its own two child jobs and bindings.

## Implementation and review

Claude Code was invoked from the isolated branch checkout with the operator-configured GLM. It explicitly reported the five-hour quota exhausted (`429`) before editing; that unique process exited without changing files. Under the pre-authorized fallback, Codex implemented the scoped fixture/test/ADR changes in the same independent clone. Independent Codex review returned PASS for implementation commit `2b14abffcae602a3aa6c46d9e4791742f5427e8e` against base `6b7274c810cb4ef0f266b748c476a804fe8755c3`, with no required changes. The reviewer checked the complete diff and validation evidence read-only.

## Validation

On Ubuntu 24.04 / Python 3.12.3 with the declared Prefect extra installed outside the checkout:

- The focused Linux run passed all six cases (the 06O one-cycle Prefect scenario plus adapter-signature, repo-open allowlist, and fixture-boundary checks): `6 passed in 63.48s`.
- Ruff passed on both changed Python files.
- `py_compile` passed for both changed Python files.
- `git diff --cached --check` passed.

No broad local suite was run.
