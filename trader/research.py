import json
from pathlib import Path

from pydantic import ValidationError

from trader.models import Confidence, MarketConsistency, ResearchAssessment


class ResearchError(ValueError):
    pass


def load_research(path: Path, expected_market_id: str) -> ResearchAssessment:
    try:
        assessment = ResearchAssessment.model_validate(
            json.loads(path.read_text(encoding="utf-8"))
        )
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ResearchError(str(exc)) from exc

    if assessment.market_id != expected_market_id:
        raise ResearchError("research market_id does not match requested market")
    if not assessment.evidence:
        raise ResearchError("research requires at least one evidence source")
    return assessment


def research_is_tradeable(
    assessment: ResearchAssessment,
) -> tuple[bool, tuple[str, ...]]:
    reasons = list(assessment.veto_reasons)
    if assessment.confidence is Confidence.LOW:
        reasons.append("low research confidence")
    if assessment.market_consistency is not MarketConsistency.ALIGNED:
        reasons.append("AI ranking is not aligned with market ranking")
    return (not reasons, tuple(dict.fromkeys(reasons)))
