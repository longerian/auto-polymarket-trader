"""Issue #110 Phase A: ResearchAssessment schema v2 (market-blind).

v2 adds the full market-blind 1X2 probability distribution that the
whole strategy-v2 loop is built on:

- ``forecast_probabilities``: home/draw/away, each in [0, 1], summing
  to 1 within an explicit small tolerance (issue §2.1).
- ``ranking`` is NOT a second model-authored truth any more: the v2
  validator derives it deterministically from the probabilities
  (``derived_ranking``), with a deterministic stable tie-break
  (home > draw > away) — ties never censor a forecast sample.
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
from typing import TYPE_CHECKING, Annotated, Self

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

#: R1 (PR #118 P1) + R2 (PR #118 P1-3): runtime-only constraints
#: that plain JSON Schema cannot express. They are declared HERE
#: (single source) and emitted into the JSON Schema projection (as
#: ``x-runtime-constraints`` + description, see
#: ``current_research_v2_json_schema``) AND the validator rejection
#: messages (``[x-runtime-constraints:sum]`` tags) so the schema
#: document and the runtime validator can never drift apart
#: silently.
#:
#: R2 (PR #118 P1-3): the tie fail-closed constraint is REMOVED.
#: Ties in a probability distribution are a legitimate forecast
#: (0.50/0.25/0.25 must not censor the whole research sample);
#: ``derived_ranking`` now resolves ties with a deterministic stable
#: tie-break (home > draw > away) for display/selection-attribution
#: only, and the trading layer never derives an order from ranking
#: alone — no positive net edge means size = 0. There is therefore no
#: runtime-only tie constraint left to declare.
RUNTIME_ONLY_CONSTRAINTS: dict[str, dict[str, str]] = {
    "sum": {
        "constraint": "home + draw + away == 1",
        "tolerance": str(PROBABILITY_SUM_TOLERANCE),
        "enforced_by": "ForecastProbabilities.require_sum_near_one",
        "message_tag": "[x-runtime-constraints:sum]",
    },
}

if TYPE_CHECKING:
    from trader.models import FootballMarket, ResearchAssessment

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
        # R2 (PR #118 P1-3): deterministic STABLE tie handling — equal
        # probabilities keep the fixed home > draw > away order. Ties
        # are legitimate forecasts, not schema-invalid payloads.
        order = {Outcome.HOME: 0, Outcome.DRAW: 1, Outcome.AWAY: 2}
        pairs = [
            (Outcome.HOME, self.home),
            (Outcome.DRAW, self.draw),
            (Outcome.AWAY, self.away),
        ]
        return sorted(
            pairs, key=lambda item: (-item[1], order[item[0]])
        )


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

        R2 (PR #118 P1-3): ties NO LONGER fail-closed — that policy
        censored legitimate forecast samples (0.50/0.25/0.25), against
        the #110 goal of keeping every forecast sample. Ties resolve
        by the deterministic stable tie-break in
        ``ForecastProbabilities.descending`` (home > draw > away).
        Ranking is a display/attribution projection only; the trading
        layer acts on net edge, and no edge means no order (size=0),
        so a tie can never silently manufacture a trade.
        """
        ordered = self.forecast_probabilities.descending()
        return (ordered[0][0], ordered[1][0], ordered[2][0])


class ResearchV2Error(ValueError):
    pass


def _reject_naive_timestamps(assessment: ResearchAssessmentV2) -> None:
    """#199: fail-closed on date-only / timezone-naive timestamps.

    Pydantic happily parses ``"2026-09-12"`` into a naive datetime, which
    is ambiguous (whose midnight?) and later explodes deep in storage
    (``_utc_datetime``), blocking an entire run's finalize. Reject at
    the acceptance boundary instead, so a date-only submission is a
    clean ``schema_invalid`` rather than a delayed crash. The shared
    ``Evidence`` model stays untouched (v1/v2 both use it); this check
    is v2-load-scoped by design.
    """

    def _require(value: datetime | None, field: str) -> None:
        # Issue #195: null published_at is rejected too — discovery-side
        # pre-cutoff filtering fail-closes on missing values
        # (UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE), so accepting null here
        # would silently produce permanently unjudgeable cases.
        if value is None:
            raise ResearchV2Error(
                f"{field} is required at the write boundary (missing "
                f"values make the case permanently unjudgeable) — "
                f"include an ISO-8601 timestamp with an explicit UTC "
                f"offset or 'Z'"
            )
        if value.tzinfo is None or value.utcoffset() is None:
            raise ResearchV2Error(
                f"{field} must be a timezone-aware ISO-8601 timestamp "
                f"(date-only values such as '2026-09-12' are ambiguous "
                f"and rejected — include an explicit UTC offset or 'Z')"
            )

    _require(assessment.researched_at, "researched_at")
    for index, item in enumerate(assessment.evidence):
        _require(item.published_at, f"evidence[{index}].published_at")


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
    _reject_naive_timestamps(assessment)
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
    _reject_naive_timestamps(assessment)
    return assessment


def market_midpoint_ranking(
    market: FootballMarket,
) -> tuple[Outcome, Outcome, Outcome]:
    """Deterministic market ranking from quote midpoints.

    R4 (PR #118): the deterministic Market Join projection used to
    derive v1-compatible legacy fields. Ties resolve with the same
    stable tie-break as ``ForecastProbabilities.descending``
    (home > draw > away).
    """
    def _mid(quote) -> Decimal:
        if quote.best_bid is not None and quote.best_ask is not None:
            return (quote.best_bid + quote.best_ask) / Decimal("2")
        if quote.best_ask is not None:
            return quote.best_ask
        if quote.best_bid is not None:
            return quote.best_bid
        return Decimal("0")

    order = {Outcome.HOME: 0, Outcome.DRAW: 1, Outcome.AWAY: 2}
    ranked = sorted(
        (quote for quote in market.quotes),
        key=lambda quote: (-_mid(quote), order[quote.outcome]),
    )
    return tuple(quote.outcome for quote in ranked)  # type: ignore[return-value]


def derive_v1_research(
    assessment: ResearchAssessmentV2, market: FootballMarket
) -> ResearchAssessment:
    """R4 (PR #118): deterministic v1-compatible ResearchAssessment.

    The v1.1.1 Paper baseline consumes the SAME frozen market-blind
    Research v2 + the SAME exact market snapshot — after Market Join
    the legacy fields (``ranking`` / ``market_consistency``) are
    DERIVED deterministically. A second research/model call for the
    baseline is structurally impossible through this path.
    """
    from trader.models import ResearchAssessment

    ranking = assessment.derived_ranking()
    market_ranking = market_midpoint_ranking(market)
    return ResearchAssessment(
        market_id=assessment.market_id,
        researched_at=assessment.researched_at,
        ranking=ranking,
        confidence=assessment.confidence,
        market_consistency=v1_compatible_market_consistency(
            ranking, market_ranking
        ),
        evidence=assessment.evidence,
        veto_reasons=assessment.veto_reasons,
        limitations=assessment.limitations,
        contrary_case=assessment.contrary_case,
        summary=assessment.summary,
    )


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
    # deterministic tie-break) inside the schema itself, sourced from the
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
    fp["x-runtime-constraints"] = dict(RUNTIME_ONLY_CONSTRAINTS)
    fp["description"] = (
        f"Market-blind 1X2 distribution. RUNTIME-ONLY constraint "
        f"(not expressible in plain JSON Schema, enforced fail-closed "
        f"by the runtime validator with the same constants): "
        f"{sum_c['constraint']} within tolerance "
        f"{sum_c['tolerance']}. Tied probabilities are VALID; ranking "
        f"is derived deterministically with a stable tie-break "
        f"(home > draw > away) and never gates sample acceptance. "
        f"See x-runtime-constraints."
    )
    # #199: declare the timezone-aware timestamp constraint (also not
    # expressible in plain JSON Schema — "format: date-time" accepts
    # naive values) on researched_at and evidence[].published_at, the
    # SAME fields the runtime validator (_reject_naive_timestamps)
    # enforces fail-closed at the load boundary.
    ts_constraint = {
        "required": "non-null",
        "timezone-aware": "required",
    }
    ts_description = (
        "REQUIRED, timezone-aware ISO-8601 timestamp. RUNTIME-ONLY "
        "constraint (not expressible in plain JSON Schema, enforced "
        "fail-closed by the runtime validator with the same constants): "
        "missing/null values AND naive or date-only values such as "
        "'2026-09-12' are rejected — include an explicit UTC offset or "
        "'Z'. Missing values make the case permanently unjudgeable "
        "(pre-cutoff evidence filtering drops them). See "
        "x-runtime-constraints."
    )
    ts_fields = [
        schema["properties"]["researched_at"],
        schema["properties"]["evidence"]["items"]["properties"]["published_at"],
    ]
    for node in ts_fields:
        node["x-runtime-constraints"] = dict(ts_constraint)
        node["description"] = ts_description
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
