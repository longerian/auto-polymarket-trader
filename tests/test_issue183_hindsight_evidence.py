"""Issue #183: hindsight-gaps attributions as the 10th evidence source.

Hermetic regression tests (tmp_path fixtures only — no reliance on any
local data/hindsight-gaps content):

- deterministic NOOP on missing/empty attributions directory
- aggregation correctness (per-category counts, leagues, time range,
  distinct markets, win/loss correlation)
- fail-closed anti-leakage boundary at aggregation time
- evidence watermark anti-spam semantics for hindsight patterns,
  exercised through run_evolution_review end-to-end
- collect_evidence integration (hindsight_dir override)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from trader.evidence_watermark import (
    artifact_fingerprint,
    check_artifact_watermark,
    record_artifact_seen,
)
from trader.evolution_evidence import _collect_hindsight_patterns, collect_evidence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _attribution(
    market_id: str,
    *,
    attribution_class: str = "research_gap",
    league: str | None = None,
    decision_hit: bool | None = None,
    candidates: list[dict] | None = None,
) -> dict:
    payload: dict = {
        "market_id": market_id,
        "attribution_class": attribution_class,
        "post_match_evidence": [
            {
                "post_match_claim": "claim",
                "post_match_source_url": "https://example.com/x",
                "post_match_source_name": "Example",
                "post_match_source_type": "professional_media",
                "post_match_published_at": "2026-08-30T20:00:00+00:00",
                "reliability_note": "ok",
            }
        ],
        "missing_signal_candidates": candidates or [],
    }
    if league is not None:
        payload["league"] = league
    if decision_hit is not None:
        payload["decision_hit"] = decision_hit
    return payload


def _candidate(
    *,
    diff_class: str = "未查",
    published: str = "2026-08-29T10:00:00+00:00",
    cutoff: str = "2026-08-29T18:00:00+00:00",
) -> dict:
    return {
        "post_match_claim": "claim",
        "pre_match_source_url": "https://example.com/pre",
        "pre_match_published_at": published,
        "decision_cutoff_at": cutoff,
        "evidence_diff_class": diff_class,
        "original_evidence_ref": "research/market",
    }


def _write(root: Path, market_id: str, payload: dict) -> None:
    d = root / "attributions"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{market_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


class TestNoopSemantics:
    def test_missing_directory(self, tmp_path: Path) -> None:
        result = _collect_hindsight_patterns(tmp_path / "hindsight-gaps")
        assert result == {
            "available": False,
            "attribution_count": 0,
            "signal_category_breakdown": {},
            "provenance": str(
                tmp_path / "hindsight-gaps" / "attributions"
            ),
        }

    def test_empty_attributions_directory(self, tmp_path: Path) -> None:
        root = tmp_path / "hindsight-gaps"
        (root / "attributions").mkdir(parents=True)
        result = _collect_hindsight_patterns(root)
        assert result["available"] is False
        assert result["attribution_count"] == 0
        assert result["signal_category_breakdown"] == {}

    def test_corrupt_and_malformed_files_skipped(self, tmp_path: Path) -> None:
        root = tmp_path / "hindsight-gaps"
        d = root / "attributions"
        d.mkdir(parents=True)
        (d / "bad.json").write_text("not json", encoding="utf-8")
        (d / "list.json").write_text("[1, 2]", encoding="utf-8")
        result = _collect_hindsight_patterns(root)
        assert result["available"] is False
        assert result["attribution_count"] == 0


class TestAggregation:
    def test_counts_leagues_time_range(self, tmp_path: Path) -> None:
        root = tmp_path / "hindsight-gaps"
        _write(
            root,
            "m1",
            _attribution(
                "m1",
                league="premier_league",
                decision_hit=False,
                candidates=[
                    _candidate(diff_class="未查"),
                    _candidate(diff_class="被淹没"),
                ],
            ),
        )
        _write(
            root,
            "m2",
            _attribution(
                "m2",
                league="ligue_1",
                decision_hit=False,
                candidates=[
                    _candidate(
                        diff_class="未查",
                        published="2026-08-27T10:00:00+00:00",
                        cutoff="2026-08-28T18:00:00+00:00",
                    )
                ],
            ),
        )
        # non research_gap attribution: counted, no candidates aggregated
        _write(
            root,
            "m3",
            _attribution("m3", attribution_class="match_variance", league="bundesliga"),
        )

        result = _collect_hindsight_patterns(root)
        assert result["available"] is True
        assert result["attribution_count"] == 3

        breakdown = result["signal_category_breakdown"]
        assert set(breakdown) == {"未查", "被淹没"}

        wei = breakdown["未查"]
        assert wei["count"] == 2
        assert wei["distinct_markets"] == 2
        assert wei["market_ids"] == ["m1", "m2"]
        assert wei["leagues"] == {"ligue_1": 1, "premier_league": 1}
        assert wei["first_decision_cutoff_at"] == "2026-08-28T18:00:00+00:00"
        assert wei["last_decision_cutoff_at"] == "2026-08-29T18:00:00+00:00"

        drowned = breakdown["被淹没"]
        assert drowned["count"] == 1
        assert drowned["market_ids"] == ["m1"]

        corr = result["win_loss_correlation"]
        assert corr["未查"] == {
            "win_markets": 0,
            "loss_markets": 2,
            "unknown_outcome_markets": 0,
        }
        # m3 has no outcome fields and no candidates — only reachable via
        # other categories, so it stays out of the correlation table.

    def test_unknown_outcome_when_fields_absent(self, tmp_path: Path) -> None:
        root = tmp_path / "hindsight-gaps"
        _write(
            root,
            "m1",
            _attribution("m1", candidates=[_candidate()]),
        )
        result = _collect_hindsight_patterns(root)
        assert result["win_loss_correlation"]["未查"] == {
            "win_markets": 0,
            "loss_markets": 0,
            "unknown_outcome_markets": 1,
        }

    def test_fail_closed_leaky_and_unparseable_candidates_skipped(
        self, tmp_path: Path
    ) -> None:
        root = tmp_path / "hindsight-gaps"
        _write(
            root,
            "m1",
            _attribution(
                "m1",
                candidates=[
                    # published after cutoff → hindsight leakage
                    _candidate(
                        diff_class="源质量",
                        published="2026-08-29T19:00:00+00:00",
                        cutoff="2026-08-29T18:00:00+00:00",
                    ),
                    # unparseable cutoff
                    _candidate(diff_class="未查", cutoff="not-a-date"),
                    # naive (timezone-less) timestamp
                    {**_candidate(diff_class="被淹没"), "decision_cutoff_at": "2026-08-29T18:00:00"},
                    # valid one survives
                    _candidate(diff_class="未查"),
                ],
            ),
        )
        result = _collect_hindsight_patterns(root)
        assert set(result["signal_category_breakdown"]) == {"未查"}
        assert result["signal_category_breakdown"]["未查"]["count"] == 1


class TestCollectEvidenceIntegration:
    def test_hindsight_dir_override(self, tmp_db_and_config, tmp_path: Path) -> None:
        db_path, config_path = tmp_db_and_config
        hin = tmp_path / "hindsight-gaps"
        _write(hin, "m1", _attribution("m1", candidates=[_candidate()]))
        evidence = collect_evidence(
            db_path, config_path, hindsight_dir=hin
        )
        assert evidence["hindsight_patterns"]["available"] is True
        assert evidence["hindsight_patterns"]["attribution_count"] == 1
        assert "未查" in evidence["hindsight_patterns"]["signal_category_breakdown"]

    def test_hindsight_dir_missing_is_noop(
        self, tmp_db_and_config, tmp_path: Path
    ) -> None:
        db_path, config_path = tmp_db_and_config
        evidence = collect_evidence(
            db_path, config_path, hindsight_dir=tmp_path / "nope"
        )
        assert evidence["hindsight_patterns"]["available"] is False
        assert evidence["hindsight_patterns"]["signal_category_breakdown"] == {}


class TestWatermarkAntiSpam:
    """Hindsight patterns reuse the artifact watermark semantics; the
    same fingerprint must not re-trigger (run_evolution_review wiring)."""

    def _trigger_material(self, evidence: dict) -> dict:
        breakdown = evidence["hindsight_patterns"]["signal_category_breakdown"]
        return {
            category: {
                "count": data["count"],
                "market_ids": data["market_ids"],
            }
            for category, data in sorted(breakdown.items())
        }

    @pytest.fixture()
    def wired_review(self, tmp_path: Path, monkeypatch):
        """Run scripts/run_evolution_review.main against tmp fixtures."""
        import scripts.run_evolution_review as rer_mod

        db_path, config_path = self._make_db(tmp_path)
        hin = tmp_path / "hindsight-gaps"
        _write(
            hin,
            "m1",
            _attribution(
                "m1", league="premier_league", decision_hit=False, candidates=[_candidate()]
            ),
        )
        out = tmp_path / "evidence.json"
        wm = tmp_path / "watermark.json"

        monkeypatch.setattr(rer_mod, "ENABLED_SENTINEL", tmp_path / ".enabled")
        (tmp_path / ".enabled").touch()
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(
            rer_mod, "collect_evidence",
            lambda db, cfg, **kw: collect_evidence(
                db, cfg, hindsight_dir=hin,
                lessons_registry_dir=kw.get("lessons_registry_dir"),
            ),
        )
        return rer_mod, out, wm

    def _make_db(self, tmp_path: Path):
        return _make_db_fixture(tmp_path)

    def test_new_pattern_triggers_then_watermark_blocks(
        self, wired_review, monkeypatch, capsys
    ) -> None:
        rer_mod, out, wm = wired_review

        monkeypatch.setattr(
            "sys.argv",
            [
                "run_evolution_review.py",
                "--watermark", str(wm),
                "--output", str(out),
            ],
        )
        assert rer_mod.main() == 0
        first = json.loads(out.read_text(encoding="utf-8"))
        ev = first["evolution_review"]
        assert first["hindsight_patterns"]["available"] is True
        assert ev["hindsight_patterns_is_new"] is True
        assert ev["hindsight_pattern_fingerprint"]
        assert ev["sufficient_evidence"] is True
        assert "new_hindsight_pattern" in ev["trigger_sources"]

        # Simulate the anti-spam closure (submit_proposal records seen)
        record_artifact_seen(
            "hindsight_pattern", ev["hindsight_pattern_fingerprint"], path=wm
        )

        # Second identical run: same fingerprint → not new, no trigger
        assert rer_mod.main() == 0
        second = json.loads(out.read_text(encoding="utf-8"))
        ev2 = second["evolution_review"]
        assert ev2["hindsight_patterns_is_new"] is False
        assert ev2["sufficient_evidence"] is False
        assert ev2["recommendation"] == "insufficient_new_evidence_no_proposal"

    def test_same_fingerprint_check_semantics(self, wired_review) -> None:
        _, out, wm = wired_review
        material = {"未查": {"count": 1, "market_ids": ["m1"]}}
        fp = artifact_fingerprint("hindsight_pattern", material)
        assert check_artifact_watermark("hindsight_pattern", fp, path=wm) is True
        record_artifact_seen("hindsight_pattern", fp, path=wm)
        assert check_artifact_watermark("hindsight_pattern", fp, path=wm) is False
        # Different material (new market) → different fingerprint → new
        fp2 = artifact_fingerprint(
            "hindsight_pattern",
            {"未查": {"count": 2, "market_ids": ["m1", "m2"]}},
        )
        assert fp2 != fp
        assert check_artifact_watermark("hindsight_pattern", fp2, path=wm) is True


@pytest.fixture()
def tmp_db_and_config(tmp_path: Path):
    return _make_db_fixture(tmp_path)


def _make_db_fixture(tmp_path: Path):
    """Lineage-complete DB + config (same shape as existing tests)."""
    import textwrap

    from trader.storage import Storage

    db = Storage.open(tmp_path / "test.db")
    db.initialize()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title,"
            " starts_at, rules, rules_verified, neg_risk, payload_json)"
            " VALUES ('m1', 'e1', 'premier_league', 'm',"
            " '2026-08-01T00:00:00Z', 'r', 1, 0, '{}')"
        )
        conn.execute(
            "INSERT INTO strategy_definitions(id, strategy_key, version,"
            " lifecycle, payload_schema_version, parameters_json,"
            " code_revision, created_at) VALUES (101,"
            " 'football_1x2_bounded_loss', '1.1.1', 'live', 1, '{}',"
            " 'r1', '2026-08-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at,"
            " assessment_json) VALUES ('r1', 'm1', 'T24',"
            " '2026-08-01T00:00:00Z', '{}')"
        )
        conn.execute(
            "INSERT INTO strategies(id, research_id, market_id, mode,"
            " is_baseline, status, valid_until, payload_json,"
            " strategy_definition_id, decision_phase,"
            " payload_schema_version, definition_lifecycle, created_at)"
            " VALUES ('s1', 'r1', 'm1', 'conservative', 0, 'candidate',"
            " '2026-08-02T00:00:00Z', '{}', 101, 'T24', 1, 'live',"
            " '2026-08-01T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO strategy_results(strategy_id, market_id,"
            " resolved_at, winning_outcome, decision_hit,"
            " decision_return_per_share, execution_status, payload_json)"
            " VALUES ('s1', 'm1', '2026-08-01T12:00:00Z', 'home', 0, '0',"
            " 'not_executed', '{}')"
        )
    db.conn.close()

    config = tmp_path / "config.toml"
    config.write_text(
        textwrap.dedent(
            """
            [risk]
            per_match_fraction = "0.01"
            per_match_cap_usd = "8"
            daily_fraction = "0.05"
            daily_cap_usd = "40"
            unresolved_fraction = "0.08"
            unresolved_cap_usd = "62"

            [trading]
            mode = "manual"
            strategy_mode = "conservative"
            active_strategy_key = "football_1x2_bounded_loss"
            balanced_single_threshold = "0.60"
            t24_hours = 24
            t2_hours = 2

            [competitions]
            codes = ["serie_a"]

            [[strategies]]
            key = "football_1x2_bounded_loss"
            version = "1.1.1"
            lifecycle = "live"
            payload_schema_version = 2
            parameters = { max_loss_fraction = "0.20", minimum_top_probability = "0.42", minimum_top_gap = "0.10", strong_top_probability = "0.55", strong_top_gap = "0.15", standard_risk_multiplier = "0.50", strong_risk_multiplier = "1.00", minimum_evidence_sources = "2" }
            """
        ),
        encoding="utf-8",
    )
    return tmp_path / "test.db", config
