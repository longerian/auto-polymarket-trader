# V3-09A6 typed retrieval-evidence contract

**Disposition:** `FOUNDATION`; a synthetic, in-memory contract module in the V3-09A milestone row (L-014). It does not complete V3-09A, capture real retrievals, or feed research/replay.

## Scope and rollback

Three new files on this slice branch: `trader/application/candidate_retrieval_evidence_contract.py`, `tests/test_v3_candidate_retrieval_evidence_contract.py`, and this note. No existing-file changes; no V2, store, config, CI, workflow, or `data/` changes; no migration (rollback = delete the three files).

## Design

One retrieval artifact is a frozen-slots `RetrievalArtifact` typed as (source, retrieved_at, content, sha256): `source` must be a member of the pinned `RETRIEVAL_SOURCES` vocabulary; `retrieved_at` must be an aware `datetime` with `tzinfo is UTC` (naive and non-UTC offsets are rejected); `content` is strictly decoded text; `sha256` is a 64-hex digest computed by this contract and pinned to the record, never accepted from a caller. `RetrievalEvidenceContract.collect(source, retrieved_at, content_bytes)` is the trust boundary where bytes are consumed: the bytes are decoded strictly UTF-8, with BOM-prefixed and surrogate-carrying encodings rejected; the sha256 digest is computed from the raw bytes and compared against already-collected digests. Each admission or rejection is one typed `RetrievalEvidenceRecord` (ADMITTED carries the artifact and no reason; REJECTED carries no artifact and exactly one fixed-text reason from the pinned vocabulary, never echoing bytes or inputs). The container rejects duplicate digests (one fixed-text reason) and `records()` returns the collected artifacts ordered by (retrieved_at, digest). Wrong input types raise `ValueError`/`TypeError` before any work. The contract version constant and source vocabulary are pinned; the module imports no V2 or production store paths.

## Trust limits

The digest proves bytewise content identity only. It authenticates nothing about the producer, the retrieval transport, or the time the artifact was actually fetched (the caller asserts `retrieved_at`). Duplicate rejection is per-container instance only; there is no cross-container or persisted uniqueness. The decoded text is not parsed, classified, or joined to candidates, decisions, or research results. Everything is synthetic and in-memory only.

## Gaps

Real retrieval capture and provenance; pinning retrieved_at to a trusted clock; persistence or store integration; JSON round-tripping and duplicate-JSON-key rejection at a serialization boundary; joining artifacts into frozen-context research replay (V3-09B); the model/fallback/session/feature/retrieval fact families. Harness² (H2) remains PLANNED/HOLD.
