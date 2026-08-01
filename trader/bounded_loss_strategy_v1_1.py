from dataclasses import dataclass
from decimal import Decimal

from trader.bounded_loss_strategy import build_bounded_loss_candidate
from trader.models import (
    FootballMarket,
    MarketConsistency,
    Outcome,
    ResearchAssessment,
    StrategyCandidate,
)
from trader.strategy import normalized_probabilities

ONE = Decimal("1")
ZERO = Decimal("0")


@dataclass(frozen=True)
class MarketStrength:
    leader: Outcome
    leader_probability: Decimal
    runner_up_probability: Decimal
    gap: Decimal
    risk_budget_multiplier: Decimal
    tier: str


def assess_market_strength(
    market: FootballMarket,
    *,
    minimum_top_probability: Decimal,
    minimum_top_gap: Decimal,
    strong_top_probability: Decimal,
    strong_top_gap: Decimal,
    standard_risk_multiplier: Decimal,
    strong_risk_multiplier: Decimal,
) -> MarketStrength:
    _validate_thresholds(
        minimum_top_probability=minimum_top_probability,
        minimum_top_gap=minimum_top_gap,
        strong_top_probability=strong_top_probability,
        strong_top_gap=strong_top_gap,
        standard_risk_multiplier=standard_risk_multiplier,
        strong_risk_multiplier=strong_risk_multiplier,
    )
    probabilities = normalized_probabilities(market)
    ordered = sorted(
        probabilities,
        key=lambda outcome: probabilities[outcome],
        reverse=True,
    )
    leader, runner_up = ordered[:2]
    leader_probability = probabilities[leader]
    runner_up_probability = probabilities[runner_up]
    gap = leader_probability - runner_up_probability
    if gap == ZERO:
        raise ValueError("market leader is ambiguous")

    if (
        leader_probability >= strong_top_probability
        and gap >= strong_top_gap
    ):
        return MarketStrength(
            leader=leader,
            leader_probability=leader_probability,
            runner_up_probability=runner_up_probability,
            gap=gap,
            risk_budget_multiplier=strong_risk_multiplier,
            tier="strong",
        )
    if (
        leader_probability >= minimum_top_probability
        and gap >= minimum_top_gap
    ):
        return MarketStrength(
            leader=leader,
            leader_probability=leader_probability,
            runner_up_probability=runner_up_probability,
            gap=gap,
            risk_budget_multiplier=standard_risk_multiplier,
            tier="standard",
        )
    raise ValueError(
        "market leader is not decisive enough: "
        f"top={leader_probability:.4f}, gap={gap:.4f}"
    )


def build_market_consensus_candidate(
    market: FootballMarket,
    research: ResearchAssessment,
    *,
    max_loss_fraction: Decimal,
    minimum_top_probability: Decimal,
    minimum_top_gap: Decimal,
    strong_top_probability: Decimal,
    strong_top_gap: Decimal,
    standard_risk_multiplier: Decimal,
    strong_risk_multiplier: Decimal,
) -> StrategyCandidate:
    strength = assess_market_strength(
        market,
        minimum_top_probability=minimum_top_probability,
        minimum_top_gap=minimum_top_gap,
        strong_top_probability=strong_top_probability,
        strong_top_gap=strong_top_gap,
        standard_risk_multiplier=standard_risk_multiplier,
        strong_risk_multiplier=strong_risk_multiplier,
    )
    if research.ranking[0] is not strength.leader:
        raise ValueError("research top outcome conflicts with market leader")
    if research.veto_reasons:
        raise ValueError("research contains a hard veto")

    candidate = build_bounded_loss_candidate(
        market,
        research,
        max_loss_fraction,
    )
    return candidate.model_copy(
        update={
            "risk_budget_multiplier": strength.risk_budget_multiplier,
            "rationale": (
                "market-consensus bounded-loss strategy: buy "
                f"{strength.leader.value} YES; {strength.tier} market signal "
                f"(normalized top {strength.leader_probability:.4f}, "
                f"gap {strength.gap:.4f}); use "
                f"{strength.risk_budget_multiplier * Decimal('100')}% of the "
                "per-match risk budget and keep the remaining wallet cash reusable"
            ),
        }
    )


def research_blockers(
    market: FootballMarket,
    research: ResearchAssessment,
    *,
    minimum_evidence_sources: int,
    minimum_top_probability: Decimal,
    minimum_top_gap: Decimal,
    strong_top_probability: Decimal,
    strong_top_gap: Decimal,
    standard_risk_multiplier: Decimal,
    strong_risk_multiplier: Decimal,
) -> tuple[str, ...]:
    blockers = list(research.veto_reasons)
    if research.market_consistency is not MarketConsistency.ALIGNED:
        blockers.append("research top outcome conflicts with market leader")
    unique_sources = {item.source_url for item in research.evidence}
    unique_publishers = {
        item.source_name.strip().casefold() for item in research.evidence
    }
    if (
        len(unique_sources) < minimum_evidence_sources
        or len(unique_publishers) < minimum_evidence_sources
    ):
        blockers.append(
            "research requires at least "
            f"{minimum_evidence_sources} independent publishers"
        )
    try:
        strength = assess_market_strength(
            market,
            minimum_top_probability=minimum_top_probability,
            minimum_top_gap=minimum_top_gap,
            strong_top_probability=strong_top_probability,
            strong_top_gap=strong_top_gap,
            standard_risk_multiplier=standard_risk_multiplier,
            strong_risk_multiplier=strong_risk_multiplier,
        )
    except ValueError as exc:
        blockers.append(str(exc))
    else:
        if research.ranking[0] is not strength.leader:
            blockers.append("research top outcome conflicts with market leader")
    return tuple(dict.fromkeys(blockers))


def _validate_thresholds(
    *,
    minimum_top_probability: Decimal,
    minimum_top_gap: Decimal,
    strong_top_probability: Decimal,
    strong_top_gap: Decimal,
    standard_risk_multiplier: Decimal,
    strong_risk_multiplier: Decimal,
) -> None:
    for name, value in (
        ("minimum_top_probability", minimum_top_probability),
        ("minimum_top_gap", minimum_top_gap),
        ("strong_top_probability", strong_top_probability),
        ("strong_top_gap", strong_top_gap),
        ("standard_risk_multiplier", standard_risk_multiplier),
        ("strong_risk_multiplier", strong_risk_multiplier),
    ):
        if not ZERO < value <= ONE:
            raise ValueError(f"{name} must be between zero and one")
    if strong_top_probability < minimum_top_probability:
        raise ValueError("strong_top_probability must not be below minimum")
    if strong_top_gap < minimum_top_gap:
        raise ValueError("strong_top_gap must not be below minimum")
    if strong_risk_multiplier < standard_risk_multiplier:
        raise ValueError("strong_risk_multiplier must not be below standard")
