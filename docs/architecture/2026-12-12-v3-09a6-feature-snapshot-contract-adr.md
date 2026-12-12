# V3-09A6 typed feature snapshot contract

**Disposition:** `FOUNDATION`; a purely in-memory synthetic contract module in the V3-09A milestone row (L-014). It does not complete V3-09A, add a feature capture path, or perform research replay.

## Scope and rollback

Three new files on this slice branch: `trader/application/candidate_feature_snapshot_contract.py`, `tests/test_v3_candidate_feature_snapshot_contract.py`, and this note. No existing-file changes; no V2, store, config, CI, workflow, or `data/` changes; no migration (rollback = delete the three files).

## Design

`FeatureSnapshotContract` is a frozen slots dataclass binding one market_id, one captured_at instant, one `fields` frozenset constrained to the pinned vocabulary, and one int-valued `feature_values` mapping; `__post_init__` rejects every contradictory shape (non-string ids, non-frozenset fields, vocabulary escapes, missing required fields, bool-or-non-int feature values). `render_feature_snapshot_document` produces one canonical-JSON document (sorted keys, tight separators, `ensure_ascii`) from the pinned vocabulary only. `decode_feature_snapshot_document` is strict at the byte boundary: non-bytes input raises `TypeError`; non-UTF-8, unpaired surrogates, duplicate JSON keys at any nesting (object_pairs hook), and any float value (parse hook) are each one typed `REJECTED` outcome, as are a non-object document, an unknown field, a missing required field, and a drifted schema version. `check_market_attribution` compares one contract's market_id against one expected market by exact string equality — exact attribution, not provenance — accepting or rejecting with one fixed-text reason. Every reason is a pinned constant; none echoes bytes, fields, or market ids.

## Trust limits

The contract authenticates nothing: the market_id binding is attribution material asserted by the producer, and a coherently forged document with the pinned schema version and expected market_id decodes as ACCEPTED. Attribution equality proves only identity match, not that the snapshot bytes are the real feature state of that market. All validation is in-memory and synthetic; nothing is stored, sealed, verified, or replayed, and this module imports no V2 production path.

## Gaps

Real feature capture and real market-attributed snapshot production; store sealing/verification of rendered documents (a 09A1/09A2 integration remains unbuilt); float-valued feature support (rejected by pinned v1); event_id semantics (in the vocabulary, required nowhere); research replay itself (V3-09B evaluation). Harness² (H2) remains PLANNED/HOLD.
