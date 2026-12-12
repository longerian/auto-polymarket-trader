# V3-09A5 frozen-context research readiness for candidate-action records

**Disposition:** `FOUNDATION`; a read-only assessment adapter in the V3-09A milestone row (L-014). It does not complete V3-09A, add a PROMPT capture path, or perform research replay.

## Scope and rollback

Three new files on this slice branch: `trader/application/candidate_action_frozen_context.py`, `tests/test_v3_candidate_action_frozen_context.py`, and this note. No existing-file changes; no V2, store, config, CI, workflow, or `data/` changes; no migration (rollback = delete the three files).

## Design

`assess_candidate_action_frozen_context(reference, root)` performs exactly one verified read through an internally constructed 09A2 reader over the caller's explicit root, then derives the `FROZEN_CONTEXT_RESEARCH` readiness from that same verified envelope through 09A2's own classifier (the narrow internal reuse of `_classify_replay_readiness`, mirroring V3-09A3; no public bypass). One candidate-action-specific fact is derived: whether the sealed roles equal the V3-09A3 profile (CONFIGURATION/SCHEMA/PRODUCER_OUTPUT). Such a record is reported NON_REPLAYABLE in frozen-context mode with one added fixed-text reason — the missing PROMPT role is the known, recorded gap, not a silent drop. A record carrying a PROMPT item grades PARTIAL and is not flagged as the candidate-action profile. Failed verification, unopenable roots, and non-reference inputs are each one typed fixed-text outcome (`UNVERIFIABLE`) that echoes no bytes or paths; bad reference type raises `ValueError` with no assessment.

## Trust limits

The verdict is verifier-derived, never producer-supplied. The assessment authenticates nothing about the producer; all 09A2 storage trust limits apply (a coherently altered record with its new reference can verify). A PARTIAL grade in frozen-context mode still cannot prove FULL (the 09A2 v1 contract has no FULL). This adapter adds no capture path: producing the PROMPT evidence that would upgrade the grade remains a separate, unbuilt slice. Everything is synthetic and `tmp_path`-local.

## Gaps

PROMPT capture at the research consumption point; the model/fallback/session/feature/retrieval fact families from `FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS`; proof that bound bytes are the complete producer-visible context; frozen-context research replay itself (V3-09B evaluation). Harness² (H2) remains PLANNED/HOLD.
