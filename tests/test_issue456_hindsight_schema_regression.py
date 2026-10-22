"""Issue #456 contract regression tests.

Derived from the 2026-10-22 hindsight drain schema violations and their
manual repairs (see issue #456 for the incident record):

- 4182985 (Levante vs Athletic): legacy schema shape — missing
  ``attribution_class`` / ``post_match_evidence`` entirely → validator
  exit 4; repaired version converts to current schema.
- 5436896 (Bayern vs Arsenal): free-text ``post_match_source_type``
  ("pre-match preview (retrospectively validated by 2-2 draw)") and
  ``evidence_diff_class`` = "research_gap" (not a legal diff class);
  repaired version uses legal enums.
- 5263867 / 5065336 (legacy stagings): non-enum source types
  (stats_aggregator / official league / broadcast_highlights ...);
  repaired versions map to the eight-enum vocabulary.

These tests pin the validator's fail-closed behavior on exactly those
violation shapes so a regression cannot silently re-admit them.
"""

import json
from pathlib import Path

import pytest


def _staging_write(tmp_path: Path, market_id: str, payload: dict) -> Path:
    from trader.delegation import hindsight_staging_path

    staging = hindsight_staging_path(tmp_path, market_id)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return staging


def _repaired_payload(market_id: str = "5436896") -> dict:
    """Post-repair shape (same as the promoted authoritative artifact)."""
    return {
        "market_id": market_id,
        "attribution_class": "research_gap",
        "post_match_evidence": [
            {
                "post_match_claim": "TNT 赛前预览在 cutoff 前公开了轮换信号",
                "post_match_source_url": "https://example.com/tnt-preview",
                "post_match_source_name": "TNT Sports",
                "post_match_source_type": "professional_media",
                "post_match_published_at": "2026-10-21T18:30:00Z",
                "reliability_note": "赛前公开报道，cutoff 前 26h",
            }
        ],
        "missing_signal_candidates": [
            {
                "post_match_claim": "TNT 赛前预览在 cutoff 前公开了轮换信号",
                "pre_match_source_url": "https://example.com/tnt-preview",
                "pre_match_published_at": "2026-10-21T18:30:00Z",
                "decision_cutoff_at": "2026-10-22T20:00:00Z",
                "evidence_diff_class": "未查",
                "original_evidence_ref": "absent",
            }
        ],
    }


# ── violation shapes (must fail closed) ────────────────────────────────


def test_free_text_source_type_rejected(tmp_path: Path) -> None:
    """5436896 violation: free-text source_type instead of the 8-enum."""
    from trader.delegation import HindsightValidationError, validate_hindsight_attribution

    payload = _repaired_payload()
    payload["post_match_evidence"][0]["post_match_source_type"] = (
        "pre-match preview (retrospectively validated by 2-2 draw)"
    )
    staging = _staging_write(tmp_path, "5436896", payload)
    with pytest.raises(HindsightValidationError, match="source_type invalid"):
        validate_hindsight_attribution(staging, "5436896")


@pytest.mark.parametrize(
    "bad_type",
    [
        "stats_aggregator",
        "official league",
        "official club",
        "match data provider",
        "broadcast_highlights",
        "club_fan_media",
        "fan_media_aggregator",
        "professional media",
    ],
)
def test_legacy_non_enum_source_types_rejected(tmp_path: Path, bad_type: str) -> None:
    """5065336 / 5263867 legacy stagings: every non-enum source_type fails."""
    from trader.delegation import HindsightValidationError, validate_hindsight_attribution

    payload = _repaired_payload("5065336")
    payload["post_match_evidence"][0]["post_match_source_type"] = bad_type
    staging = _staging_write(tmp_path, "5065336", payload)
    with pytest.raises(HindsightValidationError, match="source_type invalid"):
        validate_hindsight_attribution(staging, "5065336")


def test_research_gap_is_not_a_legal_diff_class(tmp_path: Path) -> None:
    """5436896 violation: evidence_diff_class = "research_gap" rejected."""
    from trader.delegation import HindsightValidationError, validate_hindsight_attribution

    payload = _repaired_payload()
    payload["missing_signal_candidates"][0]["evidence_diff_class"] = "research_gap"
    staging = _staging_write(tmp_path, "5436896", payload)
    with pytest.raises(HindsightValidationError, match="diff_class"):
        validate_hindsight_attribution(staging, "5436896")


def test_legacy_schema_shape_rejected(tmp_path: Path) -> None:
    """4182985 violation: legacy payload missing attribution_class and
    post_match_evidence entirely (old schema shape) fails closed."""
    from trader.delegation import HindsightValidationError, validate_hindsight_attribution

    payload = {
        "market_id": "4182985",
        "classification": "variance",  # legacy field name, now invalid
        "narrative": "比赛走势与预期大体一致，2-2 平局属正常波动",
        "evidence": [
            {
                "source": "https://example.com/match-report",
                "note": "post-hoc 验证的公开 match report",
            }
        ],
    }
    staging = _staging_write(tmp_path, "4182985", payload)
    with pytest.raises(HindsightValidationError):
        validate_hindsight_attribution(staging, "4182985")


# ── repaired shapes (must validate and promote) ────────────────────────


def test_repaired_bayern_arsenal_shape_validates(tmp_path: Path) -> None:
    from trader.delegation import validate_hindsight_attribution

    staging = _staging_write(tmp_path, "5436896", _repaired_payload("5436896"))
    validate_hindsight_attribution(staging, "5436896")


def test_repaired_legacy_enums_promote(tmp_path: Path) -> None:
    """5263867 repair shape: legacy enums mapped to the 8-enum vocabulary."""
    from trader.delegation import (
        hindsight_authoritative_path,
        promote_hindsight_attribution,
        validate_hindsight_attribution,
    )

    payload = _repaired_payload("5263867")
    payload["attribution_class"] = "execution_of_known_risk"
    payload["missing_signal_candidates"] = []
    # repaired mapping: stats_aggregator→match_data, broadcast_highlights→
    # official_match_report, fan_media→professional_media
    payload["post_match_evidence"][0]["post_match_source_type"] = "match_data"
    staging = _staging_write(tmp_path, "5263867", payload)
    validate_hindsight_attribution(staging, "5263867")
    final = promote_hindsight_attribution(staging, tmp_path, "5263867")
    assert final == hindsight_authoritative_path(tmp_path, "5263867")
    assert final.is_file()
