"""Issue #231: four-gate evaluation scorecard — hermetic regression tests.

Everything here runs on tmp_path / synthetic data; the live DB is never
touched (conftest AUTO_POLYMARKET_DB_PATH isolation + read-only guards).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trader.four_gates import (
    COHORT_GATE0_FAILED,
    COHORT_GATE0_OK,
    ForecastSample,
    Gate0Record,
    MIN_SAMPLES,
    PaperRow,
    VERDICT_FAIL,
    VERDICT_INSUFFICIENT,
    VERDICT_NOT_EVALUABLE,
    VERDICT_PASS,
    VERDICT_UNINTERPRETABLE,
    CALIBRATION_TOLERANCE_PP,
    audit_feature_fields,
    brier_score,
    build_v1_archival_card,
    build_v2_scorecard,
    default_report_dir,
    default_runs_dir,
    evaluate_gate1,
    evaluate_gate2,
    evaluate_gate3,
    favorite_benchmark_pnl,
    gate0_summary,
    load_v2_forecast_samples,
    log_loss,
    paired_t_test,
    scan_gate0_evidence,
)

OUTCOMES = ("home", "draw", "away")


def _sample(
    market_id: str,
    p_raw: dict[str, float],
    q_mid: dict[str, float],
    outcome: str,
) -> ForecastSample:
    return ForecastSample(
        market_id=market_id,
        lineage_key=f"x:{market_id}",
        decision_ts="2026-09-01T00:00:00Z",
        settled_at="2026-09-02T00:00:00Z",
        p_raw=p_raw,
        p_calibrated=dict(p_raw),
        q_mid=q_mid,
        outcome=outcome,
    )


def _samples(n: int, *, perfect: bool = False, p_home: float = 0.5) -> list[ForecastSample]:
    q = {"home": 0.4, "draw": 0.3, "away": 0.3}
    out = []
    for i in range(n):
        if perfect:
            p = {"home": 1.0, "draw": 0.0, "away": 0.0}
            outcome = "home"
        else:
            p = {"home": p_home, "draw": (1 - p_home) / 2, "away": (1 - p_home) / 2}
            outcome = OUTCOMES[i % 3]
        out.append(_sample(f"m{i}", p, dict(q), outcome))
    return out


# -- metric primitives -------------------------------------------------------


def test_brier_and_logloss_math() -> None:
    p = {"home": 0.6, "draw": 0.3, "away": 0.1}
    assert brier_score(p, "home") == pytest.approx(0.16 + 0.09 + 0.01)
    assert brier_score(p, "draw") == pytest.approx(0.36 + 0.49 + 0.01)
    assert log_loss(p, "home") == pytest.approx(-__import__("math").log(0.6))


def test_paired_t_test_zero_variance_and_significance() -> None:
    zero = paired_t_test([0.0, 0.0, 0.0, 0.0])
    assert zero["p_value"] == 1.0
    perfect = paired_t_test([1.0] * 40)
    assert perfect["p_value"] == 0.0
    # betainc sanity against the t-distribution: t=2.045, nu=29 ⇒ p≈0.05
    from trader.four_gates import _betai

    nu = 29
    t = 2.045
    assert _betai(nu / 2, 0.5, nu / (nu + t * t)) == pytest.approx(0.05, abs=0.005)
    # degenerate small-n inputs never raise
    assert paired_t_test([0.5])["p_value"] is None


# -- Gate 1 ------------------------------------------------------------------


def test_gate1_insufficient_samples_below_30() -> None:
    result = evaluate_gate1(_samples(29, perfect=True))
    assert result["verdict"] == VERDICT_INSUFFICIENT
    assert result["insufficient_reason"] == "n=29 < 30"


def test_gate1_zero_samples() -> None:
    assert evaluate_gate1([])["verdict"] == VERDICT_INSUFFICIENT


def test_gate1_perfect_forecast_passes() -> None:
    result = evaluate_gate1(_samples(MIN_SAMPLES, perfect=True))
    assert result["verdict"] == VERDICT_PASS
    assert result["brier_model"] == pytest.approx(0.0)


def test_gate1_forecast_equal_to_market_fails() -> None:
    # model == market ⇒ zero diff ⇒ not significantly better ⇒ FAIL
    samples = []
    q = {"home": 0.4, "draw": 0.3, "away": 0.3}
    for i in range(MIN_SAMPLES):
        samples.append(_sample(f"m{i}", dict(q), dict(q), OUTCOMES[i % 3]))
    result = evaluate_gate1(samples)
    assert result["verdict"] == VERDICT_FAIL
    assert result["brier_model"] == pytest.approx(result["brier_market"])


def test_gate1_worse_than_market_fails() -> None:
    # invert: model puts max prob on the non-winning outcome pattern
    samples = _samples(MIN_SAMPLES)
    flipped = [
        ForecastSample(**{**s.__dict__, "p_raw": s.q_mid, "q_mid": s.p_raw})
        for s in samples
    ]
    assert evaluate_gate1(flipped)["verdict"] == VERDICT_FAIL


# -- Gate 2 ------------------------------------------------------------------


def test_gate2_excess_computation_and_threshold() -> None:
    rows = [PaperRow(f"m{i}", 0.1, 0.5) for i in range(MIN_SAMPLES)]
    hit = {f"m{i}": False for i in range(MIN_SAMPLES)}
    cost = {f"m{i}": 0.5 for i in range(MIN_SAMPLES)}
    result = evaluate_gate2(rows, hit, cost)
    assert result["n"] == MIN_SAMPLES
    assert result["strategy_roi"] == pytest.approx(0.2)
    # favorite always misses ⇒ benchmark ROI = -1 ⇒ strategy excess > 0
    assert result["favorite_benchmark_roi"] == pytest.approx(-1.0)
    # constant per-market advantage ⇒ zero-variance diffs ⇒ p = 0
    assert result["paired_roi_test"]["p_value"] == 0.0
    assert result["verdict"] == VERDICT_PASS


def test_gate2_positive_excess_without_significance_fails() -> None:
    # P2-2 regression: noisy ±~0.5 per-market diffs around a tiny +0.01
    # mean → point estimates positive but p >> 0.05 ⇒ FAIL, never PASS
    rows = [
        PaperRow(f"m{i}", 0.51 if i % 2 == 0 else -0.49, 1.0)
        for i in range(MIN_SAMPLES)
    ]
    hit = {f"m{i}": True for i in range(MIN_SAMPLES)}
    cost = {f"m{i}": 1.0 for i in range(MIN_SAMPLES)}
    result = evaluate_gate2(rows, hit, cost)
    # benchmark: hit at cost 1.0 ⇒ pnl 0 ⇒ roi 0; strategy mean roi +0.01
    assert result["strategy_roi"] == pytest.approx(0.01, abs=1e-9)
    assert result["strategy_roi"] > 0.0
    assert result["excess_roi"] > 0.0
    assert result["paired_roi_test"]["p_value"] > 0.05
    assert result["verdict"] == VERDICT_FAIL


def test_gate2_all_favorite_matches_strategy_zero_excess() -> None:
    # strategy buys the favorite at the same price and hits 50%:
    # ROI equal ⇒ excess 0 ⇒ FAIL (no outperformance)
    rows = []
    for i in range(MIN_SAMPLES):
        rows.append(
            PaperRow(f"m{i}", 0.6 if i % 2 else -0.4, 0.4)
        )
    hit = {f"m{i}": bool(i % 2) for i in range(MIN_SAMPLES)}
    cost = {f"m{i}": 0.4 for i in range(MIN_SAMPLES)}
    result = evaluate_gate2(rows, hit, cost)
    assert result["excess_roi"] == pytest.approx(0.0)
    assert result["verdict"] == VERDICT_FAIL


def test_gate2_no_match_insufficient() -> None:
    result = evaluate_gate2([PaperRow("mX", 1.0, 1.0)], {}, {})
    assert result["verdict"] == VERDICT_INSUFFICIENT


def test_favorite_benchmark_pnl_shared_implementation() -> None:
    # P3-2: single shared benchmark-pnl implementation used by Gate 2
    assert favorite_benchmark_pnl(0.4, True) == pytest.approx(0.6)
    assert favorite_benchmark_pnl(0.4, False) == pytest.approx(-0.4)
    assert favorite_benchmark_pnl(1.0, True) == pytest.approx(0.0)


# -- Gate 3 ------------------------------------------------------------------


def test_gate3_perfect_calibration_passes() -> None:
    # 20 samples in the 0.5–0.6 bin at p=0.55 with exactly 11 home wins
    # (observed 0.55, deviation 0pp); draw/away bins land low with the
    # remaining 0.45 mass split so their observed frequencies match too.
    base_q = {"home": 0.4, "draw": 0.3, "away": 0.3}
    samples = []
    for i in range(20):
        outcome = "home" if i < 11 else ("draw" if i % 2 == 0 else "away")
        samples.append(
            _sample(f"m{i}", {"home": 0.55, "draw": 0.225, "away": 0.225}, dict(base_q), outcome)
        )
    # plus 10 more samples below MIN_SAMPLES in other bins keeps n≥30
    for i in range(10):
        samples.append(
            _sample(
                f"x{i}",
                {"home": 0.2, "draw": 0.2, "away": 0.6},
                dict(base_q),
                "away" if i < 6 else "home",
            )
        )
    result = evaluate_gate3(samples)
    eligible = [b for b in result["bins"] if b["eligible"]]
    assert eligible, "expected at least one eligible calibration bin"
    for b in eligible:
        assert b["deviation_pp"] < CALIBRATION_TOLERANCE_PP, b
    assert result["verdict"] == VERDICT_PASS


def test_gate3_low_sample_insufficient() -> None:
    result = evaluate_gate3(_samples(5))
    assert result["verdict"] == VERDICT_INSUFFICIENT


def test_gate3_pair_count_cannot_substitute_for_markets() -> None:
    # P2-1 regression: 10 markets × 3 outcome pairs = 30 pairs must NOT
    # satisfy the n≥30 floor — only independent markets count
    samples = _samples(10, perfect=True)
    assert len(samples) == 10  # distinct market ids m0..m9
    result = evaluate_gate3(samples)
    assert result["n_pairs"] >= MIN_SAMPLES
    assert result["n_markets"] == 10
    assert result["verdict"] == VERDICT_INSUFFICIENT
    assert "independent markets=10 < 30" in result["insufficient_reason"]


def test_gate3_zero_samples() -> None:
    assert evaluate_gate3([])["verdict"] == VERDICT_INSUFFICIENT


def test_gate3_biased_calibration_fails() -> None:
    # every sample claims home 0.55 but home never wins
    samples = _samples(MIN_SAMPLES)
    biased = []
    for s in samples:
        p = {"home": 0.55, "draw": 0.225, "away": 0.225}
        biased.append(
            ForecastSample(
                **{
                    **s.__dict__,
                    "p_raw": p,
                    "p_calibrated": p,
                    "outcome": "away" if s.outcome != "away" else "draw",
                }
            )
        )
    result = evaluate_gate3(biased)
    assert result["n_pairs"] >= MIN_SAMPLES
    # eligible 0.5-0.6 bin: observed 0 vs predicted 0.55 ⇒ 55pp deviation
    worst = max(
        b["deviation_pp"] for b in result["bins"] if b["eligible"]
    )
    assert worst >= 50
    assert result["verdict"] == VERDICT_FAIL


# -- Gate 0 ------------------------------------------------------------------


def _write_bundle(
    root: Path,
    market_id: str,
    *,
    capture_level: str = "exact",
    build_status: str = "ok",
    feature_payload: dict | None = None,
) -> None:
    bundle = root / "replay-bundles" / f"b-{market_id}"
    inputs = bundle / "inputs"
    inputs.mkdir(parents=True, exist_ok=True)
    payload = feature_payload if feature_payload is not None else {
        "home": {"elo": {"value": 1600, "status": "fresh"}},
        "away": {"elo": {"value": 1500, "status": "stale"}},
        "weather": None,
    }
    (inputs / "football-feature-snapshot.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    manifest = {
        "bundle_id": f"b-{market_id}",
        "market_id": market_id,
        "capture_level": capture_level,
        "research_regime": "B",
        "feature_snapshot": {
            "build_status": build_status,
            "payload_path": "inputs/football-feature-snapshot.json",
        },
    }
    (bundle / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )


def test_gate0_scan_exact_bundle_ok(tmp_path: Path) -> None:
    _write_bundle(tmp_path, "m1")
    records = scan_gate0_evidence(tmp_path, tmp_path)
    assert records["m1"].gate0_ok
    assert records["m1"].research_regime == "B"


def test_gate0_scan_build_failed_and_partial(tmp_path: Path) -> None:
    _write_bundle(tmp_path, "m1", build_status="build_failed")
    _write_bundle(tmp_path, "m2", capture_level="assembled_partial")
    records = scan_gate0_evidence(tmp_path, tmp_path)
    assert not records["m1"].gate0_ok
    assert records["m1"].status == "build_failed"
    assert records["m2"].status == "capture_not_exact"


def test_gate0_scan_failure_journal(tmp_path: Path) -> None:
    journal = tmp_path / "capture" / "run1" / "failures.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps(
            {
                "market_id": "m9",
                "reason_code": "feature_snapshot_build_failed",
                "detail": "build_failed:fixture_unresolved",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    records = scan_gate0_evidence(tmp_path, tmp_path)
    assert "feature_snapshot_build_failed" in records["m9"].reason_codes
    assert not records["m9"].gate0_ok


def test_gate0_scan_no_evidence_anywhere(tmp_path: Path) -> None:
    records = scan_gate0_evidence(tmp_path, tmp_path)
    assert records == {}


def test_gate0_journal_bundle_conflict_counted(tmp_path: Path) -> None:
    # P3-1 regression: a market with BOTH an exact bundle and capture-
    # failure journal entries is surfaced as a conflict, not silent
    _write_bundle(tmp_path, "m1")
    journal = tmp_path / "capture" / "run1" / "failures.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text(
        json.dumps({"market_id": "m1", "reason_code": "late_capture"})
        + "\n",
        encoding="utf-8",
    )
    records = scan_gate0_evidence(tmp_path, tmp_path)
    assert records["m1"].gate0_ok  # bundle evidence still governs status
    assert records["m1"].journal_reason_codes == ("late_capture",)
    summary = gate0_summary(records)
    assert summary["journal_bundle_conflicts"] == 1
    # journal-only market is a lineage failure, not a conflict
    with journal.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"market_id": "m9", "reason_code": "timeout"}) + "\n")
    records = scan_gate0_evidence(tmp_path, tmp_path)
    assert gate0_summary(records)["journal_bundle_conflicts"] == 1
    assert records["m9"].status.startswith("journal:")


def test_gate0_feature_field_audit_counts(tmp_path: Path) -> None:
    _write_bundle(tmp_path, "m1")
    records = scan_gate0_evidence(tmp_path, tmp_path)
    audit = audit_feature_fields(list(records.values()))
    assert audit["snapshots_audited"] == 1
    assert audit["fields"]["home.elo"]["present"] == 1
    assert audit["fields"]["away.elo"]["present"] == 1
    assert audit["fields"]["away.elo"]["fresh"] == 0  # stale
    assert audit["fields"]["weather"]["present"] == 0
    assert audit["fields"]["home.elo"]["non_empty_rate"] == 1.0


def test_gate0_feature_audit_empty_tree_is_honest_zero() -> None:
    audit = audit_feature_fields([])
    assert audit["snapshots_audited"] == 0
    assert audit["fields"]["home.elo"]["non_empty_rate"] is None


# -- cohort isolation (the promotion semantics) --------------------------------


def test_gate0_failed_cohort_is_uninterpretable_and_never_promotes() -> None:
    samples = _samples(MIN_SAMPLES, perfect=True)
    paper = [PaperRow(s.market_id, 1.0, 0.5) for s in samples]
    # zero gate-0 evidence ⇒ everything in the failed cohort
    card = build_v2_scorecard(
        label="V2-test",
        forecast_samples=samples,
        paper_rows=paper,
        gate0_records={},
    )
    failed = card["cohorts"][COHORT_GATE0_FAILED]
    ok = card["cohorts"][COHORT_GATE0_OK]
    assert ok["sample_count"] == 0
    assert failed["sample_count"] == MIN_SAMPLES
    for gate in ("gate1", "gate2", "gate3"):
        assert failed[gate]["verdict"] == VERDICT_UNINTERPRETABLE
        assert failed[gate]["promotion_eligible"] is False
    assert card["promotion"]["promotion_ready"] is False
    assert card["promotion"]["gate0_all_passed"] is False


def test_gate0_ok_cohort_can_pass_gates() -> None:
    samples = _samples(MIN_SAMPLES, perfect=True)
    paper = [PaperRow(s.market_id, 1.0, 0.5) for s in samples]
    gate0 = {
        s.market_id: Gate0Record(status="ok", capture_level="exact",
                                 feature_build_status="ok")
        for s in samples
    }
    card = build_v2_scorecard(
        label="V2-test",
        forecast_samples=samples,
        paper_rows=paper,
        gate0_records=gate0,
    )
    assert card["cohorts"][COHORT_GATE0_OK]["sample_count"] == MIN_SAMPLES
    assert card["promotion"]["gate1"] == VERDICT_PASS
    assert card["promotion"]["gate2"] == VERDICT_PASS
    assert card["promotion"]["promotion_ready"] is True


def test_partial_gate0_splits_cohorts() -> None:
    samples = _samples(MIN_SAMPLES, perfect=True)
    paper = [PaperRow(s.market_id, 1.0, 0.5) for s in samples]
    gate0 = {
        s.market_id: (
            Gate0Record(status="ok", capture_level="exact",
                        feature_build_status="ok")
            if i < 5
            else Gate0Record(status="no_bundle_evidence")
        )
        for i, s in enumerate(samples)
    }
    card = build_v2_scorecard(
        label="V2-test",
        forecast_samples=samples,
        paper_rows=paper,
        gate0_records=gate0,
    )
    assert card["cohorts"][COHORT_GATE0_OK]["sample_count"] == 5
    assert card["cohorts"][COHORT_GATE0_FAILED]["sample_count"] == 25
    # the ok cohort is below n≥30 ⇒ INSUFFICIENT, never promoted
    assert card["cohorts"][COHORT_GATE0_OK]["gate1"]["verdict"] == VERDICT_INSUFFICIENT
    assert card["promotion"]["promotion_ready"] is False


# -- V1 archival card ----------------------------------------------------------


def test_v1_archival_card_not_evaluable() -> None:
    rows = [
        {"decision_hit": 1, "decision_return_per_share": "0.2"},
        {"decision_hit": 0, "decision_return_per_share": "-0.5"},
    ]
    card = build_v1_archival_card(label="V1", rows=rows)
    assert card["sample_count"] == 2
    assert card["hit_rate"] == 0.5
    assert card["gate1"]["verdict"] == VERDICT_NOT_EVALUABLE
    assert card["gate2"]["verdict"] == VERDICT_NOT_EVALUABLE
    assert card["gate3"]["verdict"] == VERDICT_NOT_EVALUABLE
    assert card["promotion"]["promotion_ready"] is False


def test_v1_archival_card_empty() -> None:
    card = build_v1_archival_card(label="V1", rows=[])
    assert card["sample_count"] == 0
    assert card["hit_rate"] is None


# -- end-to-end CLI on synthetic DBs -------------------------------------------


def _seed_ledgers_db(path: Path, samples: list[ForecastSample]) -> None:
    from trader.ledgers import LedgerStore

    store = LedgerStore(path)
    from datetime import datetime, timezone
    from decimal import Decimal

    ts = datetime(2026, 9, 1, tzinfo=timezone.utc)
    for s in samples:
        forecast_id = store.record_forecast(
            market_id=s.market_id,
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=1,
            lineage_key=s.lineage_key,
            p_raw={k: Decimal(str(v)) for k, v in s.p_raw.items()},
            p_calibrated={k: Decimal(str(v)) for k, v in s.p_calibrated.items()},
            calibration_version="identity-v0",
            provenance={"research_regime": s.research_regime},
            q_mid={k: Decimal(str(v)) for k, v in s.q_mid.items()},
            best_bid={k: Decimal("0.01") for k in OUTCOMES},
            best_ask={k: Decimal("0.99") for k in OUTCOMES},
            spread={k: Decimal("0.98") for k in OUTCOMES},
        )
        store.settle_forecast(
            forecast_id=forecast_id, winning_outcome=s.outcome
        )
    store.conn.close()


def test_four_gates_cli_end_to_end(tmp_path, monkeypatch) -> None:
    PROJECT_ROOT = Path(__file__).resolve().parents[1]
    schema = (PROJECT_ROOT / "trader" / "schema.sql").read_text(encoding="utf-8")
    trader_db = tmp_path / "trader.db"
    conn = sqlite3.connect(trader_db)
    conn.executescript(schema)
    conn.close()

    ledgers_db = tmp_path / "ledgers.db"
    samples = _samples(10, perfect=True)
    _seed_ledgers_db(ledgers_db, samples)

    from trader.cli import main

    report_dir = tmp_path / "four-gates"
    # defaults must resolve against the repo root, not the caller's cwd
    monkeypatch.chdir(tmp_path)
    assert default_runs_dir() == PROJECT_ROOT / "runs"
    assert default_report_dir() == PROJECT_ROOT / "data" / "four-gates"
    exit_code = main(
        [
            "four-gates",
            "--db", str(trader_db),
            "--ledgers-db", str(ledgers_db),
            "--runs-dir", str(tmp_path / "runs"),
            "--bundles-root", str(tmp_path / "bundles"),
            "--report",
            "--report-dir", str(report_dir),
        ]
    )
    assert exit_code == 0
    latest = json.loads(
        (report_dir / "scorecard-latest.json").read_text(encoding="utf-8")
    )
    v2 = next(c for c in latest if c["strategy"].startswith("V2"))
    assert v2["cohorts"][COHORT_GATE0_FAILED]["sample_count"] == 10
    assert v2["cohorts"][COHORT_GATE0_FAILED]["gate1"]["verdict"] == VERDICT_UNINTERPRETABLE
    v1 = next(c for c in latest if c["strategy"].startswith("V1"))
    assert v1["gate1"]["verdict"] == VERDICT_NOT_EVALUABLE
    assert (report_dir / "report-latest.md").read_text(encoding="utf-8").startswith(
        "# Four-Gate Evaluation Scorecard"
    )
    # P3-7: atomic writes leave no tmp leftovers
    assert list(report_dir.glob("*.tmp")) == []


def test_load_v2_forecast_samples_skips_incomplete_prob_columns(
    tmp_path, caplog
) -> None:
    # P3-6 regression: a settled row missing an H/D/A probability key
    # is skipped with a logged warning instead of silently scoring the
    # missing outcome at 0.0
    ledgers_db = tmp_path / "ledgers.db"
    _seed_ledgers_db(ledgers_db, _samples(2, perfect=True))
    conn = sqlite3.connect(ledgers_db)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT id, p_raw FROM forecast_ledger ORDER BY id"
    ).fetchone()
    broken = json.loads(row["p_raw"])
    broken.pop("away")
    conn.execute(
        "UPDATE forecast_ledger SET p_raw = ? WHERE id = ?",
        (json.dumps(broken), row["id"]),
    )
    conn.commit()
    conn.close()
    with caplog.at_level("WARNING", logger="trader.four_gates"):
        samples = load_v2_forecast_samples(ledgers_db)
    assert len(samples) == 1
    assert any("missing outcome key" in r.message for r in caplog.records)
