# V3-09A7 ADR: Frozen-Context Evidence-Bundle Assessment

Date: 2026-12-12
Status: Accepted
Disposition: FOUNDATION

## Scope and rollback

This slice adds exactly three files:

- `trader/application/candidate_frozen_context_bundle.py` — the typed
  `FrozenContextEvidenceBundle` (frozen slots, six optional fields: the
  prompt binding, the feature snapshot contract, the retrieval evidence
  contract, the strategy config and its compatibility verdict, and the
  session delegation chain assessment), plus
  `assess_frozen_context_bundle()` returning a typed
  `FrozenContextBundleAssessment`.
- `tests/test_v3_candidate_frozen_context_bundle.py` — 12 tests.
- This ADR.

Nothing existing is edited, moved, or imported from. Rollback is
deleting the three files; no caller depends on them and no state
exists. The pinned bundle contract version is
`FROZEN_CONTEXT_BUNDLE_CONTRACT_VERSION = 1`; advancing it is a
deliberate reviewed act, never data drift.

## Design

The module is a pure aggregation adapter over the five V3-09A6
fact-family contracts. It aggregates, never re-derives: the assessment
grade and reasons are computed only from which artifact families are
present in the bundle.

Grade vocabulary: `PARTIAL` / `NON_REPLAYABLE` only. Contract version 1
has no `FULL`, mirroring the 09A2 store's frozen-context mode where
`FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS` is the §4.7 capture
dependency gap set that v1 cannot satisfy.

Reasons are exactly the six 09A2
`FROZEN_CONTEXT_RESEARCH_MISSING_REQUIREMENTS` strings, reproduced
verbatim in `FROZEN_CONTEXT_BUNDLE_MISSING_REQUIREMENTS` so the module
never imports the store (pinned by an AST source scan of the module,
not `sys.modules`). Family-to-requirement mapping:

- prompt binding → "requested-effective model and fallback path"
- session delegation chain assessment → "session and delegation
  evidence"
- feature snapshot contract → "feature snapshot at consumption"
- retrieval evidence contract → "retrieval and web evidence bytes"
- strategy config plus verdict → "strategy configuration when the
  research consumes one"
- "proof that bound bytes are the complete producer-visible context" —
  satisfied by no artifact family; it appears on every assessment,
  including a fully populated bundle, which is therefore `PARTIAL` and
  never `FULL`.

Fail-closed rules, following the sibling 09A6 modules (frozen slots
dataclasses, `__post_init__` invariants, `StrEnum` statuses, fixed-text
reason constants):

- A missing artifact family contributes exactly its missing-family
  reason; an empty bundle is `NON_REPLAYABLE` with all six strings.
- Wrong artifact types (or a half-present strategy family, or a
  non-bundle argument, or malformed assessment shapes) raise
  `ValueError` in `__post_init__` / before any assessment.
- Reasons never echo bytes, digests, ids, or inputs.
- No store I/O; in-memory only; nothing is sealed, read, or persisted.

## Trust limits

This module aggregates caller-supplied typed artifacts. It
authenticates nothing: it does not verify that the prompt bytes are the
ones actually consumed, that the snapshot describes the market the
decision saw, that the retrieval artifacts are the full retrieval set,
that the strategy config was in force, or that the delegation chain
reflects the real session history. Each artifact family's own 09A6
contract validates only its internal shape, not its relationship to the
decision. The completeness proof — that the bound bytes are the
complete producer-visible context — remains a gap that no v1 artifact
family satisfies, which is precisely why a full bundle grades only
`PARTIAL`. An assessment here is a structural roll-up, never an
authentication, provenance, or completeness claim.

## Gaps

- No path to `FULL`: the "complete producer-visible context" proof
  requires a capture capability v1 does not have (L-014 remains
  incomplete).
- No cross-family binding: nothing ties the five artifacts to one
  `DecisionIdentity` (the prompt binding carries one identity, but the
  other four are unbound by this module).
- No verification of inner verdict quality: a rejected prompt binding
  or an incompatible strategy verdict is still "present" for grading
  purposes; consumers must check those verdicts themselves.
- No store integration: nothing persists a bundle or its assessment.
