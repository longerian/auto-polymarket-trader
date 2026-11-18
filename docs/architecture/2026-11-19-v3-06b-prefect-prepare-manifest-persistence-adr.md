# V3-06B — Prefect prepare-manifest persistence vertical slice

- Date: 2026-11-19
- Base: `v3` at `1b2a24f8e9334949f8994ccf69da274637314120` (PR #509 merge)
- Umbrella: #143; semantic-port ledger: #181 L-001
- Scope: fixture-only vertical slice; no production behavior change
- Status: **implementation evidence recorded; Codex review PASS; exact-head hosted CI pending**

## Decision and boundary

Authorize one test-only Prefect vertical slice that extends the V3-06A boundary
from intent issuance to manifest persistence. A dedicated
`daily-review-sidecar-prepare-persist` flow calls exactly one typed port and
nothing else. Inside the test-only fixture it uses the genuine V3 fact
producer, manifest assembler, and existing persistence service — no fakes for
those components — against a freshly initialized isolated V3 SQLite store.

Every verification strictly reopens the persisted manifest from the isolated
V3 store; nothing is asserted from in-memory or Prefect-reported payloads.
The manifest observation exposes only those two safe fields: the manifest ID
and content fingerprint; other V3 projections and the operational marker
remain as specified by the test harness.
The `DomainJob` remains `RUNNING` and otherwise unchanged, the exact
sequence-1 `(prepare, intent)` row remains the sole checkpoint, and no
semantic completion or outcome is inferred from Prefect `COMPLETED`/`FAILED`.

The sole deliberately invalid input is `None`, supplied as the controlled
typed-invalid assembly input for the rejection case; successful-path captures
are deterministic synthetic fixtures processed through the genuine
producer/assembler; `None` is rejected before durable repository mutation.

## Required observations

Each case uses its own temporary Prefect root and isolated V3 store, bounded
`Runner.start(run_once=True)` execution, exact owned-process cleanup, and
fresh read-only readers, preserving the 05F/06A platform and network guards.

| Case | Operational result | Authoritative V3 result |
|---|---|---|
| Single success | One scheduled flow/task completes, calling the typed port once. | Manifest count is exactly one; the manifest is strictly reopened and its safe ID/fingerprint agree between executor observation and independent reader; replay preserves both; DomainJob stays `RUNNING`/unchanged; sequence-1 prepare intent remains the sole checkpoint. |
| Two-cycle replay/idempotence | A second bounded run replays the same typed request; Prefect reports its own second operational completion. | Manifest count remains one with the same ID/fingerprint; no second manifest, checkpoint, or business attempt appears. |
| Typed invalid assembly rejection | The `None` input yields terminal Prefect `FAILED` with no retry. | Manifest count is zero; the store reopens unchanged, proving rejection happened before repository mutation. |

## Explicit exclusions

- PREPARE effect execution and any `completed` checkpoint append.
- Agent/runtime construction, Gateway/OpenClaw involvement, production
  schedule, cadence, deployment, or runtime entrypoint.
- Any V2 `data/` or `data/trader.db` access, migration, copy, or comparison.
- Credentials, repository-root `.env.local`, trading, approval, and risk paths.
- Semantic verification, GREEN, later phases, report delivery, or any V3
  production authority switch (V3-10 remains the sole cutover gate).

## Validation and gate

Factual local evidence only: the five targeted Linux tests passed — both the
06A and 06B fixture-boundary static checks, plus the 06B single success,
two-cycle replay, and typed invalid rejection.

Linux-copy results at this head: the focused CI selection completed with
558 passed in 949.18s, exceeding its 15-minute CI job limit;
`pytest -m v3_characterization` completed with 55 passed and 9220 deselected
in 45.70s; `pytest -q` completed with 9236 passed, 23 skipped, and 16 failed
in 2983.49s. The local full-suite run is not a valid CI result: the copied
Linux checkout lacked Node for 5 dashboard asset tests, its copied Windows
worktree `.git` pointer was invalid for 9 git-metadata tests, and 2 research
schema snapshot/hash checks mismatched. Exact-head hosted CI remains pending
and must establish whether the remaining failures reproduce in the supported
runner; Codex review passed, and the three required exact-head hosted CI
checks remain pending. This ADR records
evidence only; it does not self-approve, and no production claim is made or
implied.
