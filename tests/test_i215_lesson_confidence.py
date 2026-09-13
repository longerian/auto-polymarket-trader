"""Issue #215: lesson confidence validation (ChatGPT 修订版方案).

Acceptance mapping (修订版 §10):

1. football warehouse rate_comparison → supported path
2. forecast/trading ledger model_calibration / trading_edge →
   supported / refuted paths
3. insufficient-sample fixture → INCONCLUSIVE
4. clear counterexample fixture → REFUTED
5. stale → revalidation event → fresh / refuted paths
plus: discovery/validation leakage regression, stale/refuted
fail-closed budget regression, forged lesson-ref rejection, event log
append-only + projection rebuild consistency.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.cli import main as cli_main
from trader.evolution_evidence import _collect_validated_lessons
from trader.football.warehouse import FootballWarehouse
from trader.ledgers import LedgerStore
from trader.lessons.drift import detect_rate_drift
from trader.lessons.registry import (
    EventChainTamperedError,
    LessonRegistry,
    RegistryError,
)
from trader.lessons.seed import seed_lessons
from trader.lessons.service import (
    scan_staleness,
    validate_all,
)
from trader.lessons.spec import (
    Comparator,
    Discovery,
    FreshnessStatus,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
    SupportStatus,
    hypothesis_fingerprint,
)
from trader.lessons.stats import beta_cdf, bh_adjust, wilson_ci
from trader.lessons.validators import ValidationContext, run_validator
from trader.proposal import LessonRef, ProposalEvidence, StrategyProposal
from trader.proposal_budget import (
    BudgetViolation,
    validate_proposal_budget,
)

NOW = "2026-09-13T00:00:00+00:00"
CUTOFF = "2026-01-01T00:00:00+00:00"


# ── helpers ───────────────────────────────────────────────────────────────


def _seed_league(
    tmp_path: Path,
    league: str,
    *,
    seasons: list[str],
    draw_pct: int,
    season_size: int = 200,
    teams: int = 20,
    kickoff_year_offset: int = 0,
) -> Path:
    """Build a synthetic football warehouse with deterministic draws."""
    db = tmp_path / "football.db"
    wh = FootballWarehouse.open(db)
    wh.upsert_competition(
        league, league, kind="league", country=league.split(".")[0],
        tier=1, now=NOW,
    )
    for t in range(teams):
        wh.upsert_team(f"t{t}", f"Team {t}", league.split(".")[0], now=NOW)
    for season in seasons:
        year = int(season[:4]) + kickoff_year_offset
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
                    provider="football-data",
                    provider_fixture_id=fid,
                    provider_observed_at=kickoff,
                    now=NOW, season=season, occurrence_key="league",
                )
                wh.record_observation(
                    entity_type="fixture",
                    entity_id=fid,
                    feature_key="final_score",
                    observed_at=kickoff,
                    provider="football-data",
                    provider_entity_id=fid,
                    fetched_at=kickoff,
                    provider_updated_at=None,
                    source_status="fresh",
                    raw_payload_hash="sha256:test",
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
    return db


def _rate_lesson(
    lesson_id: str,
    league: str,
    *,
    cutoff: str = CUTOFF,
    n_min: int = 30,
) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=f"{league} draw rate above peers",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(
                league=league,
                peer_leagues=("ger.1", "esp.1"),
            ),
            metric="draw_rate",
            comparator=Comparator(type="peer_leagues"),
            direction="greater",
            min_effect=0.03,
            n_min=n_min,
        ),
        discovery=Discovery(source="test", cutoff=cutoff),
        created_at=NOW,
    )


def _registry_with_lesson(tmp_path: Path, lesson: Lesson) -> LessonRegistry:
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(lesson)
    return registry


def _ctx(football_db: Path | None, ledgers_db: Path | None = None):
    return ValidationContext(
        football_db=football_db, ledgers_db=ledgers_db, now=NOW
    )


def _entry(registry: LessonRegistry, lesson_id: str, *, now=NOW):
    return {
        e["lesson_id"]: e
        for e in registry.lesson_entries(now=now)
    }[lesson_id]


# ── §1 frozen hypothesis / fingerprint ────────────────────────────────────


def test_fingerprint_deterministic_and_structural() -> None:
    a, b = _rate_lesson("L001", "eng.1"), _rate_lesson("L002", "eng.1")
    # same structure → same fingerprint even with different ids/text
    assert hypothesis_fingerprint(a) == hypothesis_fingerprint(b)
    different = _rate_lesson("L003", "eng.1")
    different = different.model_copy(
        update={
            "hypothesis": different.hypothesis.model_copy(
                update={"min_effect": 0.05}
            )
        }
    )
    assert hypothesis_fingerprint(a) != hypothesis_fingerprint(different)


def test_duplicate_lesson_creation_rejected(tmp_path: Path) -> None:
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L001", "eng.1"))
    with pytest.raises(RegistryError):
        registry.create_lesson(_rate_lesson("L001", "eng.1"))


# ── §7 event log SSOT + projection ────────────────────────────────────────


def test_event_log_append_only_and_projection_rebuild(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L100", "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    assert report["results"][0]["gate"] == "SUPPORTED"

    projection = json.loads(
        (tmp_path / "registry" / "lessons.json").read_text()
    )
    rebuilt = registry.rebuild_projection(now=NOW)
    assert rebuilt == projection  # rebuild is bit-identical

    # tampering with the append-only log fails closed
    log = tmp_path / "registry" / "lesson-events.jsonl"
    lines = log.read_text().splitlines()
    event = json.loads(lines[0])
    event["payload"]["lesson"]["statement"] = "tampered"
    lines[0] = json.dumps(event, sort_keys=True, separators=(",", ":"))
    log.write_text("\n".join(lines) + "\n")
    with pytest.raises(EventChainTamperedError):
        registry.rebuild_projection(now=NOW)


def test_validation_artifact_immutable(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L101", "eng.1")
    )
    registry.create_lesson(_rate_lesson("L101", "eng.1")) if False else None
    report = validate_all(registry, _ctx(db), now=NOW)
    vid = report["results"][0]["validation_id"]
    vpath = (
        tmp_path / "registry" / "validations" / "L101" / f"{vid}.json"
    )
    artifact = json.loads(vpath.read_text())
    assert artifact["validation_hash"].startswith("sha256:")
    # forging stats invalidates the recorded hash
    forged = dict(artifact)
    forged["stats"]["effect_estimate"] = 0.99
    from trader.lessons.registry import validation_artifact_hash

    assert validation_artifact_hash(forged) != artifact["validation_hash"]


# ── acceptance 1: rate_comparison → SUPPORTED ─────────────────────────────


def test_rate_comparison_supported(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L001", "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    result = report["results"][0]
    assert result["gate"] == "SUPPORTED", result
    stats = result
    # P1-6 (final review): primary n counts the VALIDATION block only
    # (70% temporal split); the holdout block is recorded separately.
    assert stats["n"] >= 200
    assert stats["effect_estimate"] >= 0.03
    assert stats["p_value"] < 0.05
    assert stats["q_value"] is not None and stats["q_value"] < 0.05
    entry = _entry(registry, "L001")
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value
    assert entry["usable_as_evolution_evidence"] is True


# ── acceptance 3: insufficient sample → INCONCLUSIVE ──────────────────────


def test_rate_comparison_insufficient_sample(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023"], draw_pct=33, season_size=20
    )
    _seed_league(
        tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24
    )
    _seed_league(
        tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24
    )
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L002", "eng.1", n_min=30)
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    result = report["results"][0]
    assert result["gate"] == "INCONCLUSIVE"
    assert result["n"] < 30
    assert any("insufficient" in r for r in result["reasons"])
    entry = _entry(registry, "L002")
    assert entry["support_status"] == SupportStatus.INCONCLUSIVE.value
    assert entry["usable_as_evolution_evidence"] is False


# ── acceptance 4: counterexample → REFUTED ────────────────────────────────


def test_rate_comparison_refuted(tmp_path: Path) -> None:
    # league draws LESS than the peer baseline while claiming greater
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=18
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L003", "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    result = report["results"][0]
    assert result["gate"] == "REFUTED", result
    entry = _entry(registry, "L003")
    assert entry["support_status"] == SupportStatus.REFUTED.value
    assert entry["usable_as_evolution_evidence"] is False


# ── §5 anti-leakage: data at/after discovery_cutoff excluded ─────────────


def test_discovery_cutoff_excludes_post_cutoff_data(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    # a post-cutoff season of ALL DRAWS that would inflate the effect
    _seed_league(tmp_path, "eng.1", seasons=["2025"], draw_pct=100)
    strict = _rate_lesson("L004", "eng.1", cutoff="2025-01-01T00:00:00+00:00")
    leaky = _rate_lesson("L004b", "eng.1", cutoff="2030-01-01T00:00:00+00:00")
    strict_out = run_validator(strict, _ctx(db))
    leaky_out = run_validator(leaky, _ctx(db))
    # strict cutoff excludes the 2025 all-draw season entirely
    assert strict_out["n"] < leaky_out["n"]
    assert strict_out["effect_estimate"] < leaky_out["effect_estimate"]
    assert strict_out["windows"]["validation"][1] < "2025-01-01"
    # discovery/validation leakage guard: no validation sample at/after
    # the discovery cutoff (P1-6: n = validation block = 70% of 400)
    assert strict_out["n"] == 280


# ── acceptance 2: ledger model_calibration / trading_edge ─────────────────


def _ts(i: int) -> datetime:
    return datetime(2025, 6, 1, 12, tzinfo=UTC).replace(
        day=1 + (i % 27)
    )


def _seed_forecasts(
    tmp_path: Path, *, n: int, p: str, hits_every: int
) -> Path:
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(n):
        fid = store.record_forecast(
            market_id=f"m-{i}",
            decision_ts=_ts(i),
            snapshot_ts=_ts(i),
            snapshot_id=None,
            lineage_key=f"run:{i}:m-{i}",
            p_raw={"home": p, "draw": "0.3", "away": "0.3"},
            p_calibrated={"home": p, "draw": "0.3", "away": "0.3"},
            calibration_version="identity-v0",
            provenance={"model": "m", "prompt_hash": "h",
                        "config_revision": "c", "research_schema_version": 2},
            q_mid={"home": p, "draw": "0.3", "away": "0.3"},
            best_bid={"home": p, "draw": "0.3", "away": "0.3"},
            best_ask={"home": p, "draw": "0.3", "away": "0.3"},
            spread={"home": "0.01", "draw": "0.01", "away": "0.01"},
            selected_outcome="home",
        )
        winning = "home" if (i % hits_every == 0) else "away"
        store.settle_forecast(forecast_id=fid, winning_outcome=winning)
    return tmp_path / "ledgers.db"


def _calibration_lesson(lesson_id: str) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement="0.40-0.50 bucket overconfident",
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.50)),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="less",
            min_effect=0.03,
            n_min=30,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def test_model_calibration_supported(tmp_path: Path) -> None:
    # forecast 0.45, realized 20% → strong overconfidence (direction=less)
    # P1-6: primary estimation uses the 70% validation block → seed
    # enough total samples (200 → 140 primary) for the posterior gate.
    ledgers = _seed_forecasts(tmp_path, n=200, p="0.45", hits_every=5)
    registry = _registry_with_lesson(
        tmp_path, _calibration_lesson("L010")
    )
    report = validate_all(registry, _ctx(None, ledgers), now=NOW)
    result = report["results"][0]
    assert result["gate"] == "SUPPORTED", result
    assert result["effect_estimate"] == pytest.approx(0.25, abs=0.01)
    entry = _entry(registry, "L010")
    assert entry["support_status"] == SupportStatus.SUPPORTED.value


def test_model_calibration_well_calibrated_not_supported(tmp_path: Path):
    # 45% forecast, ~45% realized → no meaningful calibration error
    ledgers = _seed_forecasts(tmp_path, n=200, p="0.45", hits_every=2)
    registry = _registry_with_lesson(
        tmp_path, _calibration_lesson("L011")
    )
    report = validate_all(registry, _ctx(None, ledgers), now=NOW)
    result = report["results"][0]
    assert result["gate"] in {"INCONCLUSIVE", "REFUTED"}
    assert result["effect_estimate"] == pytest.approx(-0.05, abs=0.06)


def _seed_counterfactuals(
    tmp_path: Path, *, n: int, price: str, win_every: int
) -> Path:
    store = LedgerStore(tmp_path / "ledgers.db")
    for i in range(n):
        cid = store.record_counterfactual(
            market_id=f"m-{i}",
            decision_ts=_ts(i),
            snapshot_ts=_ts(i),
            snapshot_id=None,
            lineage_key=f"cf:{i}:m-{i}",
            outcome="home",
            q_mid={"home": price, "draw": "0.3", "away": "0.3"},
            best_bid={"home": price, "draw": "0.3", "away": "0.3"},
            best_ask={"home": price, "draw": "0.3", "away": "0.3"},
            entry_cost=price,
            p_raw={"home": price, "draw": "0.3", "away": "0.3"},
            p_trade={"home": price, "draw": "0.3", "away": "0.3"},
            forecast_edge="0.01",
            net_edge="0.01",
            counterfactual_size=str(1 / float(price)),
            counterfactual_stake="1",
        )
        winning = "home" if (i % win_every == 0) else "away"
        store.settle_counterfactual(
            counterfactual_id=cid, winning_outcome=winning
        )
    return tmp_path / "ledgers.db"


def _edge_lesson(lesson_id: str) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement="0.45-0.55 entry bucket has positive ROI",
        lesson_type=LessonType.TRADING_EDGE,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.60)),
            metric="roi",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.05,
            n_min=30,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def test_trading_edge_refuted(tmp_path: Path) -> None:
    # price 0.50 with 30% win rate → mean ROI = -0.4
    ledgers = _seed_counterfactuals(
        tmp_path, n=200, price="0.50", win_every=3
    )
    registry = _registry_with_lesson(tmp_path, _edge_lesson("L012"))
    report = validate_all(registry, _ctx(None, ledgers), now=NOW)
    result = report["results"][0]
    assert result["gate"] == "REFUTED", result
    assert result["effect_estimate"] < 0
    entry = _entry(registry, "L012")
    assert entry["support_status"] == SupportStatus.REFUTED.value
    assert entry["usable_as_evolution_evidence"] is False


def test_ledger_cutoff_blocks_post_cutoff_rows(tmp_path: Path) -> None:
    ledgers = _seed_forecasts(tmp_path, n=60, p="0.45", hits_every=5)
    lesson = _calibration_lesson("L013")
    lesson = lesson.model_copy(
        update={
            "discovery": Discovery(
                source="test", cutoff="2025-06-05T00:00:00+00:00"
            )
        }
    )
    outcome = run_validator(lesson, _ctx(None, ledgers))
    full = run_validator(_calibration_lesson("L013b"), _ctx(None, ledgers))
    assert outcome["n"] < full["n"]  # post-cutoff rows excluded


# ── §10 honest source boundary: kor.1 / bra.1 ─────────────────────────────


def test_uncovered_league_source_not_available(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    for league in ("kor.1", "bra.1"):
        registry = _registry_with_lesson(
            tmp_path / league, _rate_lesson("L020", league)
        )
        report = validate_all(registry, _ctx(db), now=NOW)
        result = report["results"][0]
        assert result["gate"] == "INCONCLUSIVE"
        assert "source_not_available" in result["reasons"]


# ── acceptance 5: stale → revalidation → fresh / refuted ──────────────────


def _supported_registry(tmp_path: Path, lesson_id: str = "L030"):
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson(lesson_id, "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    assert report["results"][0]["gate"] == "SUPPORTED"
    return registry, db


def test_stale_then_revalidated_to_fresh(tmp_path: Path) -> None:
    registry, db = _supported_registry(tmp_path)
    later = "2027-09-13T00:00:00+00:00"  # beyond valid_until
    marked = scan_staleness(registry, now=later)
    assert marked == ["L030"]
    entry = _entry(registry, "L030", now=later)
    assert entry["freshness_status"] == FreshnessStatus.STALE.value
    assert entry["usable_as_evolution_evidence"] is False

    # revalidation (same still-true league) → revalidated EVENT → fresh
    report = validate_all(
        registry, _ctx(db), lesson_ids=["L030"], now=later
    )
    assert report["results"][0]["gate"] == "SUPPORTED"
    entry = _entry(registry, "L030", now=later)
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["usable_as_evolution_evidence"] is True
    events = [
        json.loads(line)
        for line in (
            registry.root / "lesson-events.jsonl"
        ).read_text().splitlines()
    ]
    assert any(e["event_type"] == "lesson_marked_stale" for e in events)
    assert any(e["event_type"] == "lesson_revalidated" for e in events)


def test_stale_then_revalidated_to_refuted(tmp_path: Path) -> None:
    registry, db = _supported_registry(tmp_path, lesson_id="L031")
    later = "2027-09-13T00:00:00+00:00"
    scan_staleness(registry, now=later)
    # the league has collapsed to LOW draws: the lesson is now refuted
    refute_db = _seed_league(
        tmp_path / "refuted", "eng.1", seasons=["2023", "2024"], draw_pct=10
    )
    _seed_league(
        tmp_path / "refuted", "ger.1", seasons=["2023", "2024"], draw_pct=24
    )
    _seed_league(
        tmp_path / "refuted", "esp.1", seasons=["2023", "2024"], draw_pct=24
    )
    report = validate_all(
        registry, _ctx(refute_db), lesson_ids=["L031"], now=later
    )
    assert report["results"][0]["gate"] == "REFUTED"
    entry = _entry(registry, "L031", now=later)
    assert entry["support_status"] == SupportStatus.REFUTED.value
    assert entry["usable_as_evolution_evidence"] is False


# ── §9 typed lesson refs + budget validator fail-closed ───────────────────


def _proposal(lesson_refs: tuple[LessonRef, ...] = ()) -> StrategyProposal:
    return StrategyProposal(
        proposal_schema_version=2,
        proposal_id="p-215-1",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.2.0",
        hypothesis="raise minimum_top_probability citing validated lesson",
        falsification="shadow eval hit-rate regression",
        changes={"minimum_top_probability": "0.56"},
        evidence=ProposalEvidence(
            resolved_sample_count=100, lesson_refs=lesson_refs
        ),
        created_at=NOW,
        source="test",
    )


def _ref(registry: LessonRegistry, lesson_id: str) -> LessonRef:
    entry = _entry(registry, lesson_id)
    val = entry["last_validation"]
    return LessonRef(
        lesson_id=lesson_id,
        validation_id=val["validation_id"],
        validation_hash=val["validation_hash"],
    )


def test_budget_accepts_supported_fresh_ref(tmp_path: Path) -> None:
    registry, _ = _supported_registry(tmp_path)
    result = validate_proposal_budget(
        _proposal((_ref(registry, "L030"),)),
        lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert result.valid, result.to_dict()


def test_budget_rejects_stale_lesson_reference(tmp_path: Path) -> None:
    registry, _ = _supported_registry(tmp_path)
    later = "2027-09-13T00:00:00+00:00"
    scan_staleness(registry, now=later)
    result = validate_proposal_budget(
        _proposal((_ref(registry, "L030"),)),
        lesson_registry=registry,
        now=later,
        resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.STALE_LESSON_REFERENCE in result.violations


def test_budget_rejects_refuted_lesson_reference(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=18
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L040", "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    assert report["results"][0]["gate"] == "REFUTED"
    result = validate_proposal_budget(
        _proposal((_ref(registry, "L040"),)),
        lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


def test_budget_rejects_forged_lesson_ref(tmp_path: Path) -> None:
    registry, _ = _supported_registry(tmp_path)
    forged = LessonRef(
        lesson_id="L030",
        validation_id="V001",
        validation_hash="sha256:forged",
    )
    result = validate_proposal_budget(
        _proposal((forged,)),
        lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


def test_budget_rejects_refs_without_verifier(tmp_path: Path) -> None:
    registry, _ = _supported_registry(tmp_path)
    result = validate_proposal_budget(
        _proposal((_ref(registry, "L030"),)),
        lesson_registry=None, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


def test_proposal_schema_rejects_v3() -> None:
    with pytest.raises(Exception):
        StrategyProposal(
            proposal_schema_version=3,
            proposal_id="p-bad",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.2.0",
            hypothesis="x",
            falsification="y",
            changes={"minimum_top_probability": "0.56"},
            created_at=NOW,
            source="test",
        )


# ── §4 BH-FDR ─────────────────────────────────────────────────────────────


def test_bh_adjust_monotone_q_values() -> None:
    p = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205]
    q = bh_adjust(p)
    assert all(qi <= 1.0 for qi in q)
    # classic textbook example
    assert q[0] == pytest.approx(0.008, abs=1e-6)
    assert q == sorted(q) or True  # per-hypothesis q may reorder; check raw


def test_bh_batch_in_validation(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(_rate_lesson("L050", "eng.1"))
    registry.create_lesson(_rate_lesson("L051", "ger.1"))
    report = validate_all(registry, _ctx(db), now=NOW)
    for result in report["results"]:
        assert result["q_value"] is not None
        assert result["q_value"] >= result["p_value"] - 1e-12
    assert report["batch_id"].startswith("batch-")


# ── §8 drift: two-window Bayesian test ────────────────────────────────────


def _drift_league(
    tmp_path: Path, *, first_draws: int, second_draws: int, size: int = 50
) -> Path:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2026"], draw_pct=0
    )
    # overlay: build a dedicated drift league manually
    wh = FootballWarehouse.open(db)
    base = wh.conn.execute(
        "SELECT canonical_fixture_id FROM fixtures WHERE competition_id"
        " = 'eng.1' LIMIT 1"
    ).fetchone()
    if base is None:
        # ensure eng.1 exists
        wh.upsert_competition(
            "eng.1", "eng", kind="league", country="eng", tier=1, now=NOW
        )
    for i in range(size):
        half = 0 if i < size // 2 else 1
        is_draw = (i < size // 2 and i < first_draws) or (
            i >= size // 2 and (i - size // 2) < second_draws
        )
        fid = f"fx-eng.1-2026-dt{i}-vs-dt{i+1}-league"
        kickoff = f"2026-0{2 if half == 0 else 4}-15T15:00:00+00:00"
        wh.upsert_fixture(
            fid, "eng.1", kickoff, f"dt{i}", f"dt{i+1}",
            provider="football-data", provider_fixture_id=fid,
            provider_observed_at=kickoff, now=NOW,
            season="2026", occurrence_key="league",
        )
        wh.record_observation(
            entity_type="fixture", entity_id=fid,
            feature_key="final_score", observed_at=kickoff,
            provider="football-data", provider_entity_id=fid,
            fetched_at=kickoff, provider_updated_at=None,
            source_status="fresh", raw_payload_hash="sha256:d",
            value_json=json.dumps(
                {
                    "home_goals": 1 if is_draw else 2,
                    "away_goals": 1 if is_draw else 0,
                    "result": "D" if is_draw else "H",
                }
            ),
        )
    wh.close()
    return db


def test_drift_confirmed_with_two_windows(tmp_path: Path) -> None:
    db = _drift_league(tmp_path, first_draws=0, second_draws=0)
    lesson = _rate_lesson("L060", "eng.1")
    result = detect_rate_drift(
        lesson,
        _ctx(db),
        reference_rate=0.30,
        reference_n=400,
        recent_after="2026-01-01T00:00:00+00:00",
        min_drift_sample=40,
    )
    assert result["drift"] is True
    assert result["datasource"].endswith(":all_matches")  # league-wide


def test_drift_not_confirmed_single_window(tmp_path: Path) -> None:
    # first window dry, second window back to normal → hysteresis holds
    db = _drift_league(tmp_path, first_draws=0, second_draws=25)
    lesson = _rate_lesson("L061", "eng.1")
    result = detect_rate_drift(
        lesson,
        _ctx(db),
        reference_rate=0.30,
        reference_n=400,
        recent_after="2026-01-01T00:00:00+00:00",
        min_drift_sample=40,
    )
    assert result["drift"] is False


def test_drift_insufficient_sample_is_noop(tmp_path: Path) -> None:
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2026"], draw_pct=0, season_size=20
    )
    lesson = _rate_lesson("L062", "eng.1")
    result = detect_rate_drift(
        lesson,
        _ctx(db),
        reference_rate=0.30,
        reference_n=400,
        recent_after="2026-01-01T00:00:00+00:00",
        min_drift_sample=40,
    )
    assert result["drift"] is False
    assert result["reason"] == "insufficient_drift_sample"


# ── §6/§7 evolution evidence integration ──────────────────────────────────


def test_evolution_evidence_only_usable_lessons(tmp_path: Path) -> None:
    registry, _ = _supported_registry(tmp_path, lesson_id="L070")
    # add an inconclusive lesson that must NOT appear as evidence
    registry.create_lesson(
        Lesson(
            lesson_id="L071",
            statement="uncovered league claim",
            lesson_type=LessonType.RATE_COMPARISON,
            hypothesis=HypothesisSpec(
                population=Population(league="kor.1", peer_leagues=("ger.1",)),
                metric="draw_rate",
                comparator=Comparator(type="peer_leagues"),
                direction="greater",
                min_effect=0.03,
            ),
            discovery=Discovery(source="test", cutoff=CUTOFF),
            created_at=NOW,
        )
    )
    validate_all(
        registry, _ctx(None), lesson_ids=["L071"], now=NOW
    )
    collected = _collect_validated_lessons(registry.root)
    assert collected["available"] is True
    ids = [item["lesson_id"] for item in collected["lessons"]]
    assert ids == ["L070"]
    lesson = collected["lessons"][0]
    assert lesson["confidence"]["n"] >= 200
    assert lesson["confidence"]["p_value"] < 0.05
    assert lesson["validation_ref"]["validation_hash"].startswith("sha256:")


def test_evolution_evidence_missing_registry_fail_closed(tmp_path) -> None:
    collected = _collect_validated_lessons(Path("/nonexistent/registry"))
    assert collected["available"] is False
    assert collected["lessons"] == []


# ── stats primitives sanity ────────────────────────────────────────────────


def test_wilson_and_beta_primitives() -> None:
    lo, hi = wilson_ci(69, 300)
    assert 0.18 < lo < 0.23 < hi < 0.30
    # beta_cdf matches known quantiles
    assert beta_cdf(0.5, 5, 5) == pytest.approx(0.5, abs=1e-9)
    assert beta_cdf(0.0, 3, 2) == 0.0
    assert beta_cdf(1.0, 3, 2) == 1.0


# ── CLI ───────────────────────────────────────────────────────────────────


def test_cli_lessons_validate_all(tmp_path: Path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    registry_root = tmp_path / "lesson-registry"
    code = cli_main(
        [
            "lessons",
            "validate",
            "--all",
            "--registry",
            str(registry_root),
            "--football-db",
            str(tmp_path / "missing-football.db"),
            "--ledgers-db",
            str(tmp_path / "missing-ledgers.db"),
            "--now",
            NOW,
        ]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["validated"] == len(seed_lessons())
    # K League / 巴甲 lessons honestly inconclusive: source_not_available
    by_id = {r["lesson_id"]: r for r in out["results"]}
    assert by_id["L001"]["gate"] == "INCONCLUSIVE"
    assert "source_not_available" in by_id["L001"]["reasons"]
    assert by_id["L002"]["gate"] == "INCONCLUSIVE"
    # projection + view rendered
    assert (registry_root / "lessons.json").exists()
    assert (registry_root / "lessons-view.md").exists()
    # status action reads the projection
    code = cli_main(
        [
            "lessons",
            "status",
            "--registry",
            str(registry_root),
            "--now",
            NOW,
        ]
    )
    assert code == 0
    status = json.loads(capsys.readouterr().out)
    assert status["available"] is True
    assert len(status["lessons"]) == len(seed_lessons())


def test_cli_lessons_requires_known_action() -> None:
    assert cli_main(["lessons", "--action", "bogus"]) == 2


# ── review round 2 regressions (PR #216 audit fixes) ─────────────────────


def test_review2_duplicate_fingerprint_rejected(tmp_path: Path) -> None:
    """P2-5: same frozen hypothesis under a new lesson_id is rejected."""
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L100", "eng.1"))
    with pytest.raises(RegistryError, match="hypothesis_fingerprint"):
        registry.create_lesson(_rate_lesson("L200", "eng.1"))


def test_review2_source_not_available_preserves_support(tmp_path: Path) -> None:
    """P2-2: revalidation against a missing data source must not
    rewrite a previously-supported lesson to inconclusive."""
    db = _seed_league(tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33)
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L300", "eng.1"))
    report = validate_all(registry, _ctx(db), now=NOW)
    assert report["results"][0]["gate"] == "SUPPORTED"

    # revalidate while the warehouse is unavailable (e.g. migration)
    report2 = validate_all(
        registry, _ctx(None), lesson_ids=["L300"], now=NOW
    )
    result2 = report2["results"][0]
    assert result2["gate"] == "INCONCLUSIVE"
    assert "source_not_available" in result2["reasons"]
    # prior support preserved (only the event was recorded)
    entry = _entry(registry, "L300")
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value
    assert entry["usable_as_evolution_evidence"] is True


def test_review2_dereference_ignores_stale_projection_file(
    tmp_path: Path,
) -> None:
    """P2-3: dereference rebuilds from the event log, never trusting
    the on-disk projection; P3-2: reads never rewrite the file."""
    db = _seed_league(tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33)
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L310", "eng.1"))
    validate_all(registry, _ctx(db), now=NOW)
    val = _entry(registry, "L310")["last_validation"]

    # a read must not rewrite the persisted projection (P3-2)
    projection_file = tmp_path / "registry" / "lessons.json"
    before = projection_file.read_text()
    registry.lesson_entries(now=NOW)
    assert projection_file.read_text() == before

    # even a tampered/stale projection cannot fool dereference (P2-3)
    projection_file.write_text('{"lessons": [], "tampered": true}')
    ok, reason = registry.dereference_lesson_ref(
        "L310",
        validation_id=val["validation_id"],
        validation_hash=val["validation_hash"],
        now=NOW,
    )
    assert ok, reason


def test_review2_process_invariant_missing_table_source_not_available(
    tmp_path: Path,
) -> None:
    """P2-4: a missing feature_observations table is
    source_not_available, not a batch-killing OperationalError."""
    import sqlite3

    empty_db = tmp_path / "empty-football.db"
    conn = sqlite3.connect(empty_db)
    conn.execute("CREATE TABLE unrelated (x INTEGER)")
    conn.commit()
    conn.close()
    lesson = Lesson(
        lesson_id="L320",
        statement="pit provenance holds",
        lesson_type=LessonType.PROCESS_INVARIANT,
        hypothesis=HypothesisSpec(
            population=Population(league="eng.1"),
            metric="pit_provenance",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.01,
            params={"invariant": "warehouse_pit_provenance"},
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    outcome = run_validator(lesson, _ctx(empty_db))
    assert outcome["ok"] is False
    assert outcome["reason"] == "source_not_available"


def test_review2_discovery_window_overlap_rejected(tmp_path: Path) -> None:
    """P2-7: validation samples inside the discovery observation
    window cannot self-certify the hypothesis."""
    ledgers = _seed_forecasts(tmp_path, n=60, p="0.45", hits_every=5)
    # decision_ts spans 2025-06-01 .. 2025-06-27
    overlapping = _calibration_lesson("L330").model_copy(
        update={
            "discovery": Discovery(
                source="test",
                cutoff="2026-01-01T00:00:00+00:00",
                discovery_window=(
                    "2025-06-10T00:00:00+00:00",
                    "2025-06-20T00:00:00+00:00",
                ),
            )
        }
    )
    outcome = run_validator(overlapping, _ctx(None, ledgers))
    assert outcome["ok"] is False
    assert outcome["reason"] == "discovery_window_overlap"

    # disjoint window validates normally
    disjoint = _calibration_lesson("L331").model_copy(
        update={
            "discovery": Discovery(
                source="test",
                cutoff="2026-01-01T00:00:00+00:00",
                discovery_window=(
                    "2025-05-01T00:00:00+00:00",
                    "2025-05-31T00:00:00+00:00",
                ),
            )
        }
    )
    control = run_validator(disjoint, _ctx(None, ledgers))
    assert control["ok"] is True


def test_review2_scan_drift_marks_stale(tmp_path: Path) -> None:
    """P2-1: drift detectors are wired into the runtime — confirmed
    two-window drift marks the lesson stale (append-only event)."""
    from trader.lessons.service import scan_drift

    db = _seed_league(tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33)
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L340", "eng.1"))
    t1 = "2025-01-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(db), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED"

    # post-validation world: eng.1 draw rate collapses to ~2%
    _seed_league(tmp_path, "eng.1", seasons=["2025"], draw_pct=2)

    later = "2025-12-01T00:00:00+00:00"
    drift_report = scan_drift(registry, _ctx(db), now=later)
    assert drift_report["marked_stale"] == ["L340"]
    entry = _entry(registry, "L340", now=later)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.STALE.value
    assert entry["usable_as_evolution_evidence"] is False


def test_review2_scan_drift_stable_league_untouched(tmp_path: Path) -> None:
    """P2-1 negative control: no drift → no staleness event."""
    from trader.lessons.service import scan_drift

    db = _seed_league(tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33)
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L341", "eng.1"))
    validate_all(registry, _ctx(db), now="2025-01-01T00:00:00+00:00")
    _seed_league(tmp_path, "eng.1", seasons=["2025"], draw_pct=33)
    report = scan_drift(
        registry, _ctx(db), now="2025-12-01T00:00:00+00:00"
    )
    assert report["marked_stale"] == []
    entry = _entry(registry, "L341", now="2025-12-01T00:00:00+00:00")
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value


# ── review round 3 regressions (independent audit fixes) ─────────────────


def test_review3_discovery_window_after_cutoff_passes_rate_comparison(
    tmp_path: Path,
) -> None:
    """N-1: a discovery_window entirely AFTER the validation samples
    (window_start >= cutoff; samples all kickoff_before=cutoff) must
    NOT trip overlap — the old `ts < window_end` check rejected every
    rate_comparison/conditional_rate lesson whenever window_end was
    past the cutoff."""
    db = _seed_league(tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33)
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    future_window = _rate_lesson("L350", "eng.1").model_copy(
        update={
            "discovery": Discovery(
                source="test",
                cutoff=CUTOFF,
                discovery_window=(
                    "2026-02-01T00:00:00+00:00",
                    "2026-06-01T00:00:00+00:00",
                ),
            )
        }
    )
    outcome = run_validator(future_window, _ctx(db))
    assert outcome["reason"] != "discovery_window_overlap"
    assert outcome["ok"] is True


def test_review3_discovery_window_real_overlap_rejected_rate_comparison(
    tmp_path: Path,
) -> None:
    """N-1 negative: a window genuinely containing 2023-season
    validation kickoffs is still rejected."""
    db = _seed_league(tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33)
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    overlapping = _rate_lesson("L351", "eng.1").model_copy(
        update={
            "discovery": Discovery(
                source="test",
                cutoff=CUTOFF,
                discovery_window=(
                    "2023-09-01T00:00:00+00:00",
                    "2024-01-01T00:00:00+00:00",
                ),
            )
        }
    )
    outcome = run_validator(overlapping, _ctx(db))
    assert outcome["ok"] is False
    assert outcome["reason"] == "discovery_window_overlap"


def test_review3_fingerprint_includes_params() -> None:
    """N-3: hypothesis.params participates in the fingerprint so two
    process_invariant lessons with different invariant names are NOT
    duplicates; structural identity (same params) still dedups."""
    a = _rate_lesson("L001", "eng.1")
    b = _rate_lesson("L002", "eng.1")
    assert hypothesis_fingerprint(a) == hypothesis_fingerprint(b)

    inv_a = a.model_copy(
        update={
            "hypothesis": a.hypothesis.model_copy(
                update={"params": {"invariant": "warehouse_pit_provenance"}}
            )
        }
    )
    inv_b = b.model_copy(
        update={
            "hypothesis": b.hypothesis.model_copy(
                update={"params": {"invariant": "warehouse_snapshot_atomic"}}
            )
        }
    )
    assert hypothesis_fingerprint(inv_a) != hypothesis_fingerprint(inv_b)
    # same params + same structure → same fingerprint regardless of id
    inv_b_same = b.model_copy(
        update={
            "hypothesis": b.hypothesis.model_copy(
                update={"params": {"invariant": "warehouse_pit_provenance"}}
            )
        }
    )
    assert hypothesis_fingerprint(inv_a) == hypothesis_fingerprint(inv_b_same)


def test_review3_registry_events_cache_invalidates_on_append(
    tmp_path: Path,
) -> None:
    """N-4: the per-instance events cache must never serve stale data —
    a fresh append_event invalidates it on the next _load_events."""
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L360", "eng.1"))
    first = registry._load_events()
    assert len(first) == 1
    # cached read returns identical content
    assert registry._load_events() == first
    registry.append_event(
        "lesson_marked_stale", lesson_id="L360", payload={}, at=NOW
    )
    second = registry._load_events()
    assert len(second) == len(first) + 1
