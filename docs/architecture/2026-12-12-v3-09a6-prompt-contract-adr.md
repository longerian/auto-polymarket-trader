# V3-09A6 pinned PROMPT evidence-contract vocabulary for the candidate-action profile

**Disposition:** `FOUNDATION`; a pure in-memory typed vocabulary and binding check in the V3-09A milestone row (L-014). It does not complete V3-09A, add a PROMPT capture path, seal or store any evidence, or perform replay.

## Scope and rollback

Three new files on this slice branch: `trader/application/candidate_action_prompt_contract.py`, `tests/test_v3_candidate_action_prompt_contract.py`, and this note. No existing-file changes; no V2, store, config, CI, workflow, or `data/` changes; no migration (rollback = delete the three files).

## Design

`PromptArtifact` is a frozen/slots descriptor binding exactly the PROMPT role, the pinned artifact ref `candidate-action-prompt-v1`, the prompt bytes, and the exact UTC recorded instant. The bytes pass one strict decode at the construction trust boundary: exact `bytes` type, strict UTF-8 (non-UTF-8 and encoded surrogate identities rejected by the codec), one JSON object with no duplicate keys at any nesting, and a byte-for-byte canonical re-rendering (sorted keys, compact separators) so exactly one rendering is accepted. The content digest is validated against the artifact SHA-256 at construction, mirroring 09A1's item binding. `bind_prompt_to_decision_identity(prompt, identity)` consumes the 09A1 `DecisionIdentity` (the exact decision_id/code_revision/consumed_at shape a `DecisionEvidenceReference` carries) and returns one typed `PromptBinding`: `BOUND` with no reasons when the recorded instant is at or before the consumption instant, otherwise `REJECTED` with fixed-text reasons that never echo bytes, digests, or inputs. Non-`PromptArtifact`/non-`DecisionIdentity` inputs raise `ValueError` before any work. Pinned constants (`PROMPT_CONTRACT_VERSION`, the artifact ref, the one-role frozenset) are module-level and decoupled from the 09A3 capture profile.

## Trust limits

The binding authenticates nothing about the producer: it checks structural shape and temporal order only. The descriptor is not sealed into any envelope and confers no readiness, replayability, or execution authority; a caller-supplied digest is validated against the exact bytes, not against any store. A `BOUND` verdict proves only that one well-formed, pinned prompt descriptor could attach to that identity shape at that instant — the actual capture, sealing, storage, and verification of PROMPT evidence remain separate, unbuilt slices. Everything is synthetic and in-memory; nothing is read from or written to any store.

## Gaps

PROMPT capture at the decision consumption point (sealing the prompt into the 09A1 envelope and submitting through 09A2); integrating this vocabulary into the 09A3 capture and the 09A5 frozen-context assessment so the recorded prompt upgrades the frozen-context grade; model/fallback/session/feature/retrieval fact families from `FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS`; frozen-context research replay itself (V3-09B evaluation). Harness² (H2) remains PLANNED/HOLD.
