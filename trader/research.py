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
    # Issue #195: every evidence item must carry a timezone-aware
    # published_at at the write boundary. Discovery-side pre-cutoff
    # filtering fail-closes on missing published_at
    # (UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE), so accepting null here
    # would silently produce permanently unjudgeable cases. Same
    # fail-closed contract as the v2 boundary (research_v2.py).
    _require_published_at(assessment)
    return assessment


def _require_published_at(assessment: ResearchAssessment) -> None:
    for index, item in enumerate(assessment.evidence):
        if item.published_at is None:
            raise ResearchError(
                f"evidence[{index}].published_at is required at the "
                f"write boundary (missing values make the case "
                f"permanently unjudgeable) — include an ISO-8601 "
                f"timestamp with an explicit UTC offset or 'Z'"
            )
        if item.published_at.tzinfo is None or item.published_at.utcoffset() is None:
            raise ResearchError(
                f"evidence[{index}].published_at must be a timezone-aware "
                f"ISO-8601 timestamp (date-only values such as "
                f"'2026-09-12' are ambiguous and rejected)"
            )


def research_is_tradeable(
    assessment: ResearchAssessment,
) -> tuple[bool, tuple[str, ...]]:
    reasons = list(assessment.veto_reasons)
    if assessment.confidence is Confidence.LOW:
        reasons.append("low research confidence")
    if assessment.market_consistency is not MarketConsistency.ALIGNED:
        reasons.append("AI ranking is not aligned with market ranking")
    return (not reasons, tuple(dict.fromkeys(reasons)))
