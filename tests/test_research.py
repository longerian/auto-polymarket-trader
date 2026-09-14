import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from trader.models import Confidence, ResearchAssessment
from trader.research import ResearchError, load_research, research_is_tradeable


@pytest.fixture
def fixtures() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def make_research():
    def _make_research(**overrides: object) -> ResearchAssessment:
        data: dict[str, object] = {
            "market_id": "m1",
            "researched_at": "2026-07-13T12:00:00Z",
            "ranking": ["home", "draw", "away"],
            "confidence": "high",
            "market_consistency": "aligned",
            "evidence": [
                {
                    "claim": "Home form supports the leading outcome.",
                    "source_url": "https://example.com/form",
                    "source_name": "Example Form Guide",
                    "published_at": "2026-07-13T08:00:00Z",
                    "supports": "home",
                    "reliability_note": "Independent source.",
                }
            ],
            "veto_reasons": [],
            "contrary_case": "Away transitions remain the main threat.",
            "summary": "Assessment summary.",
        }
        data.update(overrides)
        return ResearchAssessment.model_validate(data)

    return _make_research


def write_research(tmp_path: Path, **overrides: object) -> Path:
    data: dict[str, object] = {
        "market_id": "m1",
        "researched_at": "2026-07-13T12:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "Home form supports the leading outcome.",
                "source_url": "https://example.com/form",
                "source_name": "Example Form Guide",
                "published_at": "2026-07-13T08:00:00Z",
                "supports": "home",
                "reliability_note": "Independent source.",
            }
        ],
        "veto_reasons": [],
        "contrary_case": "Away transitions remain the main threat.",
        "summary": "Assessment summary.",
    }
    data.update(overrides)

    path = tmp_path / "research.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_high_aligned_research_is_tradeable(fixtures: Path):
    result = load_research(fixtures / "research_high_aligned.json", "m1")
    assert result.confidence is Confidence.HIGH
    assert research_is_tradeable(result) == (True, ())


def test_low_or_conflicting_research_is_rejected(make_research):
    low = make_research(confidence="low")
    conflict = make_research(market_consistency="conflict")
    assert research_is_tradeable(low)[0] is False
    assert research_is_tradeable(conflict)[0] is False


@pytest.mark.parametrize(
    "ranking",
    [
        ["home", "home", "away"],
        ["home", "draw"],
    ],
)
def test_duplicate_or_incomplete_ranking_is_rejected(ranking: list[str]):
    with pytest.raises(ValidationError):
        ResearchAssessment.model_validate(
            {
                "market_id": "m1",
                "researched_at": "2026-07-13T12:00:00Z",
                "ranking": ranking,
                "confidence": "high",
                "market_consistency": "aligned",
                "contrary_case": "Away transitions remain the main threat.",
                "summary": "Assessment summary.",
            }
        )


def test_load_research_rejects_missing_evidence(tmp_path: Path):
    path = write_research(tmp_path, evidence=[])
    with pytest.raises(ResearchError, match="evidence"):
        load_research(path, "m1")


def test_load_research_rejects_wrong_market_id(tmp_path: Path):
    path = write_research(tmp_path, market_id="m2")
    with pytest.raises(ResearchError, match="market_id"):
        load_research(path, "m1")


def test_load_research_rejects_malformed_timestamp(tmp_path: Path):
    path = write_research(tmp_path, researched_at="not a timestamp")
    with pytest.raises(ResearchError):
        load_research(path, "m1")


def test_load_research_rejects_empty_summary(tmp_path: Path):
    path = write_research(tmp_path, summary=" ")
    with pytest.raises(ResearchError):
        load_research(path, "m1")


def test_veto_reasons_make_research_untradeable(make_research):
    assessment = make_research(veto_reasons=["source reliability veto"])
    assert research_is_tradeable(assessment) == (False, ("source reliability veto",))


def test_tradeability_reasons_are_deduplicated_in_first_seen_order(make_research):
    assessment = make_research(
        confidence="low",
        market_consistency="conflict",
        veto_reasons=[
            "AI ranking is not aligned with market ranking",
            "low research confidence",
            "AI ranking is not aligned with market ranking",
        ],
    )
    assert research_is_tradeable(assessment) == (
        False,
        (
            "AI ranking is not aligned with market ranking",
            "low research confidence",
        ),
    )


# --- Issue #195: evidence published_at required at the v1 boundary ---------


def test_load_research_rejects_missing_published_at(tmp_path: Path):
    # Null published_at makes a case permanently unjudgeable
    # (UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE) — reject at write boundary.
    path = write_research(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["evidence"][0].pop("published_at", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ResearchError, match=r"published_at is required"):
        load_research(path, "m1")


def test_load_research_rejects_date_only_published_at(tmp_path: Path):
    path = write_research(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["evidence"][0]["published_at"] = "2026-09-12"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ResearchError, match=r"timezone-aware"):
        load_research(path, "m1")
