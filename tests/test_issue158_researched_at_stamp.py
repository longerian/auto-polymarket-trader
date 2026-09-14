"""Issue #158 SLA audit follow-up: researched_at must be promote-stamped.

The specialist producer sometimes wrote a LOCAL wall-clock time suffixed
``Z`` into the assessment (mislabeled timestamp), so the audit had to fall
back to file mtime. Fix: the promote step deterministically stamps the real
UTC promote time into the JSON before the atomic replace — for BOTH the v1
and v2 promote paths.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.delegation import promote_valid_research, promote_valid_research_v2
from trader.research import ResearchError


def _write_staging_v1(path: Path, market_id: str = "m123", researched_at="2026-09-12T20:15:00Z") -> None:
    payload = {
        "market_id": market_id,
        "researched_at": researched_at,
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home side in strong form",
                "source_url": "https://example.com/item",
                "source_name": "Example Sports",
                "published_at": "2026-09-10T00:00:00Z",
                "supports": "home",
                "reliability_note": "primary local source",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away counterattack risk",
        "summary": "home favorite",
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_promote_v1_stamps_researched_at_with_utc(tmp_path):
    staging = tmp_path / ".staging" / "m001.json"
    _write_staging_v1(staging, researched_at="2026-09-12T20:15:00Z")  # mislabeled local time
    final = tmp_path / "research" / "m001.json"

    before = datetime.now(UTC)
    promote_valid_research(staging, final, "m123")
    after = datetime.now(UTC)

    data = json.loads(final.read_text(encoding="utf-8"))
    stamped = datetime.fromisoformat(data["researched_at"].replace("Z", "+00:00"))
    assert stamped.tzinfo is not None
    assert before - timedelta(seconds=5) <= stamped <= after + timedelta(seconds=5)
    # research payload preserved
    assert data["market_id"] == "m123"
    assert data["ranking"] == ["home", "draw", "away"]


def test_promote_v1_replaces_offset_local_timestamp(tmp_path):
    staging = tmp_path / ".staging" / "m002.json"
    _write_staging_v1(staging, researched_at="2026-09-12T20:15:00+08:00")
    final = tmp_path / "research" / "m002.json"

    promote_valid_research(staging, final, "m123")

    data = json.loads(final.read_text(encoding="utf-8"))
    # promote stamp always ends in Z (explicit UTC)
    assert data["researched_at"].endswith("Z")


def test_promote_v1_invalid_artifact_not_stamped_nor_promoted(tmp_path):
    staging = tmp_path / ".staging" / "m003.json"
    payload = {"market_id": "wrong", "researched_at": "2026-09-12T20:15:00Z"}
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    final = tmp_path / "research" / "m003.json"

    with pytest.raises(ResearchError):
        promote_valid_research(staging, final, "m123")

    assert not final.exists()
    assert staging.is_file()


def test_promote_v2_stamps_researched_at_with_utc(tmp_path):
    from trader.research_v2 import ResearchV2Error  # noqa: F401

    evidence = [
        {
            "claim": "home side in strong form",
            "source_url": "https://example.com/news",
            "source_name": "Example",
            "published_at": "2026-09-10T00:00:00Z",
        }
    ]
    payload = {
        "market_id": "m1",
        "researched_at": "2026-09-12T20:15:00Z",  # mislabeled local time
        "forecast_probabilities": {"home": "0.60", "draw": "0.25", "away": "0.15"},
        "confidence": "medium",
        "evidence": evidence,
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away counterattack risk",
        "summary": "home favorite",
    }
    staging = tmp_path / ".staging" / "m001.json"
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    final = tmp_path / "research" / "m001.json"

    before = datetime.now(UTC)
    promote_valid_research_v2(staging, final, "m1")
    after = datetime.now(UTC)

    data = json.loads(final.read_text(encoding="utf-8"))
    stamped = datetime.fromisoformat(data["researched_at"].replace("Z", "+00:00"))
    assert stamped.tzinfo is not None
    assert before - timedelta(seconds=5) <= stamped <= after + timedelta(seconds=5)
    # v2 research payload preserved
    assert data["forecast_probabilities"]["home"] == "0.60"
