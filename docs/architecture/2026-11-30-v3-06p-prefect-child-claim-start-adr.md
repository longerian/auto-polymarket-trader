# V3-06P: Prefect registered-child claim and START characterization

- Date: 2026-11-30
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base v3 SHA: 5b705c6df1ad531006f6c76288e370e9ada31fd0
- Scope: fixture-only extension of the single combined 06N/06O Prefect lifecycle
- Production disposition: none; D4C3 and D4C4 application entries and contracts remain unchanged

## Decision

Continue the existing 06N/06O one-cycle loopback Prefect scenario. Within its existing lifecycle, the genuine sequence-4 C4A/B/C/C4C2 completion and exact replay, complete source evidence, two strictly published child inputs, D4C2 registration, and exact registration replay are reused unchanged.

The scenario selects exactly ordinal 1 by its canonical binding and child ID. It calls the unchanged D4C3 application entry with an explicit synthetic UTC claim time, attempt 0, lease owner/token/until, and a command idempotency key. It then repeats that exact claim request and verifies EXACT_REPLAY with no extra writes. A D4C4 START with a wrong token is rejected by the existing kernel with the fixed value-free rejection; job, event, and binding snapshots stay unchanged. The same named child is then started using the current persisted claim token, attempt, and lease with its own independent command key and explicit UTC request time. Repeating that exact request returns EXACT_REPLAY without another event.

The final durable state proves one SCHEDULED → CLAIMED → RUNNING chain for ordinal 1, exactly one claim and one START event, request-bound started_at, and unchanged attempt and lease facts. Ordinal 2 remains exactly SCHEDULED with no transition event. The registration order, both immutable v14 bindings, publication evidence, parent job and event chain, and complete sequence-4 checkpoint prefix remain intact.

## Prefect result and independent read

The Prefect result carries only the pre-existing fixed registration classifications and two synthetic child IDs, plus fixed claim/replay/rejection/start classifications. It carries no claim token, command, lease value, source, path, proof object, payload, binding row, event, or input content.

The existing separate SQLite subprocess reader is retained and sent its embedded program over stdin (python -), with only the isolated store path and two synthetic child IDs in argv. It opens SQLite read-only with mode=ro and query_only. It rechecks ordered binding identities and content digests, the selected child's exact two-event claim/START chain and current RUNNING projection, and the sibling's unchanged SCHEDULED projection with zero events. It compares the START time to the persisted command's occurred_at, checks that claim/start use the same token without returning it, and confirms attempt and lease continuity. It emits only synthetic IDs, fixed event classifications, ordinals, registration time, and aggregate row counts.

The existing in-process strict Prefect reader continues to verify parent facts, the source checkpoint chain through sequence 4, no sequence-5 row, and no extra provider call.

## Boundaries

This is a fixture characterization only. It adds no production module or runtime authority and changes no D4C3/D4C4 contract, schema, migration, queue selection, due scheduling, lease renewal/reclaim, retry, provider, Agent, child completion/result handling, parent terminality, collector, V2, live database/data, cron, strategy, research, risk, approval, or trading behavior. It creates no second full loopback Prefect lifecycle. The existing 06A–O acceptance evidence remains preserved.

## Implementation and review

Claude Code was invoked first from the isolated feature branch using the operator-configured provider. It returned HTTP 429 with an explicit five-hour quota exhaustion before editing. A process check found no remaining Claude process and the isolated checkout was clean, so Codex used the fallback implementation authority in the handoff.

- Implementation author: Codex (quota fallback)
- Implementation commits: see PR #599 history (fixture scenario, evidence-comment correction, and closed import-allowlist update)
- Independent Codex review: **PASS**; the complete scoped diff was checked, including unchanged production boundaries, the corrected combined-path evidence comment, and the exact four-module V3-06P import allowlist
- Exact-head Linux CI: required checks are tracked on [PR #599](https://github.com/longerian/auto-polymarket-trader/pull/599); merge remains gated on focused-tests, v3-characterization, and full-suite all passing for the final PR head

## Validation

Local validation on the isolated Linux checkout passed: the focused D4C3/D4C4, combined 06N/06O/06P, Prefect import/scope regression set completed with **101 passed, 2 skipped** in 158.42 seconds. The two fixture-boundary tests added to that selection after the first CI run then passed (**2 passed**). The combined scenario also passed standalone in 30.34 seconds and continues to use the existing single Prefect lifecycle. Ruff, py_compile, the embedded stdin reader's compile check, and `git diff --check` passed. The primary workspace and its unrelated modified fixture were not changed.

CI run #1421 on the preceding PR head passed `v3-characterization`; `full-suite` reported 9,225 passed, 70 skipped, and two fixture-boundary failures because the frozen import allowlists did not yet include the four D4C3/D4C4 modules called by V3-06P. The scoped test change now adds exactly those four module paths to both closed allowlists, and both affected tests pass locally. Exact-head CI must rerun `focused-tests`, `v3-characterization`, and `full-suite` on the final PR head; merge requires all three green and Codex review PASS.
