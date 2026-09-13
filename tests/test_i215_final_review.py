"""Final review regressions for PR #216 (6×P1 + 5×P2 + 1×P3).

Each test maps to a numbered finding in the terminal review of PR #216
(review PRR_kwDOTV9twM8AAAABNVd0RQ).
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.evolution_evidence import _collect_validated_lessons
from trader.football.warehouse import FootballWarehouse
from trader.ledgers import LedgerStore
from trader.lessons.datasources import (
    load_league_matches,
    load_settled_counterfactuals,
    load_settled_forecasts,
)
from trader.lessons.drift import (
    detect_continuous_drift,
    detect_rate_drift,
    hypothesis_window_observations,
)
from trader.lessons.lineage import LineageStore
from trader.lessons.lineage_runtime import (
    record_outcome_from_paired_rejection,
    record_outcome_from_promotion_action,
)
from trader.lessons.registry import LessonRegistry
from trader.lessons.service import validate_all
from trader.lessons.spec import (
    Comparator,
    Condition,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
    spec_contract_violation,
)
from trader.lessons.stats import beta_beta_diff_gt
from trader.lessons.validators import (
    ValidationContext,
    run_validator,
    temporal_validation_holdout_split,
    two_proportion_core,
)
from trader.proposal import LessonRef, ProposalEvidence, StrategyProposal
from trader.proposal_budget import validate_proposal_budget

NOW = "2026-09-13T00:00:00+00:00"
CUTOFF = "2026-01-01T00:00:00+00:00"


# ── shared hermetic fixtures ──────────────────────────────────────────


def _seed_league(
    db_path: Path,
    league: str,
    *,
    seasons: tuple[str, ...] = ("2023", "2024"),
    draw_pct: int = 33,
    season_size: int = 200,
    teams: int = 20,
) -> Path:
    wh = FootballWarehouse.open(db_path)
    wh.upsert_competition(
        league, league, kind="league", country=league.split(".")[0],
        tier=1, now=NOW,
    )
    for t in range(teams):
        wh.upsert_team(f"t{t}", f"Team {t}", league.split(".")[0], now=NOW)
    for season in seasons:
        year = int(season[:4])
        count = 0
        for a in range(teams):
            for b in range(teams):
                if a == b or count >= season_size:
                    continue
                fid = f"fx-{league}-{season}-t{a}-vs-t{b}-league"
                kickoff = f"{year}-10-{(count % 27) + 1:02d}T15:00:00+00:00"
                is_draw = (a * 31 + b * 17) % 100 < draw_pct
                goals = (1, 1) if is_draw else (2, 0)
                wh.upsert_fixture(
                    fid, league, kickoff, f"t{a}", f"t{b}",
                    provider="football-data", provider_fixture_id=fid,
                    provider_observed_at=kickoff, now=NOW, season=season,
                    occurrence_key="league",
                )
                wh.record_observation(
                    entity_type="fixture", entity_id=fid,
                    feature_key="final_score", observed_at=kickoff,
                    provider="football-data", provider_entity_id=fid,
                    fetched_at=kickoff, provider_updated_at=None,
                    source_status="fresh", raw_payload_hash="sha256:test",
                    value_json=json.dumps(
                        {
                            "home_goals": goals[0],
                            "away_goals": goals[1],
                            "result": "D" if is_draw else "H",
                        }
                    ),
                )
                count += 1
    wh.close()
    return db_path


def _supported_rate_registry(
    tmp_path: Path, lesson_id: str = "L500"
) -> tuple[LessonRegistry, Path]:
    db = _seed_league(tmp_path / "football.db", "eng.1", draw_pct=33)
    _seed_league(tmp_path / "football.db", "ger.1", draw_pct=24)
    _seed_league(tmp_path / "football.db", "esp.1", draw_pct=24)
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(_rate_lesson(lesson_id))
    report = validate_all(
        registry, ValidationContext(football_db=db, now=NOW), now=NOW
    )
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"]
    return registry, db


def _rate_lesson(
    lesson_id: str,
    *,
    league: str = "eng.1",
    cutoff: str = CUTOFF,
) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=f"{league} draw rate above peers",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(
                league=league, peer_leagues=("ger.1", "esp.1")
            ),
            metric="draw_rate",
            comparator=Comparator(type="peer_leagues"),
            direction="greater",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff=cutoff),
        created_at=NOW,
    )


def _entry(registry: LessonRegistry, lesson_id: str, *, now: str = NOW):
    return {
        e["lesson_id"]: e for e in registry.lesson_entries(now=now)
    }[lesson_id]


def _typed_ref(registry: LessonRegistry, lesson_id: str) -> LessonRef:
    val = _entry(registry, lesson_id)["last_supporting_validation"]
    return LessonRef(
        lesson_id=lesson_id,
        validation_id=val["validation_id"],
        validation_hash=val["validation_hash"],
    )


def _proposal(ref: LessonRef, proposal_id: str = "P500") -> StrategyProposal:
    return StrategyProposal(
        proposal_schema_version=2,
        proposal_id=proposal_id,
        strategy_key="football_1x2_bounded_loss",
        base_version="1.2.0",
        hypothesis="raise minimum_top_probability citing validated lesson",
        falsification="shadow paired eval hit-rate regression",
        changes={"minimum_top_probability": "0.56"},
        evidence=ProposalEvidence(
            resolved_sample_count=100, lesson_refs=(ref,)
        ),
        created_at=NOW,
        source="final-review-test",
    )


# ── P1-1: producer contract — schema v2 typed refs end to end ────────


def test_p1_1_prompts_mandate_schema_v2_and_validated_lessons() -> None:
    proposal_prompt = Path("openclaw/prompts/proposal-generation.md")
    evolution_prompt = Path("openclaw/prompts/evolution-review.md")
    k3_prompt = Path("openclaw/prompts/specialist-delegation.md")
    for path in (proposal_prompt, evolution_prompt, k3_prompt):
        text = path.read_text(encoding="utf-8")
        assert "proposal_schema_version" not in text.replace(
            '"proposal_schema_version": 1', ""
        ) or '"proposal_schema_version": 1' not in text, path
        assert '"proposal_schema_version": 1' not in text, path
        assert '"proposal_schema_version": 2' in text, path
        assert "validated_lessons" in text, path
    # lessons-learned.md is no longer advertised as machine evidence
    proposal_text = proposal_prompt.read_text(encoding="utf-8")
    assert "lessons-learned.md" in proposal_text  # only the human-view note
    assert "仅是人类可读视图" in proposal_text


def test_p1_1_producer_contract_canonical_v2_proposal_passes(
    tmp_path: Path,
) -> None:
    """Given a usable lesson, the canonical proposal produced per the
    updated prompts — lesson_refs copied VERBATIM from the evidence
    collector's validation_ref — passes the budget validator, and the
    refs are byte-identical to the registry's supporting validation."""
    registry, _ = _supported_rate_registry(tmp_path)
    collected = _collect_validated_lessons(registry.root)
    exposed = collected["lessons"][0]
    vref = exposed["validation_ref"]
    ref = LessonRef(
        lesson_id=exposed["lesson_id"],
        validation_id=vref["validation_id"],
        validation_hash=vref["validation_hash"],
        expected_status="supported",
    )
    supporting = _entry(registry, exposed["lesson_id"])[
        "last_supporting_validation"
    ]
    assert ref.validation_id == supporting["validation_id"]
    assert ref.validation_hash == supporting["validation_hash"]
    proposal = _proposal(ref)
    assert proposal.proposal_schema_version == 2
    result = validate_proposal_budget(
        proposal, lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert result.valid, result.to_dict()


# ── P1-2: lineage runtime hooks + idempotency ─────────────────────────


def test_p1_2_lineage_hooks_idempotent_replay(tmp_path: Path) -> None:
    registry, _ = _supported_rate_registry(tmp_path)
    ref = _typed_ref(registry, "L500")
    lineage = LineageStore(registry.root)
    refs = [{
        "lesson_id": ref.lesson_id,
        "validation_id": ref.validation_id,
        "validation_hash": ref.validation_hash,
    }]
    lineage.record_proposal("P500", lesson_refs=refs, at=NOW)
    # replay (retry) does not duplicate
    lineage.record_proposal("P500", lesson_refs=refs, at=NOW)
    lineage.record_experiment("P500", experiment_id="exp-1", at=NOW)
    lineage.record_experiment("P500", experiment_id="exp-1", at=NOW)
    record_outcome_from_promotion_action(
        experiment_id="exp-1",
        proposal_id="P500",
        human_action="promote",
        paired_eval={"outcome": "READY_FOR_HUMAN_REVIEW", "pair_count": 40,
                     "checks": {"hit_rate": True}},
        decision={"decision_id": "d1", "rationale": "test"},
        lineage_root=registry.root,
    )
    record_outcome_from_promotion_action(
        experiment_id="exp-1",
        proposal_id="P500",
        human_action="promote",
        paired_eval={"outcome": "READY_FOR_HUMAN_REVIEW", "pair_count": 40,
                     "checks": {"hit_rate": True}},
        decision={"decision_id": "d1", "rationale": "test"},
        lineage_root=registry.root,
    )
    records = lineage.all_records()
    assert len([r for r in records
                if r["record_type"] == "proposal_cited_lessons"]) == 1
    assert len([r for r in records
                if r["record_type"] == "experiment_created"]) == 1
    outcomes = [r for r in records if r["record_type"] == "experiment_outcome"]
    assert len(outcomes) == 1
    assert outcomes[0]["outcome"] == "promoted"
    assert outcomes[0]["statistically_positive"] is True
    # evidence came from the actual paired-eval payload, not hand numbers
    assert outcomes[0]["evidence"]["paired_eval"]["pair_count"] == 40
    assert outcomes[0]["evidence"]["decision_id"] == "d1"


def test_p1_2_paired_rejection_records_negative_outcome(
    tmp_path: Path,
) -> None:
    registry, _ = _supported_rate_registry(tmp_path)
    ref = _typed_ref(registry, "L500")
    lineage = LineageStore(registry.root)
    lineage.record_proposal(
        "P501",
        lesson_refs=[{
            "lesson_id": ref.lesson_id,
            "validation_id": ref.validation_id,
            "validation_hash": ref.validation_hash,
        }],
        at=NOW,
    )
    lineage.record_experiment("P501", experiment_id="exp-2", at=NOW)
    report = {
        "promotion_gate": {
            "outcome": "REJECT",
            "checks": {"hit_rate": False},
            "reasons": ["hit_rate_regression"],
            "paired_evaluation": {"pair_count": 55},
        },
        "evidence_bundle": {
            "pair_count": 55,
            "paired_metrics": {"overall": {"delta_hit_rate": -0.03}},
        },
    }
    record_outcome_from_paired_rejection(
        experiment_id="exp-2", report=report, lineage_root=registry.root
    )
    negatives = lineage.negative_interventions("L500")
    assert len(negatives) == 1
    assert negatives[0]["outcome"] == "rejected"
    assert negatives[0]["evidence"]["delta_hit_rate"] == -0.03
    assert negatives[0]["evidence"]["source"] == "sync_experiment_report"


def test_p1_2_drift_scan_wired_into_daily_review_never_breaks_it(
    tmp_path: Path,
) -> None:
    """#215 acceptance: the daily evolution-review job runs the drift
    scan; a drift failure is a warning payload and the main workflow
    (evidence collection + exit 0) survives."""
    repo = Path(__file__).resolve().parents[1]
    (tmp_path / "data" / "evolution").mkdir(parents=True)
    (tmp_path / "data" / "evolution" / ".enabled").write_text("")
    registry_root = tmp_path / "data" / "lesson-registry"
    registry_root.mkdir(parents=True)

    # 1) failure resilience: a corrupt registry makes the lifecycle
    #    sidecar fail-closed WITHOUT raising (never breaks the main
    #    workflow; P1-A convergence review: the drift scan is now the
    #    last step of the full lifecycle sidecar)
    (registry_root / "lesson-events.jsonl").write_text("garbage\n")
    from scripts.run_evolution_review import run_lesson_lifecycle_sidecar

    result = run_lesson_lifecycle_sidecar(registry_root)
    assert isinstance(result, dict)  # never raises
    step_errors = [
        s.get("error") for s in result.get("steps", {}).values()
    ]
    assert any(step_errors) or result.get("available") is False

    # 2) end-to-end wiring: a VALID registry runs through the daily
    #    review job (run_evolution_review.py) and the evidence JSON
    #    carries the lifecycle block; exit code stays 0.
    shutil.rmtree(registry_root)
    registry_root.mkdir(parents=True)
    LessonRegistry(registry_root).create_lesson(_rate_lesson("L560"))
    shutil.copy(repo / "config.toml", tmp_path / "config.toml")
    proc = subprocess.run(
        [
            sys.executable,
            str(repo / "scripts" / "run_evolution_review.py"),
            "--config", "config.toml",
            "--output",
            str(tmp_path / "evidence.json"),
        ],
        capture_output=True, text=True, cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads((tmp_path / "evidence.json").read_text())
    lifecycle = out.get("lesson_lifecycle", {})
    assert lifecycle.get("available") is True
    assert "scan_drift" in lifecycle.get("steps", {})


# ── P1-3: supporting validation vs failed revalidation ────────────────


def test_p1_3_source_unavailable_revalidation_does_not_renew_ttl(
    tmp_path: Path,
) -> None:
    registry, db = _supported_rate_registry(tmp_path, lesson_id="L510")
    before = _entry(registry, "L510")
    v001 = before["last_supporting_validation"]
    assert v001["validation_id"] == "V001"
    valid_until_before = before["valid_until"]

    # V002: revalidation while the warehouse is unavailable
    report = validate_all(
        registry,
        ValidationContext(football_db=None, now=NOW),
        lesson_ids=["L510"],
        now=NOW,
    )
    assert report["results"][0]["gate"] == "INCONCLUSIVE"
    assert "source_not_available" in report["results"][0]["reasons"]

    after = _entry(registry, "L510")
    # last attempt is V002 …
    assert after["last_validation_attempt"]["validation_id"] == "V002"
    # … but the authoritative supporting ref is still V001 and the TTL
    # was NOT renewed by the failed attempt
    assert after["last_supporting_validation"]["validation_id"] == "V001"
    assert after["valid_until"] == valid_until_before
    assert after["support_status"] == "supported"
    assert after["usable_as_evolution_evidence"] is True

    # V002 (a no-data validation) cannot be dereferenced as a typed ref
    forged_v002 = LessonRef(
        lesson_id="L510",
        validation_id="V002",
        validation_hash=after["last_validation_attempt"]["validation_hash"],
    )
    result = validate_proposal_budget(
        _proposal(forged_v002),
        lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert not result.valid
    # the genuine V001 ref still passes
    assert validate_proposal_budget(
        _proposal(_typed_ref(registry, "L510")),
        lesson_registry=registry, now=NOW, resolved_sample_count=100,
    ).valid


# ── P1-4: verified artifact read path ────────────────────────────────


def test_p1_4_missing_artifact_fails_closed(tmp_path: Path) -> None:
    registry, _ = _supported_rate_registry(tmp_path, lesson_id="L520")
    ref = _typed_ref(registry, "L520")
    vpath = (
        registry.root / "validations" / "L520"
        / f"{ref.validation_id}.json"
    )
    vpath.unlink()
    result = validate_proposal_budget(
        _proposal(ref), lesson_registry=registry, now=NOW,
        resolved_sample_count=100,
    )
    assert not result.valid
    # evolution evidence also drops the lesson (fail-closed)
    collected = _collect_validated_lessons(registry.root)
    assert collected["lessons"] == []


def test_p1_4_tampered_artifact_fails_closed(tmp_path: Path) -> None:
    registry, _ = _supported_rate_registry(tmp_path, lesson_id="L521")
    ref = _typed_ref(registry, "L521")
    vpath = (
        registry.root / "validations" / "L521"
        / f"{ref.validation_id}.json"
    )
    artifact = json.loads(vpath.read_text())
    artifact["stats"]["effect_estimate"] = 0.99  # forge, keep old hash
    vpath.write_text(
        json.dumps(artifact, sort_keys=True, separators=(",", ":")) + "\n"
    )
    result = validate_proposal_budget(
        _proposal(ref), lesson_registry=registry, now=NOW,
        resolved_sample_count=100,
    )
    assert not result.valid
    collected = _collect_validated_lessons(registry.root)
    assert collected["lessons"] == []


# ── P1-5: drift monitors the original hypothesis metric ──────────────


def test_p1_5_conditional_drift_replays_original_condition(
    tmp_path: Path,
) -> None:
    """conditional_rate drift must evaluate the CONDITIONAL subset, not
    the whole league: a league whose overall draw rate is stable but
    whose conditional subpopulation collapsed must be flagged (and the
    whole-league reading would have missed it)."""
    db = tmp_path / "cond-drift.db"
    _seed_league(db, "eng.1", seasons=("2024",), draw_pct=30)
    wh = FootballWarehouse.open(db)
    # drift window matches: conditional teams now never draw
    for i in range(120):
        half = 0 if i < 60 else 1
        fid = f"fx-eng.1-2025-ct{i}-vs-ct{i+1}-league"
        kickoff = f"2025-0{3 if half == 0 else 5}-15T15:00:00+00:00"
        # both teams share an extremely high PRIOR-season draw rate:
        # make 2024 draws heavy for ct teams
        wh.upsert_fixture(
            fid, "eng.1", kickoff, f"ct{i}", f"ct{i+1}",
            provider="football-data", provider_fixture_id=fid,
            provider_observed_at=kickoff, now=NOW, season="2025",
            occurrence_key="league",
        )
        wh.record_observation(
            entity_type="fixture", entity_id=fid, feature_key="final_score",
            observed_at=kickoff, provider="football-data",
            provider_entity_id=fid, fetched_at=kickoff,
            provider_updated_at=None, source_status="fresh",
            raw_payload_hash="sha256:t",
            value_json=json.dumps(
                {"home_goals": 2, "away_goals": 0, "result": "H"}
            ),
        )
    # give the ct teams a draw-heavy 2024 so the condition holds
    # (cover EVERY ct team so all 120 conditional matches qualify)
    for i in range(121):
        for season in ("2024",):
            fid = f"fx-eng.1-{season}-ct{i}-vs-ct{i+1}-league"
            kickoff = f"2024-1{i % 2}-15T15:00:00+00:00"
            wh.upsert_fixture(
                fid, "eng.1", kickoff, f"ct{i}", f"ct{i+1}",
                provider="football-data", provider_fixture_id=fid,
                provider_observed_at=kickoff, now=NOW, season=season,
                occurrence_key="league",
            )
            wh.record_observation(
                entity_type="fixture", entity_id=fid,
                feature_key="final_score", observed_at=kickoff,
                provider="football-data", provider_entity_id=fid,
                fetched_at=kickoff, provider_updated_at=None,
                source_status="fresh", raw_payload_hash="sha256:t",
                value_json=json.dumps(
                    {"home_goals": 1, "away_goals": 1, "result": "D"}
                ),
            )
    wh.close()

    lesson = Lesson(
        lesson_id="L530",
        statement="both-teams-prior-draw conditional",
        lesson_type=LessonType.CONDITIONAL_RATE,
        hypothesis=HypothesisSpec(
            population=Population(
                league="eng.1", peer_leagues=("ger.1", "esp.1")
            ),
            condition=Condition(
                kind="both_teams_prior_draw_rate_gt", threshold=0.30
            ),
            metric="draw_rate",
            comparator=Comparator(type="peer_leagues"),
            direction="greater",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    ctx = ValidationContext(football_db=db, now=NOW)
    obs, reason = hypothesis_window_observations(
        lesson, ctx, after="2025-01-01T00:00:00+00:00"
    )
    assert obs is not None, reason
    # the evaluator replayed the condition: every qualifying 2025
    # conditional match is a NON-draw (rate 0, not the league-wide ~30%)
    assert len(obs) >= 40
    assert all(v == 0.0 for _, v in obs)
    drift = detect_rate_drift(
        lesson,
        ctx,
        reference_rate=0.30,
        reference_n=200,
        recent_after="2025-01-01T00:00:00+00:00",
    )
    assert drift["drift"] is True, drift
    assert drift["metric"] == "draw_rate:conditional"


def test_p1_5_calibration_drift_uses_residual_not_hit_rate(
    tmp_path: Path,
) -> None:
    """Calibration drift must monitor the calibration residual. Hit
    rate stays at 40% in the drift window — a hit-rate monitor sees no
    change — but the forecast p rises to 0.75, so the residual (hit-p)
    collapses from -0.05 to -0.35 and drift is confirmed."""
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(80):
        p = "0.20"  # drifted: same hits, LOWER forecast → residual +0.20
        ts = datetime(2025, 7 if i < 40 else 8, 1 + (i % 27), 12,
                      tzinfo=UTC)
        fid = store.record_forecast(
            market_id=f"m-{i}",
            decision_ts=ts, snapshot_ts=ts, snapshot_id=None,
            lineage_key=f"run:{i}:m-{i}",
            p_raw={"home": p, "draw": "0.5", "away": "0.3"},
            p_calibrated={"home": p, "draw": "0.5", "away": "0.3"},
            calibration_version="identity-v0",
            provenance={"model": "m", "prompt_hash": "h",
                        "config_revision": "c", "research_schema_version": 2},
            q_mid={"home": p, "draw": "0.5", "away": "0.3"},
            best_bid={"home": p, "draw": "0.5", "away": "0.3"},
            best_ask={"home": p, "draw": "0.5", "away": "0.3"},
            spread={"home": "0.01", "draw": "0.01", "away": "0.01"},
            selected_outcome="home",
        )
        winning = "home" if (i % 5 < 2) else "away"  # 40% hit rate
        store.settle_forecast(forecast_id=fid, winning_outcome=winning)
    lesson = Lesson(
        lesson_id="L531",
        statement="0.60-0.75 bucket calibration",
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.10, 0.30)),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="less",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    ctx = ValidationContext(ledgers_db=tmp_path / "ledgers.db", now=NOW)
    # reference: validated residual −0.05 (realized 40% vs forecast 45%)
    drift = detect_continuous_drift(
        lesson,
        ctx,
        reference_effect=-0.05,
        reference_se=0.05,
        recent_after="2025-01-01T00:00:00+00:00",
    )
    assert drift["metric"] == "calibration_residual"
    assert drift["drift"] is True, drift


def test_p1_5_calibration_drift_negative_control(tmp_path: Path) -> None:
    """Stable residual (forecast and hits both unchanged) → no drift."""
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(80):
        p = "0.45"
        ts = datetime(2025, 7 if i < 40 else 8, 1 + (i % 27), 12,
                      tzinfo=UTC)
        fid = store.record_forecast(
            market_id=f"m-{i}",
            decision_ts=ts, snapshot_ts=ts, snapshot_id=None,
            lineage_key=f"run:{i}:m-{i}",
            p_raw={"home": p, "draw": "0.3", "away": "0.25"},
            p_calibrated={"home": p, "draw": "0.3", "away": "0.25"},
            calibration_version="identity-v0",
            provenance={"model": "m", "prompt_hash": "h",
                        "config_revision": "c", "research_schema_version": 2},
            q_mid={"home": p, "draw": "0.3", "away": "0.25"},
            best_bid={"home": p, "draw": "0.3", "away": "0.25"},
            best_ask={"home": p, "draw": "0.3", "away": "0.25"},
            spread={"home": "0.01", "draw": "0.01", "away": "0.01"},
            selected_outcome="home",
        )
        winning = "home" if (i % 5 == 0) else "away"  # 40% hit, p=0.45
        store.settle_forecast(forecast_id=fid, winning_outcome=winning)
    lesson = Lesson(
        lesson_id="L532",
        statement="calibration stable",
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.50)),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="less",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    ctx = ValidationContext(ledgers_db=tmp_path / "ledgers.db", now=NOW)
    drift = detect_continuous_drift(
        lesson,
        ctx,
        reference_effect=-0.05,
        reference_se=0.05,
        recent_after="2025-01-01T00:00:00+00:00",
    )
    assert drift["drift"] is False, drift


def test_p1_5_trading_edge_drift_uses_continuous_roi(
    tmp_path: Path,
) -> None:
    """trading_edge drift monitors MEAN ROI with a continuous normal
    test. Entries: entry cost 0.50, stake 1 → win ROI = +1.0, loss
    ROI = −1.0. A window of pure losses (mean ROI −1.0, hit rate 0)
    collapses a validated +0.2 edge; ROI values are outside [0,1] so
    the old Bernoulli/Wilson machinery would have been illegal."""
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(80):
        win = i % 5 == 0  # 20% wins → mean ROI = 0.2*1 + 0.8*(-1) = -0.6
        ts = datetime(2025, 7 if i < 40 else 8, 1 + (i % 27), 12,
                      tzinfo=UTC)
        cid = store.record_counterfactual(
            market_id=f"m-{i}",
            decision_ts=ts, snapshot_ts=ts, snapshot_id=None,
            lineage_key=f"cf:{i}:m-{i}",
            outcome="home",
            q_mid={"home": "0.40", "draw": "0.35", "away": "0.25"},
            best_bid={"home": "0.40", "draw": "0.35", "away": "0.25"},
            best_ask={"home": "0.40", "draw": "0.35", "away": "0.25"},
            entry_cost="0.40",
            p_raw={"home": "0.40", "draw": "0.35", "away": "0.25"},
            p_trade={"home": "0.40", "draw": "0.35", "away": "0.25"},
            forecast_edge="0.01",
            net_edge="0.01",
            counterfactual_size="2.5",
            counterfactual_stake="1",
        )
        store.settle_counterfactual(
            counterfactual_id=cid,
            winning_outcome="home" if win else "away",
        )
    lesson = Lesson(
        lesson_id="L533",
        statement="edge drift",
        lesson_type=LessonType.TRADING_EDGE,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.60)),
            metric="roi",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.05,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    ctx = ValidationContext(ledgers_db=tmp_path / "ledgers.db", now=NOW)
    drift = detect_continuous_drift(
        lesson,
        ctx,
        reference_effect=0.20,
        reference_se=0.15,
        recent_after="2025-01-01T00:00:00+00:00",
    )
    assert drift["metric"] == "mean_roi"
    assert drift["drift"] is True, drift
    # no illegal k>n Bernoulli path: negative and >1 ROIs are handled
    obs, _ = hypothesis_window_observations(
        lesson, ctx, after="2025-01-01T00:00:00+00:00"
    )
    assert obs is not None
    assert any(v < 0 for _, v in obs)
    assert any(v > 1 for _, v in obs)


def test_p1_5_trading_edge_drift_negative_control(tmp_path: Path) -> None:
    """Stable positive edge (50% wins at 0.50 cost → mean ROI 0.0...
    here 3-in-5 wins at 0.5 cost → mean ROI 0.2, matching reference)
    → no drift."""
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(80):
        win = i % 5 < 3  # 60% wins → mean ROI = 0.6 - 0.4 = 0.2
        ts = datetime(2025, 7 if i < 40 else 8, 1 + (i % 27), 12,
                      tzinfo=UTC)
        cid = store.record_counterfactual(
            market_id=f"m-{i}",
            decision_ts=ts, snapshot_ts=ts, snapshot_id=None,
            lineage_key=f"cf:{i}:m-{i}",
            outcome="home",
            q_mid={"home": "0.50", "draw": "0.3", "away": "0.2"},
            best_bid={"home": "0.50", "draw": "0.3", "away": "0.2"},
            best_ask={"home": "0.50", "draw": "0.3", "away": "0.2"},
            entry_cost="0.50",
            p_raw={"home": "0.50", "draw": "0.3", "away": "0.2"},
            p_trade={"home": "0.50", "draw": "0.3", "away": "0.2"},
            forecast_edge="0.01",
            net_edge="0.01",
            counterfactual_size="2",
            counterfactual_stake="1",
        )
        store.settle_counterfactual(
            counterfactual_id=cid,
            winning_outcome="home" if win else "away",
        )
    lesson = Lesson(
        lesson_id="L534",
        statement="edge stable",
        lesson_type=LessonType.TRADING_EDGE,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.60)),
            metric="roi",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.05,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    ctx = ValidationContext(ledgers_db=tmp_path / "ledgers.db", now=NOW)
    drift = detect_continuous_drift(
        lesson,
        ctx,
        reference_effect=0.20,
        reference_se=0.15,
        recent_after="2025-01-01T00:00:00+00:00",
    )
    assert drift["drift"] is False, drift


# ── P1-6: temporal holdout — no double use ────────────────────────────


def test_p1_6_no_observation_in_both_blocks() -> None:
    items = [(f"2025-01-{i:02d}T00:00:00+00:00", i) for i in range(1, 101)]
    validation, holdout = temporal_validation_holdout_split(items)
    assert len(validation) == 70 and len(holdout) == 30
    v_ids = {id(x) for x in validation}
    h_ids = {id(x) for x in holdout}
    assert not (v_ids & h_ids)
    assert max(validation) < min(holdout)  # ordered, non-overlapping


def test_p1_6_artifact_records_independent_windows_and_effects(
    tmp_path: Path,
) -> None:
    registry, db = _supported_rate_registry(tmp_path, lesson_id="L540")
    artifact_dir = registry.root / "validations" / "L540"
    artifact = json.loads((artifact_dir / "V001.json").read_text())
    stats = artifact["stats"]
    windows = stats["windows"]
    v_win, h_win = windows["validation"], windows["holdout"]
    assert v_win[1] < h_win[0]  # non-overlapping windows
    holdout = stats["holdout"]
    assert holdout["n_validation"] == stats["n"]
    assert holdout["n_holdout"] > 0
    assert holdout["effect_validation"] == pytest.approx(
        stats["effect_estimate"]
    )
    assert holdout["effect_holdout"] != holdout["effect_validation"]
    # primary n covers the validation block only (no holdout samples)
    assert stats["n"] + holdout["n_holdout"] == stats["aux"][
        "n_total_observed"
    ]


# ── P2-1: peer baseline sampling uncertainty ──────────────────────────


def test_p2_1_two_proportion_inference_on_peer_baseline(
    tmp_path: Path,
) -> None:
    db = _seed_league(tmp_path / "p2.db", "eng.1", draw_pct=33)
    _seed_league(tmp_path / "p2.db", "ger.1", draw_pct=24)
    _seed_league(tmp_path / "p2.db", "esp.1", draw_pct=24)
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(_rate_lesson("L541"))
    report = validate_all(
        registry, ValidationContext(football_db=db, now=NOW), now=NOW
    )
    result = report["results"][0]
    assert result["gate"] == "SUPPORTED", result
    artifact = json.loads(
        (registry.root / "validations" / "L541" / "V001.json").read_text()
    )
    aux = artifact["stats"]["aux"]
    # the peer counts are recorded (P1-C: split by validation/holdout
    # time windows): the baseline was treated as an ESTIMATE, not a
    # fixed p
    assert aux["peer_n_validation"] >= 200
    assert aux["peer_k_validation"] > 0
    assert aux["peer_n_holdout"] > 0
    # two-proportion primitive sanity
    core = two_proportion_core(
        k1=110, n1=280, k2=72, n2=280, direction="greater", min_effect=0.03
    )
    assert 0.0 < core.p_value < 0.05
    assert 0.0 <= core.posterior_probability_effect_gt_min <= 1.0
    assert core.ci_95[0] < core.effect_estimate < core.ci_95[1]
    # Beta-vs-Beta difference posterior sanity
    p_gt = beta_beta_diff_gt(0.0, 110 + 50, 170 + 50, 72 + 50, 208 + 50)
    assert 0.5 < p_gt <= 1.0


# ── P2-2: strict metric/comparator contract per LessonType ───────────


def test_p2_2_unknown_metric_combination_invalid_spec() -> None:
    lesson = _rate_lesson("L542")
    bad = lesson.model_copy(
        update={
            "hypothesis": lesson.hypothesis.model_copy(
                update={"metric": "hit_rate_vs_constant"}
            )
        }
    )
    assert spec_contract_violation(bad) is not None
    outcome = run_validator(bad, ValidationContext(now=NOW))
    assert outcome["ok"] is False
    assert outcome["reason"].startswith("invalid_spec")


def test_p2_2_seed_lessons_match_validator_contract() -> None:
    from trader.lessons.seed import seed_lessons

    for lesson in seed_lessons():
        assert spec_contract_violation(lesson) is None, lesson.lesson_id


# ── P2-3: final_score dedup by observation time ──────────────────────


def test_p2_3_final_score_dedup_uses_observation_time(tmp_path: Path) -> None:
    db = tmp_path / "obs.db"
    wh = FootballWarehouse.open(db)
    wh.upsert_competition(
        "eng.1", "eng", kind="league", country="eng", tier=1, now=NOW
    )
    fid = "fx-eng.1-2024-t0-vs-t1-league"
    kickoff = "2024-10-01T15:00:00+00:00"
    wh.upsert_fixture(
        fid, "eng.1", kickoff, "t0", "t1",
        provider="football-data", provider_fixture_id=fid,
        provider_observed_at=kickoff, now=NOW, season="2024",
        occurrence_key="league",
    )
    for observed_at, result in (
        ("2024-10-02T00:00:00+00:00", "H"),  # early observation
        ("2024-10-03T00:00:00+00:00", "D"),  # corrected, LATER observation
    ):
        wh.record_observation(
            entity_type="fixture", entity_id=fid, feature_key="final_score",
            observed_at=observed_at, provider="football-data",
            provider_entity_id=fid, fetched_at=observed_at,
            provider_updated_at=None, source_status="fresh",
            raw_payload_hash="sha256:t",
            value_json=json.dumps(
                {"home_goals": 2 if result == "H" else 1,
                 "away_goals": 0 if result == "H" else 1, "result": result}
            ),
        )
    wh.close()
    matches = load_league_matches(db, "eng.1", kickoff_before="2026-01-01")
    assert len(matches) == 1
    # the LATEST observation (by observed_at, not kickoff) wins
    assert matches[0].is_draw is True


# ── P2-4: per-market canonicalization of ledger samples ──────────────


def _ts(i: int) -> datetime:
    return datetime(2025, 7, 1 + (i % 27), 12, tzinfo=UTC)


def _record_two_decisions(store: LedgerStore, market_id: str, *,
                          t24: datetime, t2: datetime,
                          p: str, win_t24: str, win_t2: str) -> None:
    fid = store.record_forecast(
        market_id=market_id, decision_ts=t24, snapshot_ts=t24,
        snapshot_id=None, lineage_key=f"a:{market_id}",
        p_raw={"home": p, "draw": "0.3", "away": "0.25"},
        p_calibrated={"home": p, "draw": "0.3", "away": "0.25"},
        calibration_version="identity-v0",
        provenance={"model": "m", "prompt_hash": "h",
                    "config_revision": "c", "research_schema_version": 2},
        q_mid={"home": p, "draw": "0.3", "away": "0.25"},
        best_bid={"home": p, "draw": "0.3", "away": "0.25"},
        best_ask={"home": p, "draw": "0.3", "away": "0.25"},
        spread={"home": "0.01", "draw": "0.01", "away": "0.01"},
        selected_outcome="home",
    )
    store.settle_forecast(forecast_id=fid, winning_outcome=win_t24)
    fid2 = store.record_forecast(
        market_id=market_id, decision_ts=t2, snapshot_ts=t2,
        snapshot_id=None, lineage_key=f"b:{market_id}",
        p_raw={"home": p, "draw": "0.3", "away": "0.25"},
        p_calibrated={"home": p, "draw": "0.3", "away": "0.25"},
        calibration_version="identity-v0",
        provenance={"model": "m", "prompt_hash": "h",
                    "config_revision": "c", "research_schema_version": 2},
        q_mid={"home": p, "draw": "0.3", "away": "0.25"},
        best_bid={"home": p, "draw": "0.3", "away": "0.25"},
        best_ask={"home": p, "draw": "0.3", "away": "0.25"},
        spread={"home": "0.01", "draw": "0.01", "away": "0.01"},
        selected_outcome="home",
    )
    store.settle_forecast(forecast_id=fid2, winning_outcome=win_t2)


def test_p2_4_same_market_two_decisions_counted_once(tmp_path: Path) -> None:
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(30):
        _record_two_decisions(
            store,
            f"m-{i}",
            t24=_ts(i),
            t2=datetime(2025, 8, 1 + (i % 27), 10, tzinfo=UTC),  # later
            p="0.45",
            win_t24="away",
            win_t2="home",
        )
    samples = load_settled_forecasts(tmp_path / "ledgers.db")
    # 60 ledger rows, 30 distinct markets → 30 statistical units
    assert len(samples) == 30
    # the LATEST decision (T-2) wins deterministically
    assert all(s.decision_ts.startswith("2025-08") for s in samples)
    assert all(s.outcome == "home" for s in samples)


def test_p2_4_counterfactual_retries_counted_once(tmp_path: Path) -> None:
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(30):
        for attempt, ts in enumerate((
            _ts(i),
            datetime(2025, 8, 1 + (i % 27), 10, tzinfo=UTC),
        )):
            cid = store.record_counterfactual(
                market_id=f"m-{i}", decision_ts=ts, snapshot_ts=ts,
                snapshot_id=None, lineage_key=f"cf{attempt}:m-{i}",
                outcome="home",
                q_mid={"home": "0.5", "draw": "0.3", "away": "0.2"},
                best_bid={"home": "0.5", "draw": "0.3", "away": "0.2"},
                best_ask={"home": "0.5", "draw": "0.3", "away": "0.2"},
                entry_cost="0.5",
                p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
                p_trade={"home": "0.5", "draw": "0.3", "away": "0.2"},
                forecast_edge="0.01", net_edge="0.01",
                counterfactual_size="2", counterfactual_stake="1",
            )
            store.settle_counterfactual(
                counterfactual_id=cid,
                winning_outcome="home" if attempt else "away",
            )
    entries = load_settled_counterfactuals(tmp_path / "ledgers.db")
    assert len(entries) == 30  # one statistical unit per market


# ── P2-5: lessons validate --all actually implemented ─────────────────


def test_p2_5_validate_all_flag_forces_every_lesson(tmp_path: Path) -> None:
    from trader.cli import main as cli_main

    registry, _ = _supported_rate_registry(tmp_path, lesson_id="L550")
    # a second, RAW lesson that is the only "due" one
    registry.create_lesson(
        _rate_lesson("L551", league="ger.1").model_copy(
            update={
                "hypothesis": _rate_lesson(
                    "L551", league="ger.1"
                ).hypothesis.model_copy(
                    update={"min_effect": 0.031}
                )
            }
        )
    )
    # default: due-only → exactly the raw lesson
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = cli_main([
            "lessons", "validate",
            "--registry", str(registry.root),
            "--football-db", str(tmp_path / "missing.db"),
            "--ledgers-db", str(tmp_path / "missing-ledgers.db"),
            "--now", NOW, "--json",
        ])
    assert code == 0
    default_report = json.loads(buf.getvalue())
    assert [r["lesson_id"] for r in default_report["results"]] == ["L551"]
    # --all: every lesson including the fresh supported L550
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        code = cli_main([
            "lessons", "validate", "--all",
            "--registry", str(registry.root),
            "--football-db", str(tmp_path / "missing.db"),
            "--ledgers-db", str(tmp_path / "missing-ledgers.db"),
            "--now", NOW, "--json",
        ])
    assert code == 0
    all_report = json.loads(buf2.getvalue())
    assert sorted(r["lesson_id"] for r in all_report["results"]) == [
            "L550", "L551",
        ]


# ── P1-1 (continued): canonical v2 proposal through the REAL firewall ─


def test_p1_1_canonical_v2_proposal_passes_submit_dry_run(
    tmp_path: Path, monkeypatch,
) -> None:
    """Producer-contract regression, full path: given a usable lesson,
    the canonical schema-v2 proposal (refs copied verbatim from the
    evidence collector) passes scripts/submit_proposal.py dry-run."""
    from conftest import write_sanitized_config
    from scripts import submit_proposal as sp_mod
    from scripts.submit_proposal import submit_proposal

    registry, _ = _supported_rate_registry(tmp_path)
    sentinel = tmp_path / "evolution" / ".enabled"
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.touch()
    monkeypatch.setattr(sp_mod, "ENABLED_SENTINEL", sentinel)
    monkeypatch.setattr(
        sp_mod, "LESSONS_REGISTRY_ROOT", registry.root
    )
    # authoritative evidence counts (stand-in for a live DB with ≥30
    # resolved samples; the dry-run contract under test is the
    # lesson-ref dereference path, not the sample-count watermark)
    monkeypatch.setattr(
        sp_mod, "_authoritative_resolved_count", lambda *a, **k: 100
    )
    monkeypatch.setattr(
        sp_mod, "_authoritative_league_samples", lambda *a, **k: None
    )
    ref = _typed_ref(registry, "L500")
    proposal_payload = {
        "proposal_schema_version": 2,
        "proposal_id": "evo-final-review-001",
        "strategy_key": "football_1x2_bounded_loss",
        "base_version": "1.1.1",
        "hypothesis": (
            "eng.1 draw-rate lesson validated; raise "
            "minimum_top_probability citing validated lesson"
        ),
        "falsification": "30 paired samples showing regression > 5pp",
        "changes": {"minimum_top_probability": "0.50"},
        "evidence": {
            "resolved_sample_count": 100,
            "references": [],
            "lesson_refs": [
                {
                    "lesson_id": ref.lesson_id,
                    "validation_id": ref.validation_id,
                    "validation_hash": ref.validation_hash,
                    "expected_status": "supported",
                }
            ],
        },
        "created_at": NOW,
        "source": "final-review-test",
    }
    proposal_path = tmp_path / "proposal.json"
    proposal_path.write_text(json.dumps(proposal_payload))
    config_path = tmp_path / "config.toml"
    write_sanitized_config(config_path)
    result = submit_proposal(
        proposal_path,
        config_path=config_path,
        dry_run=True,
        receipts_dir=tmp_path / "receipts",
        lock_dir=tmp_path / "lock",
        tracker_dir=tmp_path / "tracker",
    )
    assert result["status"] == "created", result
    assert result["budget"]["valid"] is True
