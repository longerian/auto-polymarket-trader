"""Issue #110 Phase A: ResearchAssessment schema v2 (market-blind).

v2 adds the full market-blind 1X2 probability distribution that the
whole strategy-v2 loop is built on:

- ``forecast_probabilities``: home/draw/away, each in [0, 1], summing
  to 1 within an explicit small tolerance (issue §2.1).
- ``ranking`` is NOT a second model-authored truth any more: the v2
  validator derives it deterministically from the probabilities
  (``derived_ranking``), and ambiguous ties fail-closed.
- Negative-result assets from #104 survive unchanged
  (evidence / veto_reasons / limitations / contrary_case / summary).
- ``market_consistency`` is NOT part of the v2 research payload — the
  market is invisible to the producer (see ``trader.market_blind``).
  For v1-compat reporting only, it can be derived deterministically
  AFTER Market Join via ``v1_compatible_market_consistency``.

The SSOT follows the #108 mechanism exactly: this Pydantic model is
the single source of truth, ``current_research_v2_json_schema`` is the
runtime acceptance projection, ``research_v2_schema_descriptor`` the
envelope-facing descriptor, and ``schemas/research-assessment/v2.json``
the committed immutable snapshot whose canonical hash is registered in
``RESEARCH_SNAPSHOT_HASHES`` (add-only). The v1 model / contract /
snapshot are untouched.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from trader.models import (
    Confidence,
    Evidence,
    MarketConsistency,
    Outcome,
)
from trader.research_contract import (
    RESEARCH_SCHEMA_ID,
    _canonical_json,
    snapshot_path,
)

#: Explicit tolerance for the sum of the three probabilities (issue
#: §2.1 "总和 = 1（允许明确的小数容差）").
PROBABILITY_SUM_TOLERANCE = Decimal("0.001")

#: R1 (PR #118 P1): runtime-only constraints that plain JSON Schema
#: cannot express. They are declared HERE (single source) and emitted
#: into both the JSON Schema projection (as ``x-runtime-constraints``
#: + description, see ``current_research_v2_json_schema``) AND the
#: validator rejection messages (``[x-runtime-constraints:sum]`` /
#: ``[x-runtime-constraints:ties]`` tags) so the schema document and
#: the runtime validator can never drift apart silently.
RUNTIME_ONLY_CONSTRAINTS: dict[str, dict[str, str]] = {
    "sum": {
        "constraint": "home + draw + away == 1",
        "tolerance": str(PROBABILITY_SUM_TOLERANCE),
        "enforced_by": "ForecastProbabilities.require_sum_near_one",
        "message_tag": "[x-runtime-constraints:sum]",
    },
    "ties": {
        "constraint": (
            "home/draw/away must be pairwise distinct: any tie makes "
            "the derived ranking ambiguous"
        ),
        "policy": "fail-closed",
        "enforced_by": (
            "ResearchAssessmentV2.require_unambiguous_ranking / "
            "derived_ranking"
        ),
        "message_tag": "[x-runtime-constraints:ties]",
    },
}

ONE = Decimal("1")
ZERO = Decimal("0")

ProbabilityValue = Annotated[Decimal, Field(ge=0, le=1)]

NonEmptyString = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]

#: Contract schema version of the v2 research assessment shape.
RESEARCH_ASSESSMENT_CONTRACT_VERSION_V2 = 2


class ForecastProbabilities(BaseModel):
    """Full 1X2 probability distribution (market-blind ``p_raw``)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    home: ProbabilityValue
    draw: ProbabilityValue
    away: ProbabilityValue

    @model_validator(mode="after")
    def require_sum_near_one(self) -> Self:
        total = self.home + self.draw + self.away
        if abs(total - ONE) > PROBABILITY_SUM_TOLERANCE:
            raise ValueError(
                f"[x-runtime-constraints:sum] forecast_probabilities "
                f"must sum to 1 within {PROBABILITY_SUM_TOLERANCE}, "
                f"got {total} (declared in the v2 JSON Schema as "
                "x-runtime-constraints.sum — same source)"
            )
        return self

    def for_outcome(self, outcome: Outcome) -> Decimal:
        return {
            Outcome.HOME: self.home,
            Outcome.DRAW: self.draw,
            Outcome.AWAY: self.away,
        }[outcome]

    def descending(self) -> list[tuple[Outcome, Decimal]]:
        pairs = [
            (Outcome.HOME, self.home),
            (Outcome.DRAW, self.draw),
            (Outcome.AWAY, self.away),
        ]
        return sorted(pairs, key=lambda item: item[1], reverse=True)


class ResearchAssessmentV2(BaseModel):
    """v2 research assessment: v1 negative-result assets + probabilities.

    No ``market_consistency``: the producer is market-blind (issue
    #110 §2.2). Ranking is derived, never model-authored.
    """

    model_config = ConfigDict(extra="forbid")

    market_id: NonEmptyString
    researched_at: datetime
    forecast_probabilities: ForecastProbabilities
    confidence: Confidence
    evidence: tuple[Evidence, ...] = ()
    veto_reasons: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    contrary_case: NonEmptyString
    summary: NonEmptyString

    def derived_ranking(self) -> tuple[Outcome, Outcome, Outcome]:
        """Deterministic ranking from the probability distribution.

        Ties between the two most likely outcomes are AMBIGUOUS and
        fail-closed (no arbitrary stable-order preference may silently
        manufacture a trading signal).
        """
        ordered = self.forecast_probabilities.descending()
        if ordered[0][1] == ordered[1][1] or ordered[1][1] == ordered[2][1]:
            raise ValueError(
                "[x-runtime-constraints:ties] forecast_probabilities "
                "contain ties: ranking is ambiguous and fail-closed "
                "(declared in the v2 JSON Schema as "
                "x-runtime-constraints.ties — same source)"
            )
        return (ordered[0][0], ordered[1][0], ordered[2][0])

    @model_validator(mode="after")
    def require_unambiguous_ranking(self) -> Self:
        self.derived_ranking()
        return self


class ResearchV2Error(ValueError):
    pass


def load_research_v2_payload(payload: dict) -> ResearchAssessmentV2:
    """Validate an in-memory v2 research payload (fail-closed).

    Same acceptance surface as ``load_research_v2`` minus the disk
    read and the task-bound market_id check (the caller keeps that
    responsibility via the pipeline market-mismatch guard).
    """
    from pydantic import ValidationError

    try:
        assessment = ResearchAssessmentV2.model_validate(payload)
    except ValidationError as exc:
        raise ResearchV2Error(str(exc)) from exc
    if not assessment.evidence:
        raise ResearchV2Error("research requires at least one evidence source")
    return assessment


def load_research_v2(
    path: Path, expected_market_id: str
) -> ResearchAssessmentV2:
    """Load + task-bind a v2 research artifact (fail-closed)."""
    from pydantic import ValidationError

    try:
        assessment = ResearchAssessmentV2.model_validate(
            json.loads(Path(path).read_text(encoding="utf-8"))
        )
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ResearchV2Error(str(exc)) from exc
    if assessment.market_id != expected_market_id:
        raise ResearchV2Error("research market_id does not match requested market")
    if not assessment.evidence:
        raise ResearchV2Error("research requires at least one evidence source")
    return assessment


def v1_compatible_market_consistency(
    research_ranking: tuple[Outcome, Outcome, Outcome],
    market_ranking: tuple[Outcome, Outcome, Outcome],
) -> MarketConsistency:
    """Derive the legacy ``market_consistency`` AFTER Market Join.

    v2 keeps no model-authored market_consistency; this deterministic
    derivation (top outcome agreement) exists only for v1-compatible
    reporting/ledger columns.
    """
    return (
        MarketConsistency.ALIGNED
        if research_ranking[0] == market_ranking[0]
        else MarketConsistency.CONFLICT
    )


# ---------------------------------------------------------------------------
# #108 SSOT mechanism: Pydantic model -> projection -> hash -> snapshot
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def current_research_v2_json_schema() -> dict:
    """Runtime acceptance projection of ``ResearchAssessmentV2``.

    Same projection rules as the v1 (#108): validation-mode model
    schema, $defs inlined, title stripped. Never hand-written.
    """
    schema = ResearchAssessmentV2.model_json_schema(mode="validation")

    def _inline(node):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.split("/", 3)[2]
                return _inline(schema["$defs"][name])
            return {k: _inline(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_inline(x) for x in node]
        return node

    schema = _inline(schema)
    schema.pop("$defs", None)
    schema.pop("title", None)
    schema["properties"]["evidence"]["minItems"] = 1
    # R1 (PR #118 P1): declare the runtime-only constraints (sum≈1,
    # tie fail-closed) inside the schema itself, sourced from the
    # SAME constants the runtime validator uses. Plain JSON Schema
    # cannot express sibling arithmetic or distinctness-by-value on
    # Decimals, so these stay enforced by the Pydantic validators —
    # but the schema document now states them (machine-readable
    # ``x-runtime-constraints`` + human-readable description), and
    # the validator rejection messages carry the matching tags, so
    # the two authorities are aligned by construction (see
    # tests/test_issue110_r1_schema_alignment.py for the two-way
    # alignment lock).
    fp = schema["properties"]["forecast_probabilities"]
    sum_c = RUNTIME_ONLY_CONSTRAINTS["sum"]
    ties_c = RUNTIME_ONLY_CONSTRAINTS["ties"]
    fp["x-runtime-constraints"] = dict(RUNTIME_ONLY_CONSTRAINTS)
    fp["description"] = (
        f"Market-blind 1X2 distribution. RUNTIME-ONLY constraints "
        f"(not expressible in plain JSON Schema, enforced fail-closed "
        f"by the runtime validator with the same constants): "
        f"{sum_c['constraint']} within tolerance "
        f"{sum_c['tolerance']}; {ties_c['constraint']} "
        f"(policy: {ties_c['policy']}). See x-runtime-constraints."
    )
    return schema


def research_v2_schema_hash(schema: dict | None = None) -> str:
    """Stable sha256 over the canonical serialization of the v2 schema."""
    import hashlib

    payload = (
        current_research_v2_json_schema() if schema is None else schema
    )
    return "sha256:" + hashlib.sha256(
        _canonical_json(payload).encode("utf-8")
    ).hexdigest()


@lru_cache(maxsize=1)
def research_v2_schema_descriptor() -> dict:
    """Envelope-facing v2 descriptor: id + version + hash + schema."""
    return {
        "schema_id": RESEARCH_SCHEMA_ID,
        "schema_version": RESEARCH_ASSESSMENT_CONTRACT_VERSION_V2,
        "schema_hash": research_v2_schema_hash(),
        "json_schema": current_research_v2_json_schema(),
    }


def snapshot_v2_path(
    schema_version: int = RESEARCH_ASSESSMENT_CONTRACT_VERSION_V2,
) -> Path:
    return snapshot_path(schema_version)


_ = Field  # re-exported typing helper used by ProbabilityValue annotation
