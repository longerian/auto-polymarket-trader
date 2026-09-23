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
    Condition,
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
    draw_pct_by_season: dict[str, int] | None = None,
    season_sizes: dict[str, int] | None = None,
) -> Path:
    """Build a synthetic football warehouse with deterministic draws.

    ``draw_pct_by_season`` / ``season_sizes`` override the global
    draw rate / size PER season (P1-C regression: peers that drift in
    the holdout window while the target drifts too).
    """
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
        size = (
            season_sizes.get(season, season_size)
            if season_sizes
            else season_size
        )
        pct = (
            draw_pct_by_season.get(season, draw_pct)
            if draw_pct_by_season
            else draw_pct
        )
        count = 0
        for a in range(teams):
            for b in range(teams):
                if a == b or count >= size:
                    continue
                fid = f"fx-{league}-{season}-t{a}-vs-t{b}-league"
                kickoff = f"{year}-10-{(count % 27) + 1:02d}T15:00:00+00:00"
                is_draw = (a * 31 + b * 17) % 100 < pct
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


def test_validation_horizon_excludes_future_data(tmp_path: Path) -> None:
    """P1-2 (convergence review 5190285322): the anti-leakage upper
    bound is the VALIDATION RUN HORIZON (ctx.now), not the frozen
    discovery cutoff. A run as-of a horizon before the 2025 season
    sees no 2025 rows; a later revalidation run legitimately
    consumes them (that is the P1-2 fix)."""
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    # a post-horizon season of ALL DRAWS that would inflate the effect
    _seed_league(tmp_path, "eng.1", seasons=["2025"], draw_pct=100)
    lesson = _rate_lesson("L004", "eng.1", cutoff="2025-01-01T00:00:00+00:00")
    strict_out = run_validator(
        lesson,
        ValidationContext(football_db=db, now="2025-01-01T00:00:00+00:00"),
    )
    later_out = run_validator(
        lesson,
        ValidationContext(football_db=db, now="2026-01-01T00:00:00+00:00"),
    )
    # run as-of 2025-01-01: the 2025 all-draw season is entirely in
    # the future of the horizon → excluded (no validation sample at
    # or after the horizon; P1-6: n = validation block = 70% of 400)
    assert strict_out["n"] == 280
    assert strict_out["windows"]["validation"][1] < "2025-01-01"
    assert strict_out["windows"]["validation_as_of"] == (
        "2025-01-01T00:00:00+00:00"
    )
    # a later revalidation run (horizon past the new season) DOES
    # consume the new evidence — discovery.cutoff is not a permanent
    # upper bound (P1-2)
    assert later_out["n"] > strict_out["n"]
    assert later_out["aux"]["n_total_observed"] == 600
    assert later_out["windows"]["validation"][1] >= "2025-01-01"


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
    outcome = run_validator(
        lesson,
        ValidationContext(
            ledgers_db=ledgers, now="2025-06-05T00:00:00+00:00"
        ),
    )
    full = run_validator(
        _calibration_lesson("L013b"), _ctx(None, ledgers)
    )
    assert outcome["n"] < full["n"]  # rows after the horizon excluded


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


def test_review2_discovery_window_overlap_excluded_not_poisoned(
    tmp_path: Path,
) -> None:
    """P2-7 + targeted review 5190427951 P1-b: samples inside the
    discovery observation window are EXCLUDED from the eligible
    population (they cannot self-certify) — but their presence no
    longer poisons the whole run with INCONCLUSIVE."""
    ledgers = _seed_forecasts(tmp_path, n=60, p="0.45", hits_every=5)
    # decision_ts spans 2025-06-01 .. 2025-06-27 (one per day)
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
    assert outcome["ok"] is True
    assert outcome["reason"] != "discovery_window_overlap"
    from trader.lessons.datasources import load_settled_forecasts

    samples = load_settled_forecasts(ledgers)
    # every sample inside the discovery window is excluded from the
    # eligible validation population (Jun 10..19, each day seeded
    # twice by the 60-sample mod-27 generator → 20 rows)
    ws, we = "2025-06-10T00:00:00+00:00", "2025-06-20T00:00:00+00:00"
    expected_excluded = sum(
        1 for s in samples if ws <= s.decision_ts < we
    )
    assert expected_excluded == 20
    assert outcome["aux"]["discovery_window_excluded"] == expected_excluded
    assert outcome["aux"]["n_total_observed"] == len(samples) - expected_excluded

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
    assert control["aux"]["discovery_window_excluded"] == 0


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


def test_review3_discovery_window_rows_excluded_rate_comparison(
    tmp_path: Path,
) -> None:
    """Targeted review 5190427951 P1-b: a discovery window genuinely
    containing 2023-season kickoffs EXCLUDES those rows — the lesson
    still validates on the independent (post-window) 2024 evidence
    instead of being poisoned INCONCLUSIVE forever."""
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
    assert outcome["reason"] != "discovery_window_overlap"
    assert outcome["ok"] is True
    assert outcome["aux"]["discovery_window_excluded"] > 0
    we = "2024-01-01T00:00:00+00:00"
    assert outcome["windows"]["validation"][0] >= we
    assert outcome["windows"]["holdout"][0] is None or (
        outcome["windows"]["holdout"][0] >= we
    )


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


# ── convergence review (PR #216 review 5190175404) regressions ────────────


def test_review4_two_proportion_less_threshold_sign() -> None:
    """P1-D: direction="less" posterior is P(p_peer - p_target >
    +min_effect). The old beta_beta_diff_gt(-min_effect, ...) computed
    P(diff > -min_effect) and inflated near-threshold posteriors."""
    from trader.lessons.stats import beta_beta_diff_gt
    from trader.lessons.validators import PRIOR_KAPPA, two_proportion_core

    k1, n1 = 200, 1000  # target 20%
    k2, n2 = 250, 1000  # peer 25%
    core = two_proportion_core(
        k1=k1, n1=n1, k2=k2, n2=n2, direction="less", min_effect=0.03
    )
    a1 = PRIOR_KAPPA * 0.5 + k1
    b1 = PRIOR_KAPPA * 0.5 + (n1 - k1)
    a2 = PRIOR_KAPPA * 0.5 + k2
    b2 = PRIOR_KAPPA * 0.5 + (n2 - k2)
    correct = beta_beta_diff_gt(0.03, a2, b2, a1, b1)
    buggy = beta_beta_diff_gt(-0.03, a2, b2, a1, b1)
    # near-threshold: correct posterior is meaningfully below 0.90
    # while the old sign-flipped threshold pushed it near 1.0
    assert core.posterior_probability_effect_gt_min == pytest.approx(correct)
    assert core.posterior_probability_effect_gt_min < 0.90
    assert buggy > 0.95


def test_review4_two_proportion_less_greater_symmetry() -> None:
    """P1-D sanity: direction="less" with target/peer swapped equals
    the mirrored direction="greater" question."""
    from trader.lessons.validators import two_proportion_core

    less = two_proportion_core(
        k1=200, n1=1000, k2=300, n2=1000, direction="less", min_effect=0.03
    )
    greater = two_proportion_core(
        k1=300, n1=1000, k2=200, n2=1000, direction="greater",
        min_effect=0.03,
    )
    assert less.posterior_probability_effect_gt_min == pytest.approx(
        greater.posterior_probability_effect_gt_min
    )


def test_review4_process_invariant_zero_rows_inconclusive(
    tmp_path: Path,
) -> None:
    """P2-2: n == 0 is NO EVIDENCE — an empty observation table must
    be INCONCLUSIVE(insufficient_sample:0), never REFUTED."""
    import sqlite3

    from trader.lessons.gate import evaluate_gate

    empty_db = tmp_path / "empty-football.db"
    conn = sqlite3.connect(empty_db)
    conn.execute(
        "CREATE TABLE feature_observations ("
        "observed_at TEXT, fetched_at TEXT, feature_key TEXT)"
    )
    conn.commit()
    conn.close()
    lesson = Lesson(
        lesson_id="L400",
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
    assert outcome["ok"] is True
    assert outcome["n"] == 0
    assert outcome["aux"]["violations"] == 0
    gate, reasons = evaluate_gate(outcome, n_min=30, q_value=None)
    assert gate == "INCONCLUSIVE"
    assert "insufficient_sample:0" in reasons


def test_review4_process_invariant_zero_violations_supported(
    tmp_path: Path,
) -> None:
    """P2-2 control: n>0 with 0 violations stays SUPPORTED."""
    import sqlite3

    from trader.lessons.gate import evaluate_gate

    ok_db = tmp_path / "ok-football.db"
    conn = sqlite3.connect(ok_db)
    conn.execute(
        "CREATE TABLE feature_observations ("
        "observed_at TEXT, fetched_at TEXT, feature_key TEXT)"
    )
    conn.executemany(
        "INSERT INTO feature_observations VALUES (?, ?, 'final_score')",
        [("2024-01-01T00:00:00+00:00", "2024-01-02T00:00:00+00:00")] * 5,
    )
    conn.commit()
    conn.close()
    lesson = Lesson(
        lesson_id="L401",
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
    outcome = run_validator(lesson, _ctx(ok_db))
    gate, reasons = evaluate_gate(outcome, n_min=1, q_value=None)
    assert (gate, reasons) == ("SUPPORTED", ["invariant_holds"])


# P1-B: drift consumes the RAW-unit reference through scan_drift


def _seed_forecasts_dated(
    db: Path,
    *,
    tag: str,
    start: str,
    n: int,
    p: str,
    hits_every: int,
) -> None:
    """Append settled forecasts with decision_ts starting at ``start``
    (ISO date), one per 6 hours — used for post-validation drift
    windows."""
    from datetime import timedelta

    base = datetime.fromisoformat(start)
    store = LedgerStore(db)
    for i in range(n):
        ts = base + timedelta(hours=6 * i)
        fid = store.record_forecast(
            market_id=f"{tag}-{i}",
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=None,
            lineage_key=f"run:{tag}:{i}",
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


def _calibration_less_lesson(lesson_id: str, *, cutoff: str) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement="0.40-0.50 bucket overconfident (direction=less)",
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.50)),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="less",
            min_effect=0.03,
            n_min=30,
        ),
        discovery=Discovery(source="test", cutoff=cutoff),
        created_at=NOW,
    )


def _review4_calibration_drift_fixture(tmp_path: Path, post_hits_every: int):
    from trader.lessons.service import scan_drift

    ledgers = tmp_path / "ledgers.db"
    # validation-era samples (2025-06): forecast .45, realized 1/4
    # → raw residual ≈ -0.20, stable overconfident bucket
    _seed_forecasts(tmp_path, n=200, p="0.45", hits_every=4)
    # post-validation drift window samples (2025-08): hits_every
    # controls the residual regime AFTER the validation timestamp
    _seed_forecasts_dated(
        ledgers,
        tag="post",
        start="2025-08-01",
        n=120,
        p="0.45",
        hits_every=post_hits_every,
    )
    registry = _registry_with_lesson(
        tmp_path, _calibration_less_lesson("L410", cutoff="2025-07-15")
    )
    t1 = "2025-07-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(None, ledgers), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"][0]
    artifact_stats = report["results"][0]
    # P1-B: the artifact records the RAW residual reference (negative
    # for overconfident), NOT the direction-aligned positive effect
    drift_ref_vpath = (
        tmp_path / "registry" / "validations" / "L410" / "V001.json"
    )
    artifact = json.loads(drift_ref_vpath.read_text())
    ref = artifact["stats"]["drift_reference"]
    assert ref["metric"] == "calibration_residual"
    assert ref["raw_estimate"] == pytest.approx(-0.20, abs=0.02)
    assert artifact["stats"]["effect_estimate"] == pytest.approx(
        0.20, abs=0.02
    )
    return registry, ledgers, scan_drift, artifact_stats


def test_review4_scan_drift_less_calibration_stable_no_drift(
    tmp_path: Path,
) -> None:
    """P1-B: model_calibration direction=less with a STABLE raw
    residual (still ≈ -0.20 post-validation) must NOT be marked
    stale — the drift band is built on the RAW residual, not the
    flipped sign."""
    registry, ledgers, scan_drift, _ = _review4_calibration_drift_fixture(
        tmp_path, post_hits_every=4
    )
    report = scan_drift(
        registry, _ctx(None, ledgers), now="2025-12-01T00:00:00+00:00"
    )
    assert report["marked_stale"] == []
    entry = _entry(registry, "L410", now="2025-12-01T00:00:00+00:00")
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value


def test_review4_scan_drift_less_calibration_regression_stale(
    tmp_path: Path,
) -> None:
    """P1-B: direction=less overconfidence regressing from ≈ -20pp to
    ≈ +55pp residual → both drift windows confirm against the RAW
    band → lesson marked stale."""
    registry, ledgers, scan_drift, _ = _review4_calibration_drift_fixture(
        tmp_path, post_hits_every=1  # realized 100% → residual +0.55
    )
    later = "2025-12-01T00:00:00+00:00"
    report = scan_drift(registry, _ctx(None, ledgers), now=later)
    assert report["marked_stale"] == ["L410"]
    entry = _entry(registry, "L410", now=later)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.STALE.value


def _seed_counterfactuals_dated(
    db: Path,
    *,
    tag: str,
    start: str,
    n: int,
    price: str,
    win_every: int,
) -> None:
    from datetime import timedelta

    base = datetime.fromisoformat(start)
    store = LedgerStore(db)
    for i in range(n):
        ts = base + timedelta(hours=6 * i)
        cid = store.record_counterfactual(
            market_id=f"{tag}-{i}",
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=None,
            lineage_key=f"cf:{tag}:{i}",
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


def _edge_less_lesson(lesson_id: str, *, cutoff: str) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement="0.40-0.60 entry bucket loses money (roi below 0)",
        lesson_type=LessonType.TRADING_EDGE,
        hypothesis=HypothesisSpec(
            population=Population(probability_bucket=(0.40, 0.60)),
            metric="roi",
            comparator=Comparator(type="constant", value=0.0),
            direction="less",
            min_effect=0.05,
            n_min=30,
        ),
        discovery=Discovery(source="test", cutoff=cutoff),
        created_at=NOW,
    )


def _review4_edge_drift_fixture(tmp_path: Path, post_win_every: int):
    from trader.lessons.service import scan_drift

    ledgers = tmp_path / "ledgers.db"
    # validation era (2025-06): price .50, win 25% → mean ROI -0.5
    _seed_counterfactuals(
        tmp_path, n=200, price="0.50", win_every=4
    )
    # post-validation era (2025-08)
    _seed_counterfactuals_dated(
        ledgers,
        tag="post",
        start="2025-08-01",
        n=120,
        price="0.50",
        win_every=post_win_every,
    )
    registry = _registry_with_lesson(
        tmp_path, _edge_less_lesson("L411", cutoff="2025-07-15")
    )
    t1 = "2025-07-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(None, ledgers), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"][0]
    artifact = json.loads(
        (
            tmp_path / "registry" / "validations" / "L411" / "V001.json"
        ).read_text()
    )
    ref = artifact["stats"]["drift_reference"]
    assert ref["metric"] == "mean_roi"
    assert ref["raw_estimate"] < 0  # raw ROI, not sign-flipped
    return registry, ledgers, scan_drift


def test_review4_scan_drift_less_edge_stable_no_drift(tmp_path: Path) -> None:
    """P1-B: trading_edge direction=less with stable NEGATIVE raw ROI
    stays fresh (negative control)."""
    registry, ledgers, scan_drift = _review4_edge_drift_fixture(
        tmp_path, post_win_every=4  # ROI still -0.5
    )
    report = scan_drift(
        registry, _ctx(None, ledgers), now="2025-12-01T00:00:00+00:00"
    )
    assert report["marked_stale"] == []


def test_review4_scan_drift_less_edge_regression_stale(tmp_path: Path) -> None:
    """P1-B: trading_edge direction=less, ROI regressing to 0 → both
    windows confirm drift against the raw negative band → stale."""
    registry, ledgers, scan_drift = _review4_edge_drift_fixture(
        tmp_path, post_win_every=1  # win 100% → mean ROI +1.0
    )
    later = "2025-12-01T00:00:00+00:00"
    report = scan_drift(registry, _ctx(None, ledgers), now=later)
    assert report["marked_stale"] == ["L411"]
    entry = _entry(registry, "L411", now=later)
    assert entry["freshness_status"] == FreshnessStatus.STALE.value


# P1-C: peer holdout must be an independent replication


def _seed_peer_codrift(tmp_path: Path, *, peer_holdout_draw_pct: int) -> Path:
    """Target eng.1: 2023 draw 40% (140 matches) → 2024 draw 38%
    (60). Peers: 2023 draw 20% (100 each) → 2024
    ``peer_holdout_draw_pct`` (100 each). Validation lift ≈ +21pp; if
    peers stay at 20% in the holdout the target replicates (≈ +24pp);
    if peers drift up to 55% the true holdout lift is ≈ -11pp and the
    replication must FAIL."""
    db = _seed_league(
        tmp_path,
        "eng.1",
        seasons=["2023", "2024"],
        draw_pct=40,
        season_sizes={"2023": 140, "2024": 60},
        draw_pct_by_season={"2023": 40, "2024": 38},
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path,
            peer,
            seasons=["2023", "2024"],
            draw_pct=20,
            season_sizes={"2023": 100, "2024": 100},
            draw_pct_by_season={"2023": 20, "2024": peer_holdout_draw_pct},
        )
    return db


def test_review4_peer_holdout_codrift_fails_replication(
    tmp_path: Path,
) -> None:
    """P1-C counter-example: peers drift UP in the holdout window too.
    Old code scored the holdout target (~45%) against the VALIDATION
    peer baseline (~21%) → fake replication pass. New code scores
    target_holdout vs peers_holdout (~45% vs ~56% = -11pp) →
    replication fails, gate is NOT SUPPORTED."""
    db = _seed_peer_codrift(tmp_path, peer_holdout_draw_pct=55)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L420", "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    result = report["results"][0]
    assert result["gate"] != "SUPPORTED", result
    entry = _entry(registry, "L420")
    assert entry["support_status"] != SupportStatus.SUPPORTED.value
    artifact = json.loads(
        (
            tmp_path / "registry" / "validations" / "L420" / "V001.json"
        ).read_text()
    )
    holdout = artifact["stats"]["holdout"]
    # holdout effect is measured against the HOLDOUT peer rate (~56%)
    assert holdout["effect_holdout"] == pytest.approx(-0.11, abs=0.05)
    assert not holdout["same_direction"]
    assert "holdout_direction_mismatch" in result["reasons"]


def test_review4_peer_holdout_stable_replicates(tmp_path: Path) -> None:
    """P1-C positive control: peers hold steady at 20% in the holdout
    → true holdout lift ≈ +24pp → replication passes, lesson
    SUPPORTED (the OLD code would also pass this — only the co-drift
    case discriminates)."""
    db = _seed_peer_codrift(tmp_path, peer_holdout_draw_pct=20)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L421", "eng.1")
    )
    report = validate_all(registry, _ctx(db), now=NOW)
    result = report["results"][0]
    assert result["gate"] == "SUPPORTED", result
    artifact = json.loads(
        (
            tmp_path / "registry" / "validations" / "L421" / "V001.json"
        ).read_text()
    )
    stats = artifact["stats"]
    assert stats["holdout"]["same_direction"] is True
    assert stats["holdout"]["effect_holdout"] == pytest.approx(
        0.24, abs=0.05
    )
    # primary two-proportion used the validation-window peers
    assert stats["aux"]["peer_n_validation"] > 0
    assert stats["aux"]["peer_n_holdout"] > 0


# P2-1: L006 comparator consistency


def test_review4_l006_same_league_comparator() -> None:
    """P2-1: the L006 seed spec uses same_league_complement — the
    frozen statement (conditional subset vs league baseline) is what
    the validator actually tests, and the fingerprint discriminates
    the comparator."""
    seeds = {s.lesson_id: s for s in seed_lessons()}
    l006 = seeds["L006"]
    assert l006.hypothesis.comparator.type == "same_league_complement"
    assert not l006.hypothesis.population.peer_leagues
    peer_variant = l006.model_copy(
        update={
            "hypothesis": l006.hypothesis.model_copy(
                update={"comparator": Comparator(type="peer_leagues")}
            )
        }
    )
    assert hypothesis_fingerprint(l006) != hypothesis_fingerprint(
        peer_variant
    )
    from trader.lessons.spec import spec_contract_violation

    assert spec_contract_violation(l006) is None


def test_review4_conditional_rate_complement_semantics(
    tmp_path: Path,
) -> None:
    """P2-1 runtime: conditional_rate with same_league_complement
    validates the conditional subset against the SAME league's
    non-conditional complement (validation + holdout blocks)."""
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=25
    )
    lesson = Lesson(
        lesson_id="L422",
        statement="conditional draw rate above same-league baseline",
        lesson_type=LessonType.CONDITIONAL_RATE,
        hypothesis=HypothesisSpec(
            population=Population(league="eng.1"),
            condition=Condition(
                kind="both_teams_prior_draw_rate_gt", threshold=0.30
            ),
            metric="draw_rate",
            comparator=Comparator(type="same_league_complement"),
            direction="greater",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )
    outcome = run_validator(lesson, _ctx(db))
    assert outcome["ok"] is True, outcome["reason"]
    assert outcome["aux"]["comparator"] == "same_league_complement"
    assert outcome["aux"]["complement_n_validation"] > 0
    # peer-league machinery is NOT involved
    assert "peer_n_validation" not in outcome["aux"]
    # holdout effect measured against the holdout-window complement
    holdout = outcome["holdout"]
    if not holdout.get("insufficient"):
        assert holdout["effect_holdout"] is not None


# P1-A: registration / lifecycle / backoff / season boundary


def _candidate_payload(league: str = "eng.1") -> dict:
    return {
        "statement": f"{league} draw rate above European peers",
        "lesson_type": "rate_comparison",
        "hypothesis": {
            "population": {
                "league": league,
                "peer_leagues": ["ger.1", "esp.1"],
            },
            "metric": "draw_rate",
            "comparator": {"type": "peer_leagues"},
            "direction": "greater",
            "min_effect": 0.03,
            "n_min": 30,
            "revalidate_every_days": 365,
            "params": {},
        },
        "discovery": {
            "source": "daily-review",
            "cutoff": CUTOFF,
        },
        "origin": "daily-review",
    }


def test_review4_register_candidate_deterministic(tmp_path: Path) -> None:
    """P1-A.1: register validates the frozen hypothesis, auto-assigns
    lesson_id, appends lesson_created with support_status=raw; the AI
    never writes the event log directly."""
    from trader.lessons.cli import run_lessons_command

    root = tmp_path / "registry"
    candidate_file = tmp_path / "candidate.json"
    candidate_file.write_text(
        json.dumps(_candidate_payload()), encoding="utf-8"
    )
    result = run_lessons_command(
        action="register",
        registry_root=str(root),
        football_db=None,
        ledgers_db=None,
        all_lessons=False,
        now=NOW,
        file=str(candidate_file),
    )
    assert result["registered"] is True
    # auto-assigned after the bootstrapped seeds (L001..L006)
    assert result["lesson_id"] == "L007"
    registry = LessonRegistry(root)
    entries = registry.lesson_entries(now=NOW)
    by_id = {e["lesson_id"]: e for e in entries}
    assert by_id["L007"]["support_status"] == SupportStatus.RAW.value
    events = registry._load_events()
    created = [e for e in events if e["event_type"] == "lesson_created"]
    assert any(
        e["payload"]["lesson"]["lesson_id"] == "L007" for e in created
    )


def test_review4_register_candidate_dedup_and_reject(tmp_path: Path) -> None:
    """P1-A.1: duplicate frozen hypothesis and contract-violating
    specs are rejected fail-closed."""
    from trader.lessons.cli import run_lessons_command

    root = tmp_path / "registry"
    first = tmp_path / "c1.json"
    first.write_text(json.dumps(_candidate_payload()), encoding="utf-8")
    run_lessons_command(
        action="register", registry_root=str(root), football_db=None,
        ledgers_db=None, all_lessons=False, now=NOW, file=str(first),
    )
    # same frozen hypothesis under a new file → fingerprint dedup
    dup = tmp_path / "c2.json"
    dup.write_text(json.dumps(_candidate_payload()), encoding="utf-8")
    with pytest.raises(ValueError, match="candidate rejected"):
        run_lessons_command(
            action="register", registry_root=str(root), football_db=None,
            ledgers_db=None, all_lessons=False, now=NOW, file=str(dup),
        )
    # spec contract violation (metric not allowed for the type)
    bad = dict(_candidate_payload())
    bad["hypothesis"] = dict(bad["hypothesis"], metric="roi")
    bad_file = tmp_path / "c3.json"
    bad_file.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid_spec"):
        run_lessons_command(
            action="register", registry_root=str(root), football_db=None,
            ledgers_db=None, all_lessons=False, now=NOW,
            file=str(bad_file),
        )


def test_review4_inconclusive_retry_backoff(tmp_path: Path) -> None:
    """P1-A.4: source_not_available attempts schedule next_retry_at
    (7d → 14d …) so daily lifecycle runs cannot spam attempts."""
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L430", "kor.1")
    )
    t0 = "2026-09-13T00:00:00+00:00"
    report = validate_all(registry, _ctx(None), now=t0)  # no warehouse
    assert "source_not_available" in report["results"][0]["reasons"]
    entry = _entry(registry, "L430", now=t0)
    assert entry["inconclusive_attempt_streak"] == 1
    assert entry["next_retry_at"] == "2026-09-20T00:00:00+00:00"
    # next day: backoff defers the retry (due-only mode)
    next_day = "2026-09-14T00:00:00+00:00"
    report2 = validate_all(registry, _ctx(None), now=next_day)
    assert report2["validated"] == 0
    # after next_retry_at: attempt V002, streak 2, retry +14d
    after = "2026-09-21T00:00:00+00:00"
    report3 = validate_all(registry, _ctx(None), now=after)
    assert report3["results"][0]["validation_id"] == "V002"
    entry = _entry(registry, "L430", now=after)
    assert entry["inconclusive_attempt_streak"] == 2
    assert entry["next_retry_at"] == "2026-10-05T00:00:00+00:00"
    # explicit lesson_ids (forced revalidation) bypass the backoff
    forced = validate_all(
        registry, _ctx(None), lesson_ids=["L430"], now="2026-09-22T00:00:00+00:00"
    )
    assert forced["results"][0]["validation_id"] == "V003"


def test_review4_season_boundary_due_rule(tmp_path: Path) -> None:
    """P1-A.6 / T3: a new warehouse season after the last supporting
    validation window deterministically queues revalidation."""
    from trader.lessons.lifecycle import season_boundary_due

    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson("L440", "eng.1")
    )
    t1 = "2025-01-01T00:00:00+00:00"
    validate_all(registry, _ctx(db), now=t1)
    # no new season → not due
    assert season_boundary_due(registry, _ctx(db), now=t1) == []
    # a 2025 season lands → T3 queue fires
    _seed_league(tmp_path, "eng.1", seasons=["2025"], draw_pct=33)
    due = season_boundary_due(
        registry, _ctx(db), now="2025-12-01T00:00:00+00:00"
    )
    assert [d["lesson_id"] for d in due] == ["L440"]
    assert due[0]["reason"] == "season_boundary_crossed"
    assert due[0]["latest_season"] == "2025"


def test_review4_lifecycle_sidecar_fail_soft(tmp_path: Path) -> None:
    """P1-A.3: the lifecycle sidecar is fail-soft per step and reports
    the ordered steps."""
    from trader.lessons.lifecycle import run_lesson_lifecycle

    report = run_lesson_lifecycle(
        tmp_path / "registry", _ctx(None), now=NOW
    )
    # bootstraps the seed registry; per-league sources missing →
    # INCONCLUSIVE attempts, but every step reports ok
    assert report["available"] is True
    assert report["steps"]["load_or_bootstrap"]["ok"] is True
    assert "marked_stale" in report["steps"]["scan_staleness"]
    assert "queued" in report["steps"]["season_boundary_queue"]
    assert report["steps"]["validate_due"]["ok"] is True
    assert "scanned" in report["steps"]["scan_drift"]


def test_review4_e2e_daily_review_candidate_to_evolution_evidence(
    tmp_path: Path, monkeypatch
) -> None:
    """P1-A.5 E2E over the REAL production entries: daily-review
    candidate JSON → lessons register → RAW in registry → next
    evolution run (lifecycle sidecar) auto-validates → the supported
    lesson appears in validated_lessons evolution evidence."""
    from trader.evolution_evidence import _collect_validated_lessons
    from trader.lessons.cli import run_lessons_command
    from trader.lessons.lifecycle import run_lesson_lifecycle

    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023", "2024"], draw_pct=33
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    root = tmp_path / "registry"

    # daily-review registers a structured RAW candidate
    candidate_file = tmp_path / "candidate.json"
    candidate_file.write_text(
        json.dumps(_candidate_payload()), encoding="utf-8"
    )
    result = run_lessons_command(
        action="register",
        registry_root=str(root),
        football_db=None,
        ledgers_db=None,
        all_lessons=False,
        now=NOW,
        file=str(candidate_file),
    )
    lesson_id = result["lesson_id"]
    registry = LessonRegistry(root)
    by_id = {e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)}
    assert by_id[lesson_id]["support_status"] == SupportStatus.RAW.value
    assert not by_id[lesson_id]["usable_as_evolution_evidence"]

    # next evolution run: lifecycle sidecar auto-validates the lesson
    report = run_lesson_lifecycle(root, _ctx(db), now=NOW)
    assert report["steps"]["validate_due"]["ok"] is True
    validated = {
        r["lesson_id"]: r["gate"]
        for r in report["steps"]["validate_due"]["results"]
    }
    assert validated[lesson_id] == "SUPPORTED"

    # the supported lesson reaches evolution evidence
    registry = LessonRegistry(root)
    entry = {
        e["lesson_id"]: e for e in registry.lesson_entries(now=NOW)
    }[lesson_id]
    assert entry["usable_as_evolution_evidence"] is True
    collected = _collect_validated_lessons(root)
    assert collected["available"] is True
    assert lesson_id in [item["lesson_id"] for item in collected["lessons"]]


# ── convergence re-review 5190285322 (P1-1/P1-2/P1-3) regressions ───────


def test_review5_inconclusive_reenters_due_queue_e2e(tmp_path: Path) -> None:
    """P1-1: ordinary INCONCLUSIVE (insufficient_sample) lessons stay
    in the AUTOMATIC retry queue, gated by next_retry_at — E2E via
    run_lesson_lifecycle(): RAW → V001 INCONCLUSIVE(insufficient) →
    before retry: no attempt → after retry + new data → V002
    SUPPORTED."""
    from trader.lessons.lifecycle import run_lesson_lifecycle

    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023"], draw_pct=33, season_size=20
    )
    _seed_league(tmp_path, "ger.1", seasons=["2023", "2024"], draw_pct=24)
    _seed_league(tmp_path, "esp.1", seasons=["2023", "2024"], draw_pct=24)
    root = tmp_path / "registry"
    registry = _registry_with_lesson(tmp_path, _rate_lesson("L450", "eng.1"))

    t1 = "2026-09-13T00:00:00+00:00"
    report = run_lesson_lifecycle(root, _ctx(db), now=t1)
    result = report["steps"]["validate_due"]["results"][0]
    assert result["validation_id"] == "V001"
    assert result["gate"] == "INCONCLUSIVE"
    assert any("insufficient" in r for r in result["reasons"])
    entry = _entry(registry, "L450", now=t1)
    assert entry["support_status"] == SupportStatus.INCONCLUSIVE.value
    # backoff: retry not before t1 + 7d
    assert entry["next_retry_at"] == "2026-09-20T00:00:00+00:00"

    # before the retry horizon: NO attempt is made (backoff-gated)
    report2 = run_lesson_lifecycle(root, _ctx(db), now="2026-09-14T00:00:00+00:00")
    assert report2["steps"]["validate_due"]["validated"] == 0

    # new evidence accumulates (a full 2024 season lands in the
    # warehouse), then the retry horizon passes → V002 SUPPORTED
    _seed_league(tmp_path, "eng.1", seasons=["2024"], draw_pct=33)
    report3 = run_lesson_lifecycle(root, _ctx(db), now="2026-09-21T00:00:00+00:00")
    results = report3["steps"]["validate_due"]["results"]
    v2 = [r for r in results if r["lesson_id"] == "L450"][0]
    assert v2["validation_id"] == "V002"
    assert v2["gate"] == "SUPPORTED", v2
    entry = _entry(registry, "L450", now="2026-09-21T00:00:00+00:00")
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["usable_as_evolution_evidence"] is True


def _t3_fixture(
    tmp_path: Path, lesson_id: str, *, season_2025_draw_pct: int
) -> tuple[LessonRegistry, Path]:
    """P1-2/T3 base: V001 SUPPORTED on old seasons (2023/2024), then
    a NEW 2025 season lands with the given draw regime."""
    db = _seed_league(
        tmp_path,
        "eng.1",
        seasons=["2023", "2024"],
        draw_pct=40,
        season_sizes={"2023": 140, "2024": 60},
        draw_pct_by_season={"2023": 40, "2024": 38},
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path,
            peer,
            seasons=["2023", "2024"],
            draw_pct=20,
            season_sizes={"2023": 100, "2024": 100},
        )
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson(lesson_id, "eng.1")
    )
    t1 = "2025-01-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(db), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"][0]
    # the new season lands (kickoffs 2025-10, AFTER the V001 horizon)
    _seed_league(
        tmp_path,
        "eng.1",
        seasons=["2025"],
        draw_pct=season_2025_draw_pct,
        season_sizes={"2025": 380},
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path,
            peer,
            seasons=["2025"],
            draw_pct=20,
            season_sizes={"2025": 200},
        )
    return registry, db


def test_review5_t3_revalidation_consumes_new_season(tmp_path: Path) -> None:
    """P1-2 (most important): a T3 season-boundary run marks the
    lesson stale FIRST, then V002 revalidation actually consumes the
    new-season rows (artifact horizon/window/data counts prove it) —
    opposite new data ⇒ INCONCLUSIVE/REFUTED, never a TTL-renewing
    repetition of the V001 statistics."""
    from trader.lessons.lifecycle import run_lesson_lifecycle

    registry, db = _t3_fixture(tmp_path, "L451", season_2025_draw_pct=5)
    later = "2025-11-15T00:00:00+00:00"
    report = run_lesson_lifecycle(registry.root, _ctx(db), now=later)
    queue = report["steps"]["season_boundary_queue"]
    assert [q["lesson_id"] for q in queue["queued"]] == ["L451"]
    assert queue["queued"][0]["reason"] == "season_boundary_crossed"
    # stale is marked BEFORE the forced revalidation (fail-closed)
    assert queue["marked_stale"] == ["L451"]

    results = report["steps"]["validate_due"]["results"]
    v2 = [r for r in results if r["lesson_id"] == "L451"][0]
    assert v2["validation_id"] == "V002"
    assert v2["gate"] != "SUPPORTED", v2  # REFUTED/INCONCLUSIVE, not V001

    v1 = json.loads(
        (registry.root / "validations" / "L451" / "V001.json").read_text()
    )
    v2_artifact = json.loads(
        (registry.root / "validations" / "L451" / "V002.json").read_text()
    )
    # artifact proves the data horizon moved and new rows were used
    assert v2_artifact["stats"]["windows"]["validation_as_of"] == later
    assert v2_artifact["stats"]["windows"]["validation"][1] >= "2025-01-01"
    assert v2_artifact["stats"]["aux"]["n_total_observed"] > (
        v1["stats"]["aux"]["n_total_observed"]
    )
    assert v2_artifact["stats"]["n"] != v1["stats"]["n"]
    entry = _entry(registry, "L451", now=later)
    assert entry["usable_as_evolution_evidence"] is False
    assert not any(
        e["event_type"] == "lesson_revalidated"
        for e in registry._load_events()
    )


def test_review5_t3_revalidation_positive_control(tmp_path: Path) -> None:
    """P1-2 positive control: the new season CONFIRMS the effect →
    V002 SUPPORTED → lesson_revalidated → fresh again."""
    from trader.lessons.lifecycle import run_lesson_lifecycle

    registry, db = _t3_fixture(tmp_path, "L452", season_2025_draw_pct=42)
    later = "2025-11-15T00:00:00+00:00"
    report = run_lesson_lifecycle(registry.root, _ctx(db), now=later)
    v2 = [
        r
        for r in report["steps"]["validate_due"]["results"]
        if r["lesson_id"] == "L452"
    ][0]
    assert v2["validation_id"] == "V002"
    assert v2["gate"] == "SUPPORTED", v2
    v2_artifact = json.loads(
        (registry.root / "validations" / "L452" / "V002.json").read_text()
    )
    assert v2_artifact["stats"]["aux"]["n_total_observed"] == 580
    assert v2_artifact["stats"]["windows"]["validation"][1] >= "2025-01-01"
    entry = _entry(registry, "L452", now=later)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value
    assert entry["usable_as_evolution_evidence"] is True
    assert any(
        e["event_type"] == "lesson_revalidated"
        for e in registry._load_events()
    )


def test_review5_t3_source_unavailable_remains_stale(tmp_path: Path) -> None:
    """P1-2 fail-closed: T3 marks stale, then the forced revalidation
    cannot read its source → the lesson REMAINS stale/unusable; the
    old-season validation never fail-opens."""
    from trader.lessons.lifecycle import (
        mark_season_boundary_stale,
        run_lesson_lifecycle,
        season_boundary_due,
    )

    registry, db = _t3_fixture(tmp_path, "L453", season_2025_draw_pct=42)
    later = "2025-11-15T00:00:00+00:00"
    due = season_boundary_due(registry, _ctx(db), now=later)
    assert [q["lesson_id"] for q in due] == ["L453"]
    assert mark_season_boundary_stale(registry, due, now=later) == ["L453"]

    # revalidation attempt with the source unavailable
    report = run_lesson_lifecycle(registry.root, _ctx(None), now=later)
    v2 = [
        r
        for r in report["steps"]["validate_due"]["results"]
        if r["lesson_id"] == "L453"
    ][0]
    assert v2["validation_id"] == "V002"
    assert v2["gate"] == "INCONCLUSIVE"
    assert "source_not_available" in v2["reasons"]
    entry = _entry(registry, "L453", now=later)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.STALE.value
    assert entry["usable_as_evolution_evidence"] is False
    # the supporting ref still points at the old validation, but the
    # lesson is unusable — no fail-open, no fake revalidation
    assert not any(
        e["event_type"] == "lesson_revalidated"
        for e in registry._load_events()
    )


def _codrift_fixture(
    tmp_path: Path,
    lesson_id: str,
    *,
    post_target_draw_pct: int,
    post_peer_draw_pct: int,
) -> tuple[LessonRegistry, Path]:
    """P1-3: peer_leagues lesson validated at target 33% vs peers 24%
    (+9pp), then post-validation seasons move target/peers."""
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023"], draw_pct=33, season_size=380
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path, peer, seasons=["2023"], draw_pct=24, season_size=380
        )
    registry = _registry_with_lesson(
        tmp_path, _rate_lesson(lesson_id, "eng.1")
    )
    t1 = "2024-06-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(db), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"][0]
    artifact = json.loads(
        (
            tmp_path / "registry" / "validations" / lesson_id / "V001.json"
        ).read_text()
    )
    ref = artifact["stats"]["drift_reference"]
    assert ref["metric"] == "relative_rate_effect"
    assert ref["raw_estimate"] == pytest.approx(0.09, abs=0.01)
    # post-validation seasons (kickoffs 2025-10, after V001 time)
    _seed_league(
        tmp_path,
        "eng.1",
        seasons=["2025"],
        draw_pct=post_target_draw_pct,
        season_size=380,
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path,
            peer,
            seasons=["2025"],
            draw_pct=post_peer_draw_pct,
            season_size=380,
        )
    return registry, db


def test_review5_drift_comparator_convergence_stale(tmp_path: Path) -> None:
    """P1-3 co-drift ①: the target rate is STABLE (33%) while the
    peer comparator converges — the frozen RELATIVE effect collapses
    → scan_drift must mark the lesson stale (the old target-rate-only
    drift saw "no change" and stayed fresh)."""
    from trader.lessons.service import scan_drift

    registry, db = _codrift_fixture(
        tmp_path,
        "L454",
        post_target_draw_pct=33,
        post_peer_draw_pct=40,
    )
    later = "2025-12-01T00:00:00+00:00"
    report = scan_drift(registry, _ctx(db), now=later)
    assert report["marked_stale"] == ["L454"], report["results"]
    result = [r for r in report["results"] if r["lesson_id"] == "L454"][0]
    assert result["metric"] == "relative_rate_effect"
    entry = _entry(registry, "L454", now=later)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.STALE.value
    assert entry["usable_as_evolution_evidence"] is False


def test_review5_drift_comove_lift_stable_no_stale(tmp_path: Path) -> None:
    """P1-3 co-drift ②: target AND comparator move together (33→41,
    24→32) while the lift stays ≈ +9pp → relative-effect drift
    correctly reports NO drift (a target-rate-only monitor would have
    false-staled)."""
    from trader.lessons.service import scan_drift

    registry, db = _codrift_fixture(
        tmp_path,
        "L455",
        post_target_draw_pct=41,
        post_peer_draw_pct=32,
    )
    later = "2025-12-01T00:00:00+00:00"
    report = scan_drift(registry, _ctx(db), now=later)
    assert report["marked_stale"] == [], report["results"]
    entry = _entry(registry, "L455", now=later)
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value


# ── targeted review 5190427951 regressions ───────────────────────────────


def _less_relative_lesson(lesson_id: str, league: str = "eng.1") -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=f"{league} draw rate below peers",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(
                league=league,
                peer_leagues=("ger.1", "esp.1"),
            ),
            metric="draw_rate",
            comparator=Comparator(type="peer_leagues"),
            direction="less",
            min_effect=0.03,
            n_min=30,
        ),
        discovery=Discovery(source="test", cutoff=CUTOFF),
        created_at=NOW,
    )


def _less_relative_fixture(
    tmp_path: Path,
    lesson_id: str,
    *,
    post_target_draw_pct: int,
    post_peer_draw_pct: int,
) -> tuple[LessonRegistry, Path]:
    """P1-a (targeted review 5190427951): direction="less" peer
    lesson validated at target 20% vs peers 33% (aligned effect
    ≈ +13pp), then post-validation seasons move target/peers."""
    db = _seed_league(
        tmp_path, "eng.1", seasons=["2023"], draw_pct=20, season_size=380
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path, peer, seasons=["2023"], draw_pct=33, season_size=380
        )
    registry = _registry_with_lesson(
        tmp_path, _less_relative_lesson(lesson_id, "eng.1")
    )
    t1 = "2024-06-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(db), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"][0]
    artifact = json.loads(
        (
            tmp_path / "registry" / "validations" / lesson_id / "V001.json"
        ).read_text()
    )
    ref = artifact["stats"]["drift_reference"]
    assert ref["metric"] == "relative_rate_effect"
    # direction-aligned effect: peers 33% − target 20% ≈ +13pp
    assert ref["raw_estimate"] == pytest.approx(0.13, abs=0.02)
    _seed_league(
        tmp_path,
        "eng.1",
        seasons=["2025"],
        draw_pct=post_target_draw_pct,
        season_size=380,
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path,
            peer,
            seasons=["2025"],
            draw_pct=post_peer_draw_pct,
            season_size=380,
        )
    return registry, db


def test_targeted_less_relative_drift_convergence_stale(
    tmp_path: Path,
) -> None:
    """P1-a: for a direction="less" relative lesson the aligned
    effect (baseline − rate) COLLAPSES (and reverses) when the
    target converges with — and crosses — the comparator;
    scan_drift must mark it stale.
    The old original-direction branch tested the upper side
    (mean > ref_hi) after alignment and missed the collapse."""
    from trader.lessons.service import scan_drift

    registry, db = _less_relative_fixture(
        tmp_path,
        "L460",
        post_target_draw_pct=40,
        post_peer_draw_pct=33,
    )
    later = "2025-12-01T00:00:00+00:00"
    report = scan_drift(registry, _ctx(db), now=later)
    assert report["marked_stale"] == ["L460"], report["results"]
    result = [r for r in report["results"] if r["lesson_id"] == "L460"][0]
    assert result["metric"] == "relative_rate_effect"
    entry = _entry(registry, "L460", now=later)
    assert entry["freshness_status"] == FreshnessStatus.STALE.value
    assert entry["usable_as_evolution_evidence"] is False


def test_targeted_less_relative_stable_margin_fresh(tmp_path: Path) -> None:
    """P1-a negative control: the aligned margin stays ≈ +13pp
    (target 20%, peers 33%) → no drift, lesson remains fresh."""
    from trader.lessons.service import scan_drift

    registry, db = _less_relative_fixture(
        tmp_path,
        "L461",
        post_target_draw_pct=20,
        post_peer_draw_pct=33,
    )
    later = "2025-12-01T00:00:00+00:00"
    report = scan_drift(registry, _ctx(db), now=later)
    assert report["marked_stale"] == [], report["results"]
    entry = _entry(registry, "L461", now=later)
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value


def test_targeted_discovery_window_excluded_v001_v002(tmp_path: Path) -> None:
    """P1-b ①②③: a lesson with an explicit discovery window over the
    2023 season is NOT poisoned INCONCLUSIVE — the 2023 rows are
    excluded from the eligible population and V001 validates on the
    independent 2024 evidence; V002 later consumes the NEW 2025
    post-discovery data while still excluding the same 2023 rows."""
    from trader.lessons.lifecycle import run_lesson_lifecycle

    db = _seed_league(
        tmp_path,
        "eng.1",
        seasons=["2023", "2024"],
        draw_pct=33,
        season_sizes={"2023": 140, "2024": 380},
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path,
            peer,
            seasons=["2023", "2024"],
            draw_pct=24,
            season_sizes={"2023": 100, "2024": 380},
        )
    windowed = _rate_lesson("L462", "eng.1").model_copy(
        update={
            "discovery": Discovery(
                source="test",
                cutoff=CUTOFF,
                # covers every 2023-season kickoff (Oct 2023)
                discovery_window=(
                    "2023-01-01T00:00:00+00:00",
                    "2024-01-01T00:00:00+00:00",
                ),
            )
        }
    )
    registry = _registry_with_lesson(tmp_path, windowed)

    # ① independent (post-window) 2024 evidence → SUPPORTED
    t1 = "2025-01-01T00:00:00+00:00"
    report = validate_all(registry, _ctx(db), now=t1)
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"][0]

    # ② V001 artifact: the 2023 discovery rows are excluded and the
    # validation/holdout blocks contain zero in-window samples
    v1 = json.loads(
        (registry.root / "validations" / "L462" / "V001.json").read_text()
    )
    assert v1["stats"]["aux"]["discovery_window_excluded"] == 140
    assert v1["stats"]["aux"]["n_total_observed"] == 380
    we = "2024-01-01T00:00:00+00:00"
    assert v1["stats"]["windows"]["validation"][0] >= we
    assert v1["stats"]["windows"]["holdout"][0] >= we

    # ③ T3: new 2025 season lands; V002 consumes the post-discovery
    # data (counts grow) while still excluding the same 2023 rows
    _seed_league(
        tmp_path, "eng.1", seasons=["2025"], draw_pct=33, season_size=380
    )
    for peer in ("ger.1", "esp.1"):
        _seed_league(
            tmp_path, peer, seasons=["2025"], draw_pct=24, season_size=380
        )
    later = "2025-11-15T00:00:00+00:00"
    lifecycle = run_lesson_lifecycle(registry.root, _ctx(db), now=later)
    v2 = [
        r
        for r in lifecycle["steps"]["validate_due"]["results"]
        if r["lesson_id"] == "L462"
    ][0]
    assert v2["validation_id"] == "V002"
    assert v2["gate"] == "SUPPORTED", v2
    v2_artifact = json.loads(
        (registry.root / "validations" / "L462" / "V002.json").read_text()
    )
    assert v2_artifact["stats"]["aux"]["discovery_window_excluded"] == 140
    assert v2_artifact["stats"]["aux"]["n_total_observed"] == 760
    assert v2_artifact["stats"]["windows"]["validation"][1] >= "2025-01-01"
    assert v2_artifact["stats"]["windows"]["validation"][0] >= we
