# V3-04V3d4c5b source-bound AgentTask binding evidence

- Status: **FROZEN CODEX ADR — implementation authorized within this boundary**
- Date: 2026-10-21
- Parent / semantic ledger: #143 / #181, V3-04V3d4c5b
- Prerequisite finding: [V3-04V3d4c5a source-bound AgentTask projection ADR](2026-10-21-v3-04v3d4c5a-source-bound-agent-task-projection-adr.md)

## Decision

V3-04V3d4c5a correctly stopped: the durable started-child evidence does not retain enough of the original AgentTask business inputs to reproduce its existing task-spec digest. The missing values are present together in the genuine c2a PREPARE assembly while the original routed tasks are still in memory. This slice captures those exact values as additive, versioned, immutable evidence at the point where the genuine PREPARE manifest is first accepted, then exposes strict read-only verification of that evidence and its downstream lineage.

This slice does **not** implement or authorize AgentTask projection. The previous feasibility-stop ADR remains an accurate finding about the existing post-child evidence and is retained unchanged.

## Authorized boundary

For every task in a genuine ready PREPARE work item, publish the exact original:

- `task_id` and `subject_id`;
- ordered `input_refs`, each exact `ref` and `sha256`;
- `created_at`, `decision_cutoff`, and `deadline`;
- original `invocation_id` and `code_revision`;
- route id and route fingerprint; and
- existing `task_spec_sha256`.

The evidence must be derived from the genuine c2a assembly result and exact routed task object, bound to its canonical work-plan bytes/digest, manifest and work item, candidate/source, packet role and digest, and active V2a route snapshot. Publish it atomically with the first acceptance of that exact manifest in the isolated V3 store. Add one versioned additive persistence generation; do not alter existing manifest payloads or meanings. Provide strict, read-only decoding and verification that follows the existing durable lineage through c4a unit, d3b child-input publication, d4b2b2b publication, and d4c2 child registration, proving exact one-to-one identity and field agreement wherever each predecessor contract carries the relevant binding. A missing, malformed, ambiguous, partial, reordered, cross-wired, or mismatched link fails closed.

Preserve the original invocation provenance byte-for-byte. Recompute the existing task-spec digest only from the exact evidence fields and registered route fingerprint to verify the original digest; never create a fresh invocation, substitute caller values, or change the digest schema. This verification is evidence validation only and constructs no AgentTask.

## Publication, replay, and legacy rules

The evidence publication entrypoint accepts only the exact genuine PREPARE assembly result after the existing private capability validation. The store transaction must atomically make the first manifest acceptance and the complete evidence batch durable. If either write fails, neither becomes visible. The existing manifest-only acceptance API and its semantics remain unchanged for existing callers.

An exact retry after an unknown commit outcome may return success only when both the exact manifest and the exact complete evidence batch already exist and strictly verify. If a manifest already exists without this evidence generation, reject; do not add evidence later, even if a caller presents a plausible assembly result. Existing and legacy rows remain evidence-missing and fail closed. No migration/backfill may infer evidence from hashes, plan references, current route configuration, or child records. The new migration is additive and creates no evidence rows for old manifests.

The strict reader must prove the evidence batch's canonical bytes and digest, unique task identities and fixed role order, task-spec digest recomputation, exact manifest/work-plan binding, and downstream references against the existing d4b2b2b publication and d4c2 registration records. It may report a typed verified evidence value; it may not project, route, execute, claim, or mutate any task or child.

## Explicit exclusions

No AgentTask projection; Gateway/backend/provider calls; Agent invocation or result; child completion; scheduler, runtime, retry, lease, or due-selection behavior; changes to V2a routing policy or predecessor proof meanings; V2/live database or `data/`; strategy, research, risk, approval, or trading behavior. Do not inspect or modify `data/` or `data/trader.db`. No CLI/UI/cron, Product Control, Prefect, or production execution call site. Keep `trader.application` lazy and use only the explicit isolated V3 store.

## Acceptance criteria

1. The genuine c2a assembly result carries or yields an immutable versioned evidence batch from the exact original routed task objects. The batch includes every field listed above without caller reconstruction, and its canonical bytes/digest bind the exact work plan and manifest.
2. New evidence and first manifest acceptance commit atomically under one `BEGIN IMMEDIATE` transaction after the same strict occurrence, parent, intent, lease, and acceptance checks as the existing C1 path. Existing manifest-only API behavior is unchanged. Exact retry requires both matching facts; legacy manifest-only replay rejects without backfill.
3. Strict decoding revalidates schema/version, canonical encoding, digest, complete task count, unique ids, fixed Judge A/B role order, input-ref order, UTC timestamps, route identity, and the original task-spec digest over the exact stored values. All invalid states fail closed with fixed, secret-safe typed errors.
4. Read-only lineage verification requires exact equality and cardinality across PREPARE source/work plan, c4a unit, d3b child input, d4b2b2b publication, and d4c2 registration wherever those contracts carry the link. It proves that persisted bindings are the original ones and does not treat matching content hashes alone as sufficient source authority. If a required association cannot be established under a predecessor contract, stop and name the exact missing association; do not weaken the proof.
5. Add isolated `tmp_path` tests for atomic success/rollback, exact retry, unknown-commit resolution, legacy manifest-only rejection, migration from the supported prior schema with zero retroactive rows, field/digest tampering, absent/duplicate/reordered/cross-wired lineage, corrupt predecessor rows, and read-only behavior. Never open the live DB. No tests are run outside isolated stores.
6. Run affected focused PREPARE, manifest, c4a/d3b/d4b/d4c persistence tests, the full V3 suite, characterization, Ruff, compile/scope and diff checks. No Agent eval is applicable because this slice never calls an Agent. Require exact PR-head Linux `focused-tests`, `v3-characterization`, and `full-suite` checks.
7. Claude Code CLI implements and revises within this ADR. Codex independently reviews the exact final PR head and explicitly records review PASS. Merge only into `v3` after review PASS and required CI green. After merge, update #143/#181 consumed/unconsumed ledgers, fast-forward the clean primary `v3`, and safely clean the feature branch/worktree without touching live data.

## Ownership

Codex owns this frozen design, scope, safety boundaries, acceptance criteria, and independent review. Claude Code CLI owns concrete implementation and revisions only within this boundary. No self-approval.
