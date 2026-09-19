"""Issue #236 PR-A §四: replay readiness levels and reason codes.

Single source of truth (SSOT) for every replay-readiness
classification in the repo. The historical audit CLI
(``scripts/audit_replay_readiness.py``) and any future bundle
builder/replay API MUST import levels, reason codes and the
classifier from here — never redeclare a second taxonomy.

Semantics (issue #236 §一/§四):

- ``FULL_STRATEGY_REPLAY`` — deterministic strategy replay is
  possible: frozen p_raw/p_calibrated, decision-time q_mid/bid/ask,
  exact-lineage H/D/A counterfactual outcomes, *and* the exact
  strategy/config/calibration identity plus sizing/risk/account
  snapshot identity are all present with intact hashes. No LLM, no
  network needed.
- ``FULL_RESEARCH_REPLAY`` — everything strategy replay needs PLUS
  the frozen producer-visible context: exact prompt bytes, envelope,
  retrieval/web evidence bytes, model provenance and the feature
  snapshot. A new prompt/model can be run offline against the exact
  decision-time inputs.
- ``PARTIAL`` — some deterministic inputs survive; honest partial
  replay only, with explicit reason codes.
- ``NON_REPLAYABLE`` — a core input is missing, mis-bound or the
  lineage predates issue #104 provenance; re-running would require
  hindsight fabrication and is forbidden.

Historical honesty rules (issue #236 §四): gaps are classified, never
back-filled. URL-only evidence, reconstructed prompts or
"probably-was" inputs must downgrade, not upgrade, readiness.

Fail-closed binding rules (PR #237 review P1-3):

- counterfactual evidence only counts when it binds to the *exact*
  lineage (same lineage_key, same snapshot_id / decision_ts) with
  one unique row per H/D/A direction — never a market-wide count;
- the market snapshot must belong to the same market and reproduce
  the frozen quotes recorded in the forecast row — a globally
  existing snapshot id proves nothing;
- producer evidence (envelope + delegation attempt) must bind to the
  same dispatch/task/market/lineage — otherwise it is contamination,
  not evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class ReadinessLevel(StrEnum):
    """Four-level replay readiness scale (issue #236 §四)."""

    FULL_STRATEGY_REPLAY = "FULL_STRATEGY_REPLAY"
    FULL_RESEARCH_REPLAY = "FULL_RESEARCH_REPLAY"
    PARTIAL = "PARTIAL"
    NON_REPLAYABLE = "NON_REPLAYABLE"


#: Ordering used when reporting the best-achievable level: a higher
#: rank subsumes lower capabilities (research replay implies strategy
#: replay inputs exist).
LEVEL_RANK: dict[ReadinessLevel, int] = {
    ReadinessLevel.NON_REPLAYABLE: 0,
    ReadinessLevel.PARTIAL: 1,
    ReadinessLevel.FULL_STRATEGY_REPLAY: 2,
    ReadinessLevel.FULL_RESEARCH_REPLAY: 3,
}

# ---------------------------------------------------------------------------
# Reason codes (issue #236 §四 + PR #237 review). Single source of truth.
# ---------------------------------------------------------------------------

MISSING_MARKET_SNAPSHOT = "missing_market_snapshot"
MISSING_V2_LEDGER = "missing_v2_ledger"
MISSING_PROMPT_BYTES = "missing_prompt_bytes"
MISSING_ENVELOPE = "missing_envelope"
MISSING_FEATURE_SNAPSHOT = "missing_feature_snapshot"
FEATURE_SNAPSHOT_BUILD_FAILED = "feature_snapshot_build_failed"
MISSING_RETRIEVAL_CONTENT = "missing_retrieval_content"
MISSING_MODEL_PROVENANCE = "missing_model_provenance"
PRE_ISSUE104_LINEAGE_GAP = "pre_issue104_lineage_gap"
HASH_MISMATCH = "hash_mismatch"
SETTLEMENT_LABEL_LEAKAGE_RISK = "settlement_label_leakage_risk"
# -- added by the PR #237 review (P1-3 / P2) --------------------------------
MISSING_COUNTERFACTUAL_ROWS = "missing_counterfactual_rows"
MARKET_SNAPSHOT_MISMATCH = "market_snapshot_mismatch"
MISSING_STRATEGY_IDENTITY = "missing_strategy_identity"
MISSING_SIZING_RISK_IDENTITY = "missing_sizing_risk_identity"
PROMPT_HASH_UNVERIFIABLE = "prompt_hash_unverifiable"
EVIDENCE_BINDING_FAILED = "evidence_binding_failed"
FEATURE_SNAPSHOT_UNVERIFIABLE = "feature_snapshot_unverifiable"
# -- added by the PR #249 R1 review (P0-2 honest capture level) -------
ASSEMBLED_STRATEGY_IDENTITY = "assembled_strategy_identity"
ASSEMBLED_SIZING_RISK_IDENTITY = "assembled_sizing_risk_identity"
# -- added by the PR #249 R2 review (durable capture-failure journal) ----
# Journal-only codes: they are written to the capture-failure journal
# (``runs/capture/<run_id>/failures.jsonl``) by the wiring layer, not
# emitted by ``classify_lineage`` — but the journal writer validates
# EVERY code against this SSOT before appending (fail-closed taxonomy).
DISPATCH_CAPTURE_DIR_NOT_FOUND = "dispatch_capture_dir_not_found"
CAPTURE_HOOK_EXCEPTION = "capture_hook_exception"
DISPATCH_CAPTURE_CONFLICT = "dispatch_capture_conflict"

# -- added by the PR #236 PR-C2 wiring (Gate-0 remaining mount points) --
#: Journal-only: raw producer response persisted only as an EXCERPT
#: (size cap) or refused entirely (secret-pattern hit) — the bundle's
#: raw-response evidence is degraded, not exact bytes.
RAW_PRODUCER_RESPONSE_DEGRADED = "raw_producer_response_degraded"
#: Journal-only: no COMPLETED_VALID delegation receipt bound to the
#: winning (dispatch_id, attempt) — the receipt could not be captured.
DELEGATION_RECEIPT_NOT_FOUND = "delegation_receipt_not_found"
#: Journal-only: the feature-snapshot evidence chain (receipt status /
#: envelope input_ref / warehouse row) could not be resolved or the
#: warehouse hash disagrees with the envelope's input_ref hash.
FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED = "feature_snapshot_evidence_unresolved"

# -- added by the PR #236 PR-C3 wiring (post-gate exact builder +
#    producer-session retrieval capture) --
#: Journal-only: the producer-session retrieval sidecar could not be
#: captured (session index unresolvable / event stream unreadable /
#: no matching attempt sidecar). Fail-open: the decision proceeds and
#: readiness honestly keeps reporting ``missing_retrieval_content``.
RETRIEVAL_CAPTURE_FAILED = "retrieval_capture_failed"
#: Journal-only: one retrieval blob was skipped (oversize beyond the
#: per-blob cap or secret-pattern refusal) — the bundle binds every
#: remaining blob; the gap is journaled, never silently dropped.
RETRIEVAL_CAPTURE_DEGRADED = "retrieval_capture_degraded"
#: Journal-only: a post-gate ``capture_level=exact`` upgrade was
#: attempted without the gate-consumed state evidence — the bundle
#: honestly stays ``assembled_partial`` (never a fake FULL).
GATE_STATE_MISSING_FOR_EXACT = "gate_state_missing_for_exact"

# -- added by the PR #284 review (T-2 evidence granularity) --------
#: Journal-only: no ``t2-dispatch`` claim sidecar for the market —
#: the T-2 producer REQUEST evidence is missing. Distinct from the
#: T24 ``dispatch_capture_dir_not_found`` (the escalation's reused
#: T24 dispatch lineage): same family, different source; the journal
#: ``detail`` notes which sidecar was missing.
T2_DISPATCH_CAPTURE_DIR_NOT_FOUND = "t2_dispatch_capture_dir_not_found"

# -- added by issue #281 PR-C (G2 skip-path visibility) ------------
#: Journal-only: a candidate reached the daily V2 decision point
#: but was SKIPPED because truthful provenance was unavailable
#: (no COMPLETED_VALID delegation receipt bound to the T-24 task).
#: The skip itself stays fail-closed (no sample without lineage);
#: this record only makes the gap VISIBLE to the Gate-0 audit —
#: previously the skip existed solely in ``v2-decisions.json``
#: status text and the journal-based "decision happened, capture
#: failed" enumeration missed it entirely (#281 G2).
PROVENANCE_MISSING_SKIPPED = "provenance_missing_skipped"

JOURNAL_REASON_CODES: frozenset[str] = frozenset(
    {
        DISPATCH_CAPTURE_DIR_NOT_FOUND,
        CAPTURE_HOOK_EXCEPTION,
        DISPATCH_CAPTURE_CONFLICT,
        RAW_PRODUCER_RESPONSE_DEGRADED,
        DELEGATION_RECEIPT_NOT_FOUND,
        FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
        RETRIEVAL_CAPTURE_FAILED,
        RETRIEVAL_CAPTURE_DEGRADED,
        GATE_STATE_MISSING_FOR_EXACT,
        T2_DISPATCH_CAPTURE_DIR_NOT_FOUND,
        PROVENANCE_MISSING_SKIPPED,
    }
)

#: All valid reason codes. Any readiness report carrying a code
#: outside this set is itself invalid (fail closed).
REASON_CODES: frozenset[str] = frozenset(
    {
        MISSING_MARKET_SNAPSHOT,
        MISSING_V2_LEDGER,
        MISSING_PROMPT_BYTES,
        MISSING_ENVELOPE,
        MISSING_FEATURE_SNAPSHOT,
        FEATURE_SNAPSHOT_BUILD_FAILED,
        MISSING_RETRIEVAL_CONTENT,
        MISSING_MODEL_PROVENANCE,
        PRE_ISSUE104_LINEAGE_GAP,
        HASH_MISMATCH,
        SETTLEMENT_LABEL_LEAKAGE_RISK,
        MISSING_COUNTERFACTUAL_ROWS,
        MARKET_SNAPSHOT_MISMATCH,
        MISSING_STRATEGY_IDENTITY,
        MISSING_SIZING_RISK_IDENTITY,
        PROMPT_HASH_UNVERIFIABLE,
        EVIDENCE_BINDING_FAILED,
        FEATURE_SNAPSHOT_UNVERIFIABLE,
        ASSEMBLED_STRATEGY_IDENTITY,
        ASSEMBLED_SIZING_RISK_IDENTITY,
    }
)

#: Every code the capture-failure journal may persist (readiness
#: classification codes + journal-only codes). Unknown codes are
#: REFUSED by the journal writer (fail-closed SSOT, PR #249 R2 P1-3).
ALL_REASON_CODES: frozenset[str] = REASON_CODES | JOURNAL_REASON_CODES


@dataclass(frozen=True)
class LineageFacts:
    """Observable facts about one decision lineage.

    ``True`` means the artifact was found **and bound** to this exact
    lineage with intact identity (exact bytes or a verifiable hash
    chain). The classifier never guesses: unknown == ``False``.

    PR #237 review additions:

    - ``market_snapshot_valid`` — the frozen snapshot reproduces the
      forecast row's market/quotes (``False`` with
      ``has_market_snapshot=True`` means wrong-market snapshot);
    - ``has_strategy_identity`` — exact code revision, config hash
      and calibration version are recorded per lineage;
    - ``has_sizing_risk_identity`` — the decision-time sizing /
      risk / account snapshot is persisted;
    - ``prompt_hash_verified`` — tri-state: ``True`` recomputed from
      the exact prompt-template bytes at the recorded code revision,
      ``False`` = recomputed and mismatched (also set
      ``hash_mismatch=True``), ``None`` = cannot be verified;
    - ``evidence_binding_ok`` — envelope/attempt evidence binds to
      the same dispatch/task/market as this lineage.
    """

    has_forecast_row: bool = False
    has_counterfactual_rows: bool = False
    has_market_snapshot: bool = False
    market_snapshot_valid: bool = False
    has_prompt_bytes: bool = False
    has_envelope: bool = False
    has_feature_snapshot: bool = False
    feature_snapshot_build_failed: bool = False
    feature_snapshot_unverifiable: bool = False
    has_retrieval_content: bool = False
    has_model_provenance: bool = False
    prompt_hash_verified: bool | None = None
    has_strategy_identity: bool = False
    has_sizing_risk_identity: bool = False
    evidence_binding_ok: bool = True
    pre_issue104_lineage_gap: bool = False
    hash_mismatch: bool = False
    settlement_label_leakage_risk: bool = False
    # #249 R1 P0-2: the strategy-identity / sizing-risk roles were
    # ASSEMBLED by the wiring layer instead of captured as the exact
    # bytes/state the gates consumed — the artifacts are present and
    # parse, but they cannot reproduce the gate, so FULL is refused.
    strategy_identity_assembled: bool = False
    sizing_risk_identity_assembled: bool = False


@dataclass(frozen=True)
class ReadinessClassification:
    level: ReadinessLevel
    reasons: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        unknown = set(self.reasons) - REASON_CODES
        if unknown:
            raise ValueError(f"unknown reason codes: {sorted(unknown)}")


def classify_lineage(facts: LineageFacts) -> ReadinessClassification:
    """Classify one decision lineage (pure function, hermetic).

    Rules:

    1. Collect every applicable reason code (fail-closed listing —
       a code is emitted whenever the corresponding fact is missing).
    2. Core deterministic strategy inputs = forecast row + a
       same-market snapshot reproducing the frozen quotes + the
       exact-lineage H/D/A counterfactual set, all hash-intact.
    3. ``NON_REPLAYABLE`` when the lineage predates issue #104
       provenance, the v2 ledger row or the frozen market snapshot is
       gone or mis-bound, producer evidence fails lineage binding, or
       any recorded hash fails verification — replay would require
       reconstruction.
    4. ``SETTLEMENT_LABEL_LEAKAGE_RISK`` caps the level at ``PARTIAL``:
       the bundle cannot be trusted for blind replay until audited.
    5. ``FULL_STRATEGY_REPLAY`` additionally requires the exact
       strategy/config/calibration identity *and* sizing/risk/account
       snapshot identity (issue #236 §一.A).
    6. ``FULL_RESEARCH_REPLAY`` requires strategy completeness plus
       exact prompt bytes, envelope, frozen retrieval content, model
       provenance and a successfully built feature snapshot.
    """
    reasons: list[str] = []

    if facts.pre_issue104_lineage_gap:
        reasons.append(PRE_ISSUE104_LINEAGE_GAP)
    if not facts.has_forecast_row:
        reasons.append(MISSING_V2_LEDGER)
    if not facts.has_market_snapshot:
        reasons.append(MISSING_MARKET_SNAPSHOT)
    elif not facts.market_snapshot_valid:
        reasons.append(MARKET_SNAPSHOT_MISMATCH)
    if not facts.has_counterfactual_rows:
        reasons.append(MISSING_COUNTERFACTUAL_ROWS)
    if not facts.has_strategy_identity:
        reasons.append(MISSING_STRATEGY_IDENTITY)
    if not facts.has_sizing_risk_identity:
        reasons.append(MISSING_SIZING_RISK_IDENTITY)
    if facts.strategy_identity_assembled:
        reasons.append(ASSEMBLED_STRATEGY_IDENTITY)
    if facts.sizing_risk_identity_assembled:
        reasons.append(ASSEMBLED_SIZING_RISK_IDENTITY)
    if facts.feature_snapshot_build_failed:
        reasons.append(FEATURE_SNAPSHOT_BUILD_FAILED)
    elif facts.feature_snapshot_unverifiable:
        # inline payload verified but the warehouse cross-check is
        # missing → explicit unverifiable state, never "bound"
        reasons.append(FEATURE_SNAPSHOT_UNVERIFIABLE)
    elif not facts.has_feature_snapshot:
        reasons.append(MISSING_FEATURE_SNAPSHOT)
    if not facts.has_envelope:
        reasons.append(MISSING_ENVELOPE)
    if not facts.has_prompt_bytes:
        reasons.append(MISSING_PROMPT_BYTES)
    if not facts.has_retrieval_content:
        reasons.append(MISSING_RETRIEVAL_CONTENT)
    if not facts.has_model_provenance:
        reasons.append(MISSING_MODEL_PROVENANCE)
    if facts.prompt_hash_verified is None and facts.has_model_provenance:
        reasons.append(PROMPT_HASH_UNVERIFIABLE)
    if facts.hash_mismatch:
        reasons.append(HASH_MISMATCH)
    if not facts.evidence_binding_ok:
        reasons.append(EVIDENCE_BINDING_FAILED)
    if facts.settlement_label_leakage_risk:
        reasons.append(SETTLEMENT_LABEL_LEAKAGE_RISK)

    core_ok = (
        facts.has_forecast_row
        and facts.has_counterfactual_rows
        and facts.has_market_snapshot
        and facts.market_snapshot_valid
        and not facts.hash_mismatch
        and facts.evidence_binding_ok
    )
    strategy_ok = (
        core_ok
        and facts.has_strategy_identity
        and facts.has_sizing_risk_identity
        and not facts.strategy_identity_assembled
        and not facts.sizing_risk_identity_assembled
    )
    research_ok = (
        strategy_ok
        and facts.has_prompt_bytes
        and facts.has_envelope
        and facts.has_retrieval_content
        and facts.has_model_provenance
        and facts.prompt_hash_verified is True
        and facts.has_feature_snapshot
        and not facts.feature_snapshot_build_failed
        and not facts.feature_snapshot_unverifiable
    )

    if (
        facts.pre_issue104_lineage_gap
        or not facts.has_forecast_row
        or not facts.has_market_snapshot
        or not facts.market_snapshot_valid
        or facts.hash_mismatch
        or not facts.evidence_binding_ok
    ):
        level = ReadinessLevel.NON_REPLAYABLE
    elif facts.settlement_label_leakage_risk:
        level = ReadinessLevel.PARTIAL
    elif research_ok:
        level = ReadinessLevel.FULL_RESEARCH_REPLAY
    elif strategy_ok:
        level = ReadinessLevel.FULL_STRATEGY_REPLAY
    else:
        level = ReadinessLevel.PARTIAL

    return ReadinessClassification(
        level=level, reasons=tuple(sorted(reasons))
    )
