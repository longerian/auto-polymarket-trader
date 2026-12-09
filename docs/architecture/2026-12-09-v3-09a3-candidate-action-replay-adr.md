# V3-09A3 offline candidate-action decision replay (synthetic foundation)

**Disposition:** `FOUNDATION`; third step of the V3-09A milestone row in the
[V3 implementation plan](2026-09-02-v3-implementation-plan.md) §4.7 (L-014). It
does not complete V3-09A or L-014, capture a real decision, or perform
replay-backed evaluation.

## Scope and rollback

Three new files on this slice branch:
`trader/application/candidate_action_replay.py` (inside the guard-exempted V3
`application` package: no `V3_STANDALONE_MODULES` registration, no package
`__init__` import), `tests/test_v3_candidate_action_replay.py`, and this note.
No V2, domain, store, config, CI, workflow, or `data/` file changes. No
migration is needed (no records exist to convert); rollback is deleting the
three files.

## Design

`decide_candidate_required_action(input_bytes, *, capture=None)` consumes one
immutable business input: decode once, project once through the unchanged
projector, then run every fallible evidence and storage operation. Bad
business bytes raise `ValueError` with no decision; every capture failure
instead returns the computed action with an absent reference and one typed
fixed-text failure. An optional `CandidateActionCaptureRequest` (scratch
root, pinned code revision, observation and cutoff instants) seals the exact
consumed bytes (CONFIGURATION), the code-defined schema descriptor (SCHEMA)
observed at the same instant, and the computed action (PRODUCER_OUTPUT)
observed at the consumption instant. The decision id binds contract version,
candidate identity, and candidate version; a rival state or byte rendering is
conflicting evidence the store poisons. Ordinary `OSError`/`ValueError`
escaping store construction or submit (a null-byte or unopenable path, a
permission failure) map to the same typed failures without echoing paths or
inputs.

The v1 pre-match policy is frozen, not derived: exactly seven state→action
entries of the `0dd8be7` projector table, statically enumerated so no future
table entry — even one reusing a pre-match action — can widen the contract,
and pinned by one SHA-256 fingerprint of the canonical current-used table
subset against a fixed literal, bound inside the SCHEMA descriptor. Capture
and replay verify the live table against that pin — never any recorded
result — and downgrade to a typed failure or `insufficient` on drift, leaving
the projector's own output unmodified. Rendering rejects a candidate carrying
strategy/approval/terminal context instead of silently dropping it.

`replay_candidate_action_decision(reference, root)` reads exactly once through
an internally constructed 09A2 reader, derives the grade from that verified
envelope, and reports `match`, `diverged` (only after recomputation), or
`insufficient` with fixed reasons: failed verification, unsupported code
revision or content profile, strict input/action contract violations, misbound
identity, cutoff or item-instant violations, or policy drift. Verified content
is strictly decoded at the trust boundary (duplicate JSON keys at any nesting,
non-UTF-8, surrogates, noncanonical or submicrosecond instants rejected;
noncanonical whitespace stays valid evidence); raw `OSError`/`ValueError` from
the reader or root are equally safe `insufficient`.

## Trust limits

The verified 09A2 v1 deterministic core binds CONFIGURATION and the
decision identity's code revision and consumption instant. That core
yields a readiness grade of at most PARTIAL even with a PROMPT item.
This profile omits PROMPT, so the same record grades NON_REPLAYABLE in
frozen-context research mode. The existing 09A2 classifiers derive their
grades independently of the candidate-action replay verdict. A `match`
means the recomputed action equals the recorded action. The closed
pre-match input has no field for settlement or hindsight.

Verification binds content to the expected identity and digest. A
coherently altered record supplied with its new reference can pass
verification, recomputation, identity re-derivation, and time checks.
These checks do not authenticate the producer or the record's history.
The pinned revision and fingerprint are compared as metadata without
runtime Git verification. All 09A2 storage trust limits apply. Everything
is synthetic and `tmp_path`-local.

## Gaps

Opt-in capture at real V2/V3 consumption points; deliberate
`SUPPORTED_CODE_REVISIONS` and fingerprint advancement; a strategy/approval
evidence contract before trade-eligible or execution capture; the
frozen-context research mode; V3-09B replay-backed evaluation. Issue
[#650](https://github.com/longerian/auto-polymarket-trader/issues/650)'s
acceptance fixture and the D2 trusted-source decision stay separate and
untouched; Harness² (H2) remains PLANNED/HOLD.
