# V3-04V3e1e1 single child-input publication audit

Status: **FROZEN CODEX PLAN — implementation pending**  
Date: 2026-10-24  
Parent / semantic ledger: #143 / #181  
Predecessor: V3-04V3e1d / PR #467 merged to isolated `v3` at
`61409691381a81228a018be78a201d99e73e0614`  
Base and sole merge target: `v3` at that exact commit  
Plan, module/safety boundaries, acceptance criteria, and independent exact-head
review: Codex  
Concrete implementation and review fixes: Claude Code, operator-configured
model

## Decision

**GO, one selected unit only.** Extend the existing occurrence-scoped
read-only e1d audit with an opt-in child-input publication check for exactly
one explicitly selected `unit_ordinal` beneath one explicitly supplied
isolated content-root path. Keep the complete e1d PREPARE/SPAWN inventory,
binding-batch reconstruction, and all-child current-chain verification as
the prerequisite. Derive all d4b2b2b verifier inputs anew from that same
validated SQLite read scene; then call the existing strict
`trader.persistence.sidecar_child_input_publication_read._verify_private_sidecar_child_input_publication`
unchanged. Do not perform a full-batch filesystem audit in this PR.

The e1d derivation is sufficient: after the sequence-4 inventory pair has
been rebuilt, `_expected_child_binding_batch` reconstructs the complete d3b
source payload and digest, every unit's canonical d3b input bytes/digest/ref,
and every binding semantic from the occurrence-scoped scene. For the
selected row, derive the deterministic d4b2b1 publication identity using its
freshly derived source digest, ordinal, and input digest through the existing
identity helper. The selected root and ordinal are selectors only. Never use
the caller's selection, persisted binding BLOB/hash/ref, stored `COMMITTED`
enum, or a c4c2 completion object as source truth. A caller-supplied copied
or stale representation cannot become a trust anchor.

The verification order is intentionally **SQLite snapshot first, POSIX
filesystem verification second**. SQLite and the subsequent filesystem
descriptors are different storage systems and do not form one atomic
cross-storage snapshot. A positive result says only that the complete e1d
facts and chains passed in one completed SQLite snapshot and that the exact
derived selected unit's canonical bytes, ownership intent, durable commit
record, target inode, and protocol-temporary absence independently passed
the frozen d4b2b2b read verifier beneath the explicit root during the later
filesystem check. It must not claim that the DB and files matched at one
instant, that publication remains current, or that anything is schedulable,
claimable, leased, executable, successful, GREEN, or authorized. The result
is read-only characterization with no writer consumer.

The d4b2b verifier must first apply d4b2b1 private-root verification. Windows
and any platform lacking the required no-follow descriptor/durability
capabilities fail closed through the existing fixed rejection before unsafe
filesystem verification. Do not add a Windows verifier or inspect a real
content root. A missing shard/publication, partial chain, foreign same-byte
inode, malformed record, or changed root is not positive evidence. The
verifier never lists the directory, so unrelated names are neither proof nor
permission to inspect them.

If any e1d-derived argument cannot be obtained without trusting persisted
copies or weakening/duplicating an existing protocol decoder, publication
identity rule, root verifier, or d4b2b2b record verifier, stop at this ADR and
report the exact missing source fact. Do not manufacture a positive result.

## API and classification

- Preserve the existing no-selector e1d call and every e1a–e1d result and
  classification unchanged.
- Add one opt-in pair to the existing audit entry: an explicit root path and
  one exact built-in positive integer unit ordinal. Supplying neither keeps
  existing behavior; supplying only one is a fixed typed request rejection.
  Do not accept caller bytes, refs, hashes, source payloads, publication ids,
  binding rows, completion results, identity records, or verifier overrides.
- Run the existing one-scene e1d audit first. Only after the complete
  binding batch and every child chain have passed may the requested ordinal
  be resolved against the freshly derived expected batch. It must select
  exactly one derived unit; missing, duplicate, or out-of-range selection is
  a fixed typed rejection/corruption as appropriate, never a partial positive.
- Preserve the original e1d child-chain classification when no unit was
  selected. Add one fixed value-free classification for the selected
  publication proof. Its name and documentation must say selected-unit,
  durable-publication-chain, read-only, and cross-storage/non-atomic scope;
  it may expose only the already bounded e1d observations and selected
  ordinal, never root path, publication id, digest, ref, payload, or records.
- If the verified PREPARE/SPAWN scene proves a verified empty/absent binding
  batch, retain the existing e1d absence observation; do not probe the root
  and do not call it a file conflict. Divergent present bindings remain
  corruption before any filesystem call.
- Normalize persistence/SQLite failures using existing e1d fixed
  read-unavailable/corruption/rejection categories. Preserve the verifier's
  fixed typed root/platform/publication rejection category (or map it only to
  a new fixed value-free category); suppress causes and contexts at the
  public audit boundary. No error/result/repr may carry a path, input value,
  record bytes, SQL/cursor text, exception text, secret, or new identifier.

## Frozen module and safety boundaries

Allowed changes: this ADR; the existing e1 audit application composition and
its additive closed result/error/export definitions; focused e1e1 tests; and
an indispensable scope guard. Reuse the existing e1d one-transaction scene
reader without new SQL or schema. Reuse the existing d4b2b2b private read
verifier, d4b2b1 root validation and publication identity derivation without
changing or copying their protocols. Preserve application/persistence
dependency direction, frozen d3b/c4d1 derivations, e1a–e1d semantics, and
package initialization guards.

Forbidden: a batch filesystem audit; new content-root or publication reader;
new or weakened filesystem codec, path resolver, no-follow/identity/bytes/
durability rule; directory listing or unknown-file handling; file creation,
write, repair, adoption, lock, cleanup, or deletion; SQLite/FS atomicity or
durable-currentness claims; caller-supplied genuine c4c2 completion as
authority; any result consumer; schema/write path; production caller,
scheduler/Prefect, Agent/Gateway/provider/runtime-profile, CLI/API/UI,
credentials/OpenClaw config, V2/master/production DB, `data/`, strategy,
risk, research, approval, trading, execution, or master↔v3 merge.

Tests must use isolated V3 databases under `tmp_path` and isolated POSIX
roots only. Never read real OpenClaw configuration/credentials or inspect
real content roots. Do not relocate, copy over, or touch `data/` or
`data/trader.db`. No network, subprocess, Agent, clock, or production action.

## Acceptance matrix

1. **Independent source derivation:** with genuine isolated e1d scenes,
   independently rebuild source bytes/digest, selected d3b payload/ref/hash,
   and publication identity; mutate copied binding hashes/bytes/refs,
   caller-supplied fake c4c2 completions, or prior `COMMITTED` enum values
   and prove none can yield success.
2. **Single-unit boundary:** require both root and ordinal together; accept
   one exact derived unit only; prove a multi-unit batch still invokes the
   filesystem verifier exactly once for the selected unit. Missing/partial/
   extra/cross-wired binding rows stop before FS. No selected positive is
   returned until all e1d child chains pass.
3. **Durable-chain cases:** verify exact valid intent, canonical bytes,
   stable single-linked target inode, exact commit record, intent digest,
   source/unit/ref/digest/size/nonce/target identity relationships, temporary
   absence, and root identity via the unchanged verifier. Missing or partial
   records and same-byte foreign inode are non-positive.
4. **Filesystem adversaries:** symlinked and hardlinked targets/records,
   noncanonical or wrong-source/wrong-unit intent/commit records, byte or
   identity changes, root swap, and unreadable objects all fail closed
   without mutation. Unrelated names are never listed/read and do not become
   proof. Prefer the predecessor verifier's existing exhaustive tests rather
   than duplicating its protocol internals; add composition-boundary cases.
5. **Platform boundary:** Windows/unsupported descriptor-durability rejects
   before publication filesystem reads; no Windows writer or fallback is
   introduced. Linux CI exercises positive and adversarial isolated roots.
6. **Snapshot semantics:** assert only one SQLite read scene is used to
   derive the selected unit; characterize that later filesystem validation
   is not atomic with that snapshot and phrase the result accordingly. Do not
   imply a simultaneous DB/FS state or future currentness.
7. **Failure privacy and no effects:** inject SQL and FS failures and verify
   fixed category/text, no value leakage/cause/context, and no positive
   failure path. Prove no SQL writes, file writes/repairs/cleanup/deletes,
   directory listing, network, process, Agent, credentials, V2/live DB, or
   protected path access.
8. **Regression/scope:** existing e1a–e1d classifications and tests remain
   unchanged without selectors; focused tests, V3 regressions,
   characterization, Ruff/format, compile, diff, package/import and scope
   guards pass.

## Validation, review, and merge gate

Claude Code implements only after this ADR is committed/frozen and returns a
concise handoff: changed files, focused/regression validation results, diff
and scope-check summary, and exact commit SHA. Do not return full logs/files.
Codex independently reviews the exact final head, sends concrete findings to
the same Claude session, and repeats until Codex records **review PASS**.

Open a PR only to isolated `v3`. Exact PR-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` must all pass within the existing
35-minute full-suite budget; do not skip tests or extend the budget. Merge
only after local validation, exact-head Codex PASS, and required CI. Then
update #143/#181 with consumed and unconsumed semantics and evidence, fast-
forward only the clean primary `v3` checkout, and clean only this feature
worktree/branch after validating the absolute target. The production `data/`
in the primary checkout remains untouched.

## Still unconsumed

Full-batch POSIX file audit; SQLite/filesystem atomicity or durable
cross-storage truth; lifecycle/currentness after either observation;
scheduler, claim, lease, Agent/Gateway/provider/runtime-profile trust; output
association/acceptance/publication/delivery; child success/parent completion;
occurrence/global completeness or GREEN; scheduling/dispatch/retries/
Prefect/cutover; V2/production; and every strategy/research/risk/approval/
trading/execution semantic.
