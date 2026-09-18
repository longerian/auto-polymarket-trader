"""Frozen hypothesis specs for lessons (#215 §1, §2).

A lesson is NOT free-form text: before it can enter validation its
hypothesis is frozen into a structured, executable spec. The
deterministic :func:`hypothesis_fingerprint` (structural fields only —
never an LLM) supports dedup of synonymous lessons.

Five lesson types (each with its own validator, #215 §2):

- ``rate_comparison``     — e.g. league draw rate vs peer leagues
- ``conditional_rate``    — e.g. conditional subpopulation rate vs
                            league baseline
- ``model_calibration``   — forecast bucket calibration error +
                            economics (NOT raw hit rate vs 0.5)
- ``trading_edge``        — bucket ROI / realized edge / P&L
- ``process_invariant``   — deterministic contract checks

Data-source boundary (#215 §10): populations not covered by the
football warehouse (E0/E1/D1/SP1/I1/F1 → eng.1/eng.2/ger.1/esp.1/
ita.1/fra.1) or the strategy ledgers honestly validate to
INCONCLUSIVE with ``reason=source_not_available``.
"""
from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Canonical competition ids present in the football-data warehouse.
WAREHOUSE_LEAGUES: frozenset[str] = frozenset(
    {"eng.1", "eng.2", "ger.1", "esp.1", "ita.1", "fra.1"}
)


class LessonType(StrEnum):
    RATE_COMPARISON = "rate_comparison"
    CONDITIONAL_RATE = "conditional_rate"
    MODEL_CALIBRATION = "model_calibration"
    TRADING_EDGE = "trading_edge"
    PROCESS_INVARIANT = "process_invariant"


class SupportStatus(StrEnum):
    """#215 §6: support is one orthogonal dimension."""

    RAW = "raw"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"


class FreshnessStatus(StrEnum):
    """#215 §6: freshness is the other orthogonal dimension."""

    FRESH = "fresh"
    STALE = "stale"


class Gate(StrEnum):
    """Three-state validation verdict (#215 §3)."""

    SUPPORTED = "SUPPORTED"
    REFUTED = "REFUTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class Population(BaseModel):
    model_config = ConfigDict(extra="forbid")

    league: str | None = None
    peer_leagues: tuple[str, ...] = ()
    probability_bucket: tuple[float, float] | None = None


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["both_teams_prior_draw_rate_gt"]
    threshold: float = Field(ge=0.0, le=1.0)


class Comparator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["peer_leagues", "constant", "same_league_complement"]
    value: float | None = Field(default=None, ge=0.0, le=1.0)


# P2-1 (convergence review): same_league_complement — the comparator
# for "conditional subset vs the SAME league's non-conditional
# population" hypotheses (e.g. L006). Statistically cleaner than
# subset vs an unconditional baseline that CONTAINS the subset, and
# distinct from peer_leagues ("vs European peers"): statement /
# fingerprint / validator must answer the SAME question.


class Discovery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    #: Everything at/after this cutoff is holdout-territory and MUST
    #: NOT feed discovery-side estimation (#215 §5 anti self-验证).
    cutoff: str
    #: P2-7 (review): time range [start, end) of the OBSERVATION
    #: samples that produced the hypothesis. Validators assert that
    #: the validation window does not intersect it — discovery data
    #: must never self-certify the hypothesis it suggested.
    discovery_window: tuple[str, str] | None = None


class Actionability(BaseModel):
    """Intervention-surface hint for a supported lesson (追加裁定 §2).

    This is a **search-space hint**, never an execution command:

    - ``candidate_parameters`` carries parameter NAMES only — exact
      values are always proposed by the proposal itself and gated by
      the mutation budget, shadow evaluation and promotion gates;
    - ``expected_direction`` may only say ``increase``/``decrease``.

    A supported lesson with empty/absent actionability remains valid
    research/evolution evidence; it simply does not force a proposal.
    """

    model_config = ConfigDict(extra="forbid")

    strategy_keys: tuple[str, ...] = ()
    candidate_parameters: tuple[str, ...] = ()
    expected_direction: dict[str, Literal["increase", "decrease"]] = (
        Field(default_factory=dict)
    )

    @model_validator(mode="after")
    def direction_keys_within_candidates(self) -> Actionability:
        unknown = set(self.expected_direction) - set(self.candidate_parameters)
        if unknown:
            raise ValueError(
                f"expected_direction keys not in candidate_parameters: "
                f"{sorted(unknown)}"
            )
        return self


class HypothesisSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    population: Population
    condition: Condition | None = None
    metric: str
    comparator: Comparator
    direction: Literal["greater", "less"]
    #: Minimum meaningful effect (absolute, e.g. +3pp draw lift).
    min_effect: float = Field(gt=0.0, le=1.0)
    #: Sample floor below which the lesson can never leave INCONCLUSIVE.
    n_min: int = Field(default=30, ge=1)
    #: Re-validation period (#215 §6 freshness / T1 decay).
    revalidate_every_days: int = Field(default=365, ge=1)
    #: Validator-specific extras (e.g. invariant name, economics flag).
    params: dict[str, Any] = Field(default_factory=dict)


class Lesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    statement: str
    lesson_type: LessonType
    hypothesis: HypothesisSpec
    discovery: Discovery
    origin: str = "lessons-learned.md"
    created_at: str
    #: Intervention-surface hint (追加裁定 §2). Optional: lessons that
    #: cannot map onto tunable parameters may omit it.
    actionability: Actionability | None = None
    #: #269 version-chain link, frozen at creation: the lesson this
    #: one supersedes (same population/metric, materially moved
    #: evidence). Audit SSOT is the ``lesson_superseded`` EVENT in
    #: the registry log; this field records the creation-time intent
    #: and must agree with it.
    supersedes: str | None = None
    #: #269: discovery-side observed statistics that motivated the
    #: lesson (e.g. the hindsight calibration snapshot). Advisory
    #: metadata only — NOT part of :func:`hypothesis_fingerprint`
    #: (which stays structural) and NOT projected into research
    #: prompts (the #253 injection whitelist drops it).
    observed_stats: dict[str, Any] | None = None


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def hypothesis_fingerprint(lesson: Lesson) -> str:
    """Deterministic fingerprint over structural fields only (#215 §1).

    ``lesson_type + population + condition + metric + comparator +
    direction + min_effect`` — deliberately excludes narrative
    ``statement`` so structurally identical lessons dedup even when
    worded differently. LLM similarity may only *suggest* duplicates;
    it can never auto-declare synonymy.
    """
    h = lesson.hypothesis
    payload = {
        "lesson_type": lesson.lesson_type.value,
        "population": h.population.model_dump(),
        "condition": h.condition.model_dump() if h.condition else None,
        "metric": h.metric,
        "comparator": h.comparator.model_dump(),
        "direction": h.direction,
        "min_effect": h.min_effect,
        # N-3 (review round 2): params discriminate otherwise-equal
        # hypotheses (e.g. different process_invariant names) so
        # distinct invariants are not misjudged as duplicates.
        "params": h.params,
    }
    return "sha256:" + hashlib.sha256(_canonical(payload).encode()).hexdigest()


def is_warehouse_league(league: str) -> bool:
    """True when the league is inside the football-data coverage set."""
    return league in WAREHOUSE_LEAGUES


#: P2-2 (final review): strict per-LessonType metric/comparator
#: contract. A frozen hypothesis whose (metric, comparator) pair is
#: not listed here does not match its validator's semantics and is
#: ``invalid_spec`` (fail-closed) — validators never silently test
#: something other than what was frozen.
LESSON_TYPE_CONTRACTS: dict[str, dict[str, frozenset[str]]] = {
    "rate_comparison": {
        "metrics": frozenset({"draw_rate"}),
        "comparators": frozenset({"peer_leagues", "constant"}),
    },
    "conditional_rate": {
        "metrics": frozenset({"draw_rate"}),
        "comparators": frozenset(
            {"peer_leagues", "constant", "same_league_complement"}
        ),
    },
    "model_calibration": {
        "metrics": frozenset({"calibration_error"}),
        "comparators": frozenset({"constant"}),
    },
    "trading_edge": {
        "metrics": frozenset({"roi"}),
        "comparators": frozenset({"constant"}),
    },
    "process_invariant": {
        "metrics": frozenset({"pit_provenance"}),
        "comparators": frozenset({"constant"}),
    },
}


def spec_contract_violation(lesson: Lesson) -> str | None:
    """Return a machine-readable contract reason, or None if valid."""
    h = lesson.hypothesis
    contract = LESSON_TYPE_CONTRACTS.get(lesson.lesson_type.value)
    if contract is None:
        return f"invalid_spec:unknown_lesson_type:{lesson.lesson_type.value}"
    if h.metric not in contract["metrics"]:
        return f"invalid_spec:metric_not_allowed_for_type:{h.metric}"
    if h.comparator.type not in contract["comparators"]:
        return f"invalid_spec:comparator_not_allowed_for_type:{h.comparator.type}"
    if lesson.lesson_type.value == "conditional_rate" and h.condition is None:
        return "invalid_spec:conditional_rate_requires_condition"
    if (
        lesson.lesson_type.value == "process_invariant"
        and not isinstance(h.params.get("invariant"), str)
    ):
        return "invalid_spec:process_invariant_requires_invariant_param"
    if h.comparator.type == "constant" and h.comparator.value is None:
        return "invalid_spec:constant_comparator_requires_value"
    return None
