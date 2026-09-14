"""Issue #110 Phase A: ResearchAssessment schema v2 (market-blind).

Acceptance (issue #110 §二, §十二-1/11):

- v2 schema adds full H/D/A ``forecast_probabilities`` with [0,1] and
  sum=1 (small explicit tolerance) constraints.
- ``ranking`` is consistent with the probability ordering (v2 derives
  it deterministically instead of trusting a duplicated model field).
- Negative-result assets (#104) survive: evidence / veto_reasons /
  limitations / contrary_case / summary.
- v1 schema stays immutable: v1 model, contract and snapshot hash are
  untouched; contract registry is add-only.
- v2 research producer context is market-price blind: no q / bid / ask /
  market leader / market_consistency may leak into the research
  envelope. ``market_consistency`` is NOT part of v2 research; it is
  derived deterministically after Market Join.
- v2 SSOT reuses the #108 mechanism: Pydantic model -> JSON Schema
  projection -> canonical hash -> immutable snapshot + hash registry.
"""

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from trader.market_blind import (
    FORBIDDEN_MARKET_CONTEXT_KEYS,
    MarketBlindnessViolation,
    assert_market_blind,
    build_t24_envelope_v2,
)
from trader.models import Evidence, Outcome
from trader.research_contract import (
    RESEARCH_ASSESSMENT_CONTRACTS,
    RESEARCH_SNAPSHOT_HASHES,
    contract_for,
    research_schema_hash,
    snapshot_path,
)
from trader.research_v2 import (
    PROBABILITY_SUM_TOLERANCE,
    RESEARCH_ASSESSMENT_CONTRACT_VERSION_V2,
    ResearchAssessmentV2,
    current_research_v2_json_schema,
    load_research_v2,
    research_v2_schema_descriptor,
    snapshot_v2_path,
    v1_compatible_market_consistency,
)

# --- helpers ---------------------------------------------------------------


def _probabilities(home="0.45", draw="0.30", away="0.25") -> dict[str, Decimal]:
    return {
        "home": Decimal(home),
        "draw": Decimal(draw),
        "away": Decimal(away),
    }


def _payload(**overrides) -> dict:
    payload = {
        "market_id": "m-001",
        "researched_at": "2026-08-29T00:00:00+00:00",
        "forecast_probabilities": {
            "home": "0.45",
            "draw": "0.30",
            "away": "0.25",
        },
        "confidence": "medium",
        "evidence": [
            {
                "claim": "home side has full squad",
                "source_url": "https://example.com/news",
                "source_name": "Example",
                "published_at": "2026-08-28T00:00:00+00:00",
            }
        ],
        "veto_reasons": [],
        "limitations": ["no live training data"],
        "contrary_case": "away counterattack risk remains",
        "summary": "home edge, moderate confidence",
    }
    payload.update(overrides)
    return payload


# --- schema v2 model --------------------------------------------------------


def test_v2_accepts_valid_probability_distribution() -> None:
    assessment = ResearchAssessmentV2.model_validate(_payload())
    assert assessment.forecast_probabilities.home == Decimal("0.45")
    assert assessment.confidence.value == "medium"


def test_v2_rejects_probability_out_of_range() -> None:
    payload = _payload(
        forecast_probabilities={"home": "1.2", "draw": "-0.1", "away": "-0.1"}
    )
    with pytest.raises(ValidationError):
        ResearchAssessmentV2.model_validate(payload)


def test_v2_rejects_probabilities_not_summing_to_one() -> None:
    payload = _payload(
        forecast_probabilities={"home": "0.5", "draw": "0.3", "away": "0.3"}
    )
    with pytest.raises(ValidationError):
        ResearchAssessmentV2.model_validate(payload)


def test_v2_allows_explicit_small_sum_tolerance() -> None:
    payload = _payload(
        forecast_probabilities={"home": "0.45", "draw": "0.30", "away": "0.250001"}
    )
    assessment = ResearchAssessmentV2.model_validate(payload)
    assert assessment is not None
    assert PROBABILITY_SUM_TOLERANCE == Decimal("0.001")


def test_v2_requires_all_three_outcomes() -> None:
    payload = _payload(
        forecast_probabilities={"home": "0.5", "draw": "0.5"}
    )
    with pytest.raises(ValidationError):
        ResearchAssessmentV2.model_validate(payload)


def test_v2_derived_ranking_is_deterministic_from_probabilities() -> None:
    assessment = ResearchAssessmentV2.model_validate(_payload())
    assert assessment.derived_ranking() == (
        Outcome.HOME,
        Outcome.DRAW,
        Outcome.AWAY,
    )
    flipped = ResearchAssessmentV2.model_validate(
        _payload(
            forecast_probabilities={"home": "0.2", "draw": "0.3", "away": "0.5"}
        )
    )
    assert flipped.derived_ranking() == (
        Outcome.AWAY,
        Outcome.DRAW,
        Outcome.HOME,
    )


def test_v2_ties_are_valid_and_rank_stably() -> None:
    # R2 (PR #118 P1-3): tied probabilities are a legitimate forecast
    # (0.50/0.25/0.25) — the sample is NEVER censored. Ranking uses a
    # deterministic stable tie-break (home > draw > away).
    assessment = ResearchAssessmentV2.model_validate(
        _payload(
            forecast_probabilities={"home": "0.4", "draw": "0.4", "away": "0.2"}
        )
    )
    assert assessment.derived_ranking() == (Outcome.HOME, Outcome.DRAW, Outcome.AWAY)
    bottom_tie = ResearchAssessmentV2.model_validate(
        _payload(
            forecast_probabilities={"home": "0.6", "draw": "0.2", "away": "0.2"}
        )
    )
    assert bottom_tie.derived_ranking() == (Outcome.HOME, Outcome.DRAW, Outcome.AWAY)
    all_tie = ResearchAssessmentV2.model_validate(
        _payload(
            forecast_probabilities={
                "home": "0.333333", "draw": "0.333333", "away": "0.333334"
            }
        )
    )
    assert all_tie.derived_ranking() == (Outcome.AWAY, Outcome.HOME, Outcome.DRAW)


def test_v2_has_no_market_consistency_field() -> None:
    model_fields = set(ResearchAssessmentV2.model_fields)
    assert "market_consistency" not in model_fields
    # negative-result assets survive (#104)
    for field in ("evidence", "veto_reasons", "limitations", "contrary_case", "summary"):
        assert field in model_fields


def test_v2_evidence_reuses_v1_evidence_contract() -> None:
    assessment = ResearchAssessmentV2.model_validate(_payload())
    assert isinstance(assessment.evidence[0], Evidence)


def test_load_research_v2_enforces_market_identity_and_evidence(
    tmp_path: Path,
) -> None:
    import json

    path = tmp_path / "research.json"
    path.write_text(json.dumps(_payload()), encoding="utf-8")
    assessment = load_research_v2(path, expected_market_id="m-001")
    assert assessment.market_id == "m-001"
    with pytest.raises(Exception):
        load_research_v2(path, expected_market_id="m-other")
    empty = _payload(evidence=[])
    path.write_text(json.dumps(empty), encoding="utf-8")
    with pytest.raises(Exception):
        load_research_v2(path, expected_market_id="m-001")


# --- market_consistency derived after Market Join ---------------------------


def test_market_consistency_is_derived_deterministically() -> None:
    assessment = ResearchAssessmentV2.model_validate(_payload())
    # research ranks home > draw > away; market ranking home > away > draw
    market_ranking = (Outcome.HOME, Outcome.AWAY, Outcome.DRAW)
    consistency = v1_compatible_market_consistency(
        assessment.derived_ranking(), market_ranking
    )
    assert consistency.value == "aligned"
    market_ranking_conflict = (Outcome.AWAY, Outcome.HOME, Outcome.DRAW)
    conflict = v1_compatible_market_consistency(
        assessment.derived_ranking(), market_ranking_conflict
    )
    assert conflict.value == "conflict"


# --- market-blind context guard ---------------------------------------------


def test_assert_market_blind_rejects_leaked_market_context() -> None:
    with pytest.raises(MarketBlindnessViolation):
        assert_market_blind({"candidate": {"best_ask": "0.55"}})
    with pytest.raises(MarketBlindnessViolation):
        assert_market_blind({"context": {"market_leader": "home"}})
    with pytest.raises(MarketBlindnessViolation):
        assert_market_blind({"deep": {"nested": {"q_mid": 0.5}}})
    with pytest.raises(MarketBlindnessViolation):
        assert_market_blind({"notes": {"market_consistency": "aligned"}})


def test_assert_market_blind_accepts_clean_context() -> None:
    clean = {
        "candidate": {
            "competition": "epl",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "kickoff_utc": "2026-08-30T15:00:00+00:00",
            "question": "Who wins?",
            "market_id": "m-001",
            "rules": "90 minutes",
        },
    }
    assert_market_blind(clean) is None


def test_forbidden_keys_cover_quotes_prices_leader_and_consistency() -> None:
    lowered = {key for key in FORBIDDEN_MARKET_CONTEXT_KEYS}
    assert "q_mid" in lowered
    assert "q_mid" in lowered and "best_bid" in lowered and "best_ask" in lowered
    assert "market_leader" in lowered
    assert "market_consistency" in lowered
    assert "spread" in lowered


# --- market-blind v2 envelope ------------------------------------------------


def test_build_t24_envelope_v2_is_market_blind_and_carries_v2_schema(
    tmp_path: Path,
) -> None:
    import json
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    candidate = SimpleNamespace(
        candidate_key="epl-ars-che",
        competition="epl",
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff_utc=datetime(2026, 8, 30, 15, 0, tzinfo=UTC),
        question="Arsenal vs Chelsea: who wins?",
        market_id="m-001",
        rules="90 minute result",
    )
    task_id, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
    )
    assert task_id
    envelope = json.loads(msg_path.read_text(encoding="utf-8").split("\n", 1)[1])
    assert_market_blind(envelope)
    descriptor = research_v2_schema_descriptor()
    assert envelope["output_schema_version"] == RESEARCH_ASSESSMENT_CONTRACT_VERSION_V2
    assert envelope["output_schema_hash"] == descriptor["schema_hash"]
    assert envelope["market_blind_contract"] is True
    assert envelope["output_constraints"] == {"expected_market_id": "m-001"}
    _ = timedelta


# --- #108 SSOT mechanism reuse ----------------------------------------------


def test_v2_contract_registered_add_only_and_v1_immutable() -> None:
    assert 2 in RESEARCH_ASSESSMENT_CONTRACTS
    v1 = contract_for(1)
    assert "market_consistency" in v1["top_level"]
    assert "forecast_probabilities" not in v1["top_level"]
    v2 = contract_for(2)
    assert "forecast_probabilities" in v2["top_level"]
    assert "market_consistency" not in v2["top_level"]
    with pytest.raises(ValueError):
        contract_for(3)


def test_v1_snapshot_hash_registry_untouched() -> None:
    assert RESEARCH_SNAPSHOT_HASHES[1] == (
        "sha256:80f80ec08fc0bc591f3df64e9bec87a76b9f25e3cbb58256ad8511955bd64877"
    )
    assert snapshot_path(1).name == "v1.json"


def test_v2_snapshot_matches_registered_hash_and_projection() -> None:
    import json

    path = snapshot_v2_path()
    assert path.name == "v2.json"
    assert path.exists(), "v2 snapshot must be committed alongside the code"
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    assert snapshot["json_schema"] == current_research_v2_json_schema()
    assert snapshot["schema_hash"] == RESEARCH_SNAPSHOT_HASHES[2]
    assert RESEARCH_SNAPSHOT_HASHES[2] == research_schema_hash(
        snapshot["json_schema"]
    )
    assert RESEARCH_SNAPSHOT_HASHES[2] == research_schema_hash(
        current_research_v2_json_schema()
    )


def test_v2_projection_contains_probability_constraints() -> None:
    schema = current_research_v2_json_schema()
    props = schema["properties"]["forecast_probabilities"]
    assert props.get("additionalProperties") is False
    assert set(props["properties"]) == {"home", "draw", "away"}
    for outcome in ("home", "draw", "away"):
        numeric = props["properties"][outcome]["anyOf"][0]
        assert numeric["minimum"] == 0
        assert numeric["maximum"] == 1
        assert numeric["type"] == "number"
