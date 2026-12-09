# V3-09A2 decision evidence store (offline write-once CAS foundation)

**Disposition:** `FOUNDATION`, second step of the V3-09A milestone row in the
[V3 implementation plan](2026-09-02-v3-implementation-plan.md) §4.7 (L-014). It does not
complete V3-09A, L-014, producer capture, or replay execution.

## Scope

New `trader/decision_evidence_store.py` plus its frozen synthetic test, this ADR, and
additive `trader/decision_evidence.py` edits adding both 09A1 adapters: the
canonical-payload serializer (`canonical_decision_evidence_payload`) and the strict
trust-boundary decoder (`decode_decision_evidence_payload`; exact constructors plus a
byte-for-byte re-encode). No caller, export, config, CI, DB, or V2 behavior changes.

## Protocol

Offline storage over one caller-designated dedicated root: a `DecisionEvidenceStore(root)` writer,
a read-only `DecisionEvidenceStoreReader(root)` verifier, and the caller's exact
`DecisionEvidenceReference` (identity plus digest) per submit. Per identity key `k = SHA-256` of
the canonical identity rendering (a storage selector, never an evidence digest), a positive answer
requires both facts: `objects/<k>/<digest>` (the immutable canonical payload under the one 09A1
envelope digest) and `claims/<k>/active` (the immutable claim binding identity to digest). The
conflict transition renames the claim to `claims/<k>/poisoned`; nothing is overwritten. `staging/`
holds per-attempt temp files; one permanent `writer.lock` serializes writers per root.

An identity is absent (neither fact directory exists — the only publishable state), active (both
facts verifying), poisoned, or partial (anything else; terminal, never finished or repaired). A
remaining objects tree bars creating a claim; a remaining claim directory (empty included) bars
payloads — losing either fact never restores authority.

Submit strict-decodes its own canonical payload against the exact reference before touching the
root, stages and fsyncs both files, and links the object strictly before the claim: a crash before
the first durable reservation leaves an absent identity, between reservation and claim link a
terminal partial, after the claim link a committed identity whose retries verify idempotently.
Failure before the poison rename promises nothing; after it the identity stays poisoned, the
challenger's verified bytes kept under their own digest as a diagnostic, never copied anywhere.
On Windows a plain reader briefly holding `active` open only delays the rename — the sole retried
failure (a sharing violation slept through under the already-held writer lock); every other
rename failure fails closed at once.

## Trust and durability scope

Reads verify the state, strict-decode claim and payload through the same 09A1 constructors, and
check the exact reference. Managed paths must be real directories — static symlinks and Windows
junctions are rejected on read and write traversal, including the root before every writer-lock
acquisition — and only `FileNotFoundError` means absence; every other I/O failure becomes a fixed
safe error echoing no bytes, identifiers, or paths. Undetectable: coordinated rollback or deletion
of both fact families together (no external witness). Out of scope: hardware failure beyond hash
detection, privileged malice, the swap TOCTOU window, reflective bypasses, multiple hosts or
volumes; directory fsync is best-effort where unavailable.

## Replay readiness

`assess_replay_readiness(reference, mode)` verifies through `read` first; failed verification is
NON_REPLAYABLE with the failure as the missing requirement. Both modes (`DETERMINISTIC_STRATEGY`,
`FROZEN_CONTEXT_RESEARCH`) need every mode-core bound fact for PARTIAL; contract version 1 has
**no path to FULL** — the §4.7 producer-capture facts do not exist. Content bytes are never
parsed; missing facts stay observable independently of any decision.

## Next dependencies (later work)

Producer capture at each consumption point; the deterministic replay runner consuming verified
records plus external expected references; replay-backed evaluation and baseline advancement
under L-015; backup acceptance, retention, and migration drills.
