"""Issue #236 PR-A §四: replay readiness levels and reason codes.

Single source of truth (SSOT) for every replay-readiness
classification in the repo. The historical audit CLI
(``scripts/audit_replay_readiness.py``) and any future bundle
builder/replay API MUST import levels, reason codes and the
classifier from here — never re-declare a second taxonomy.

Semantics (issue #236 §一/§四):

- ``FULL_STRATEGY_REPLAY`` — deterministic strategy replay is
  possible: frozen p_raw/p_calibrated, decision-time q_mid/bid/ask,
  counterfactual outcomes and the strategy/config identity are all
  present with intact hashes. No LLM, no network needed.
- ``FULL_RESEARCH_REPLAY`` — everything strategy replay needs PLUS
  the frozen producer-visible context: exact prompt bytes, envelope,
  retrieval/web evidence bytes, model provenance and the feature
  snapshot. A new prompt/model can be run offline against the exact
  decision-time inputs.
- ``PARTIAL`` — some deterministic inputs survive; honest partial
  replay only, with explicit reason codes.
- ``NON_REPLAYABLE`` — a core input is missing or the lineage predates
  issue #104 provenance; re-running would require hindsight
  fabrication and is forbidden.

Historical honesty rules (issue #236 §四): gaps are classified, never
back-filled. URL-only evidence, reconstructed prompts or
"probably-was" inputs must downgrade, not upgrade, readiness.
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
# Reason codes (issue #236 §四). Single source of truth.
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
    }
)


@dataclass(frozen=True)
class LineageFacts:
    """Observable facts about one decision lineage.

    ``True`` means the artifact was found with intact identity
    (exact bytes or a verifiable hash chain). The classifier never
    guesses: unknown == ``False``.
    """

    has_forecast_row: bool = False
    has_counterfactual_rows: bool = False
    has_market_snapshot: bool = False
    has_prompt_bytes: bool = False
    has_envelope: bool = False
    has_feature_snapshot: bool = False
    feature_snapshot_build_failed: bool = False
    has_retrieval_content: bool = False
    has_model_provenance: bool = False
    pre_issue104_lineage_gap: bool = False
    hash_mismatch: bool = False
    settlement_label_leakage_risk: bool = False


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
    2. Core strategy inputs = forecast row + market snapshot +
       counterfactual rows, all hash-intact.
    3. ``NON_REPLAYABLE`` when the lineage predates issue #104
       provenance, the v2 ledger row or the frozen market snapshot is
       gone, or any recorded hash fails verification — deterministic
       replay would require reconstruction.
    4. ``SETTLEMENT_LABEL_LEAKAGE_RISK`` caps the level at ``PARTIAL``:
       the bundle cannot be trusted for blind replay until audited.
    5. ``FULL_RESEARCH_REPLAY`` requires strategy inputs plus exact
       prompt bytes, envelope, frozen retrieval content, model
       provenance and a successfully built feature snapshot.
    6. ``FULL_STRATEGY_REPLAY`` when strategy inputs are complete but
       any research-replay-only input is missing.
    """
    reasons: list[str] = []

    if facts.pre_issue104_lineage_gap:
        reasons.append(PRE_ISSUE104_LINEAGE_GAP)
    if not facts.has_forecast_row:
        reasons.append(MISSING_V2_LEDGER)
    if not facts.has_market_snapshot:
        reasons.append(MISSING_MARKET_SNAPSHOT)
    if not facts.has_counterfactual_rows:
        # A forecast without its counterfactual layer still supports
        # forecast scoring but not full deterministic strategy replay.
        pass
    if facts.feature_snapshot_build_failed:
        reasons.append(FEATURE_SNAPSHOT_BUILD_FAILED)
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
    if facts.hash_mismatch:
        reasons.append(HASH_MISMATCH)
    if facts.settlement_label_leakage_risk:
        reasons.append(SETTLEMENT_LABEL_LEAKAGE_RISK)

    core_ok = (
        facts.has_forecast_row
        and facts.has_counterfactual_rows
        and facts.has_market_snapshot
        and not facts.hash_mismatch
    )
    research_ok = (
        core_ok
        and facts.has_prompt_bytes
        and facts.has_envelope
        and facts.has_retrieval_content
        and facts.has_model_provenance
        and facts.has_feature_snapshot
        and not facts.feature_snapshot_build_failed
    )

    if (
        facts.pre_issue104_lineage_gap
        or not facts.has_forecast_row
        or not facts.has_market_snapshot
        or facts.hash_mismatch
    ):
        level = ReadinessLevel.NON_REPLAYABLE
    elif facts.settlement_label_leakage_risk:
        level = ReadinessLevel.PARTIAL
    elif research_ok:
        level = ReadinessLevel.FULL_RESEARCH_REPLAY
    elif core_ok:
        level = ReadinessLevel.FULL_STRATEGY_REPLAY
    else:
        level = ReadinessLevel.PARTIAL

    return ReadinessClassification(
        level=level, reasons=tuple(sorted(reasons))
    )
