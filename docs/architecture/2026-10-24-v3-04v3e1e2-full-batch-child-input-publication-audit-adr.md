# V3-04V3e1e2 full-batch child-input publication audit

Status: **FROZEN CODEX PLAN — implementation pending**  
Date: 2026-10-24  
Parent / semantic ledger: #143 / #181  
Base and sole merge target: `v3` at `17600ecb6ecc3b6a40ba66a3ad2fda13bc41ff93`  
Predecessor: V3-04V3e1e1 / PR #468, exact-head review PASS and required CI green  
Plan, module/safety boundaries, acceptance criteria, and independent exact-head review: Codex  
Concrete implementation and review fixes: Claude Code, operator-configured model

## Decision

**GO, explicit full-batch opt-in observation.** Build on e1e1's proven selected-unit capability with a clearly named, separate audit entry point for one explicitly supplied isolated POSIX private root. Do not reinterpret or extend e1e1's existing root-only request rejection, and preserve its no-selector and selected-unit call/result/error contracts exactly.

The new entry point must first produce and validate exactly one existing e1d SQLite read scene: the complete PREPARE/SPAWN inventory, the complete binding batch, and every bound child's current event chain. From that same scene, independently reconstruct for every unit ordinal 1..N its canonical d3b input bytes, ref, digest, source identity, ordinal, and deterministic d4b2b1 publication identity. Do not treat persisted copied binding material, caller-supplied publication values, a c4c2 completion, or a `COMMITTED` enum as trust. Reuse existing derivation and private verifier seams; do not add a decoder or duplicate the protocol.

For N > 0, call the existing unchanged `_verify_private_sidecar_child_input_publication` once per derived unit in deterministic ascending ordinal order, beneath the explicit root, and return one fixed full-batch observed classification only if every call succeeds. Any unit failure returns a fixed value-free rejection with no result, successful prefix, partial count, or per-unit detail. A verified absent/empty binding batch retains existing missing/zero semantics and is never a vacuous full-batch pass; do not probe the root in that case. Divergent present bindings fail before filesystem access.

## Observation scope and limits

SQLite scene acquisition and each POSIX filesystem verification are sequential observations across distinct storage systems. They are not atomic with one another or as a batch. A positive result means only that all DB facts were derived from the same completed, validated e1d scene and that each derived publication independently passed the unchanged verifier during its own later read. It does not prove simultaneous DB/filesystem consistency, post-read currentness, durable cross-storage truth, scheduling, claim/lease authority, Agent/Gateway/provider invocation, execution, success, GREEN, or approval. The result is read-only characterization with no consumer.

The root is an explicit selector only. Apply existing d4b2b1 private-root validation and d4b2b2b no-follow, identity, intent, commit, and temporary-absence checks separately for each unit. Never read a real OpenClaw/production root. Windows and platforms without required descriptor/durability guarantees fail closed through existing behavior. Do not enumerate directories. If the existing seams cannot provide the required same-scene derivation or a full-batch result without weakening/copying a protocol, stop without manufacturing a positive result.

The full-batch observation must not silently switch private-root identities between units. Use the existing d4b2b1 root verification seam to pin the validated root identity for this ordered observation and require the root identity observed across the per-unit verifier calls to remain equal. If the explicit path is swapped to another otherwise-valid private root between units, fail with a fixed value-free root rejection and return no batch result. This identity continuity requirement does not make the sequence atomic: filesystem state can still change between observations and after the final read.

## API and result contract

- Add a distinct, clearly named full-batch audit entry point. Do not add a selector mode to the existing e1e1 root-only API.
- Preserve all e1a–e1e1 no-selector and selected-unit APIs, result values, classifications, and error behavior.
- Accept only the existing occurrence selector plus the explicit root path. Do not accept unit bytes, refs, digests, source payloads, publication IDs, binding records, verifier callbacks, c4c2 completion objects, or stored enum authority.
- Require a complete validated e1d scene before any filesystem call. Derive the full ordered unit set exclusively from that scene.
- Return one fixed full-batch observed classification only for N > 0 and all N verifier calls succeeding. It may expose only already-bounded e1d observations and a bounded unit count; never expose root path, publication IDs, hashes, refs, payloads, records, or exception details.
- Empty/absent batch keeps its established missing/zero result and performs no root access. Any incomplete derivation or per-unit failure has no positive result and no prefix.
- Root/platform/publication and persistence errors remain fixed, value-free, and without cause/context at the public boundary. Hostile port exceptions or unexpected OS failures in the new full-batch entry point raise a fixed typed error with no cause/context, never an e1d fail-visible observation or batch result. Existing e1d classifications for ordinary decoded absence/corruption/unavailability and all existing e1e1 behavior remain unchanged.

## Frozen module and safety boundaries

Allowed changes: this ADR; the existing e1 audit application module only for additive named composition and closed result/error exports; focused e1e2 tests; and an indispensable scope guard. Reuse e1d's single-transaction scene reader, existing scene derivation, d4b2b1 root/identity helpers, and unchanged d4b2b2b verifier. Preserve application/persistence dependency direction, package initialization guards, and all existing contracts.

Forbidden: changes to existing e1e1 API/results/errors; selector semantic widening; a second decoder, content-root reader, filesystem codec, or verifier; root/path protocol changes; SQL/schema/write changes; file creation, write, repair, adoption, lock, cleanup, or delete; directory enumeration; any production caller/result consumer; scheduler/Prefect, CLI/API/UI, Agent/Gateway/provider/runtime-profile, credentials/config, V2/master/production DB, `data/`, strategy/research/risk/approval/trading/execution, or master↔v3 merge.

All tests use only isolated V3 stores and isolated POSIX roots under `tmp_path`. Reject any test path into `data/` or `data/trader.db`. No network, subprocess, Agent, clock, or production action. Resource ceilings remain at most 64 units, the existing per-item verifier read bound, and the existing aggregate publication-byte bound; do not widen any bound.

## Acceptance matrix

1. **Complete positive batch:** multi-unit genuine fixture reconstructs every expected unit from one e1d scene, verifies in ascending ordinal order, and returns one full-batch classification only after all calls pass. Single-unit batch also works.
2. **No vacuous success:** N=0 or verified absent bindings retain the existing missing/zero semantics; root is not probed and no full-batch positive is returned.
3. **No partial positive:** for any later-unit failure after one or more earlier successes, public outcome contains no positive classification, prefix, partial count, or per-unit success detail.
4. **Fail-closed member matrix:** each position can independently be missing, partial, foreign-source, cross-wired, same-byte unfamiliar inode, malformed intent, malformed commit, stale/changed root, temporary residue, or unreadable; none yields full-batch positive. Reuse verifier adversarial coverage where possible and add composition-level cases.
5. **Platform / hostile failures:** Windows/unsupported descriptor platforms and hostile OS/port failures return fixed value-free errors without cause/context and no positive value. A verified root identity change between per-unit checks is a fixed root rejection, with no positive value.
6. **Snapshot and observation order:** prove one SQLite scene precedes the ordered filesystem calls. Characterize possible DB changes after the DB snapshot and filesystem changes between units as separate observations; never claim atomicity or a simultaneous batch.
7. **Bounds and privacy:** enforce N <= 64 and existing per-unit/aggregate byte ceilings. Errors/results/reprs expose no root path, IDs, digests, refs, bytes, exception text, cause, or context.
8. **Regression and scope:** e1e1 behavior is byte-for-byte/API-equivalent in no-selector and selected-unit cases; no V2/live DB, writes, production caller/authority widening, listing, network, or config access. Focused tests, V3 regressions, Ruff/format, compile, diff, package/import, and scope guards pass.

## Validation, review, and merge gate

Claude Code implements only after this ADR is frozen and returns a concise handoff with changed files, focused and regression validation results, diff/scope-check summary, and exact commit SHA. Do not paste full logs or files. Codex independently reviews the exact final head and sends concrete findings to the same Claude session until Codex explicitly records **review PASS**; the implementer cannot self-approve.

Open a PR only to isolated `v3`. The exact PR head must pass Linux `focused-tests`, `v3-characterization`, and `full-suite` within the existing 35-minute full-suite budget. Do not skip tests or widen that budget. Merge only after local validation, exact-head Codex PASS, and all required CI are green. Then update #143/#181 with consumed/unconsumed semantics and review/CI evidence, fast-forward only the clean primary `v3` checkout, and safely remove only this feature worktree/branch after verifying absolute targets. Never touch primary `data/`.

## Still unconsumed

Atomic/durable DB+filesystem truth; currentness after either observation; scheduler, claim/lease, Agent/Gateway/provider/runtime-profile trust; output acceptance/publication/delivery; child success/parent completion; occurrence/global completeness or GREEN; scheduling/dispatch/retries/Prefect/cutover; V2/production; and every strategy/research/risk/approval/trading/execution semantic.
