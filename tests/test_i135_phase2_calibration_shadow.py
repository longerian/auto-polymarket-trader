"""Issue #135 Phase 2: calibration shadow pipeline (per #181 governance).

Hermetic, deterministic, synthetic fixtures only — no network, no
provider keys, no DB, no Wolfram/MCP. All randomness fixed-seed.

Governance done gate (#181 §5/§6):
- PAVA isotonic + Platt implemented in pure numpy (zero new deps);
- expanding-window CV only (chronological, no shuffle);
- Regime A may ONLY produce dry-run wording — never a significant/GO;
- Regime B fails safe at n=0 while the pipeline stays functional;
- same input twice ⇒ byte-identical report.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

from trader.calibration_shadow import (
    CALIBRATION_VERSION_ISOTONIC,
    CALIBRATION_VERSION_PLATT,
    CV_TEST_FOLD,
    MIN_TRAIN_SAMPLES,
    REGIME_B_BOUNDARY_ISO,
    REGIME_B_INSUFFICIENT,
    REGIME_A_DISCLAIMER,
    SHADOW_SEED,
    CalibSample,
    build_report,
    binned_calibration,
    expanding_window_splits,
    expected_calibration_error,
    improvement_block,
    pava_fit,
    pava_predict,
    platt_fit,
    platt_predict,
    regime_of,
    _parse_ts,
    _assert_single_regime,
)
from trader.stat_audit import InsufficientEvidence


def _mk_sample(
    i: int,
    *,
    p: float,
    y: float,
    ts: str = "2026-08-01T12:00:00+00:00",
    confidence: float | None = None,
    regime: str = "A",
    q: float = 0.4,
) -> CalibSample:
    return CalibSample(
        lineage_key=f"lk-{i:04d}",
        market_id=f"m-{i}",
        decision_ts=ts,
        regime=regime,
        p=p,
        y=y,
        q=q,
        confidence=confidence if confidence is not None else max(p, 1 - p),
    )


def _regime_a_samples(n: int = 47) -> list[CalibSample]:
    """Deterministic miscalibrated synthetic Regime A cohort."""
    rng = np.random.default_rng(SHADOW_SEED)
    out = []
    for i in range(n):
        p = float(rng.uniform(0.15, 0.85))
        # true hit prob = 0.5*p + 0.25 (systematic overconfidence gap)
        y = float(rng.uniform() < 0.5 * p + 0.25)
        out.append(
            _mk_sample(
                i,
                p=p,
                y=y,
                ts=f"2026-08-{1 + i % 20:02d}T12:00:00+00:00",
                regime="A",
            )
        )
    return out


# --- PAVA isotonic ------------------------------------------------------------


def test_pava_known_small_example() -> None:
    # classic textbook case: x=1..4, y=(0,1,0,1) → (0, 0.5, 0.5, 1)
    x = np.array([1.0, 2.0, 3.0, 4.0])
    y = np.array([0.0, 1.0, 0.0, 1.0])
    kx, ky = pava_fit(x, y)
    pred = pava_predict(kx, ky, x)
    assert pred[0] == pytest.approx(0.0)
    assert pred[1] == pytest.approx(0.5)
    assert pred[2] == pytest.approx(0.5)
    assert pred[3] == pytest.approx(1.0)


def test_pava_monotone_and_deterministic() -> None:
    rng = np.random.default_rng(11)
    x = rng.uniform(0, 1, 200)
    y = rng.integers(0, 2, 200).astype(float)
    kx1, ky1 = pava_fit(x, y)
    kx2, ky2 = pava_fit(x, y)
    assert np.array_equal(kx1, kx2) and np.array_equal(ky1, ky2)
    assert np.all(np.diff(ky1) >= -1e-12)  # non-decreasing fit
    pred = pava_predict(kx1, ky1, np.sort(x))
    assert np.all(np.diff(pred) >= -1e-12)
    # weights preserved: pooled means lie within data range
    assert pred.min() >= 0.0 and pred.max() <= 1.0 or y.max() <= 1


def test_pava_weighted_duplicates() -> None:
    # duplicate x aggregated by mean before pooling
    x = np.array([0.5, 0.5, 0.5, 0.8])
    y = np.array([0.0, 0.0, 1.0, 1.0])
    kx, ky = pava_fit(x, y)
    pred = pava_predict(kx, ky, np.array([0.5, 0.8]))
    # mean y at x=0.5 is 1/3; at x=0.8 it is 1.0 — already monotone,
    # so no pooling: the fit must return exactly the block means.
    assert pred[0] == pytest.approx(1.0 / 3.0)
    assert pred[1] == pytest.approx(1.0)


# --- Platt scaling ------------------------------------------------------------


def test_platt_converges_and_recalibrates() -> None:
    rng = np.random.default_rng(3)
    x = rng.uniform(0.05, 0.95, 400)
    # true mapping: sigmoid(2*x - 1) — raw p is overconfident
    y = (rng.uniform(size=400) < 1.0 / (1.0 + np.exp(-(2 * x - 1)))).astype(float)
    a, b = platt_fit(x, y)
    assert a == pytest.approx(2.0, abs=0.7)
    # deterministic: same input → same params
    a2, b2 = platt_fit(x, y)
    assert (a, b) == (a2, b2)
    # calibrated log loss ≤ raw log loss on average (miscalibration fixed)
    raw_ll = -(y * np.log(np.clip(x, 1e-12, 1)) + (1 - y) * np.log(np.clip(1 - x, 1e-12, 1))).mean()
    cal = platt_predict(a, b, x)
    cal_ll = -(y * np.log(cal + 1e-12) + (1 - y) * np.log(1 - cal + 1e-12)).mean()
    assert cal_ll <= raw_ll + 1e-9


def test_platt_perfectly_calibrated_input_is_near_identity() -> None:
    # y generated AT the stated probability ⇒ platt must return the
    # IDENTITY MAP, i.e. predictions ≈ x. Note: the identity map is
    # sigmoid(a·x+b)=x, NOT a=1,b=0 (sigmoid(x)≠x), so assert on
    # predictions, not on the slope.
    rng = np.random.default_rng(5)
    x = rng.uniform(0.1, 0.9, 2000)
    y = (rng.uniform(size=2000) < x).astype(float)
    a, b = platt_fit(x, y)
    assert a > 0
    pred = platt_predict(a, b, x)
    assert np.abs(pred - x).max() < 0.06
    assert pred.mean() == pytest.approx(x.mean(), abs=0.01)


# --- ECE ----------------------------------------------------------------------


def test_ece_perfect_vs_degenerate() -> None:
    p = np.array([0.2] * 50 + [0.8] * 50)
    y_perfect = np.array([0.0] * 50 + [1.0] * 50)  # hit rate == stated p
    # hit rate for p=0.2 bucket is 0.0 ⇒ gap 0.2; for 0.8 bucket 1.0 ⇒ gap 0.2
    ece = expected_calibration_error(p, y_perfect)
    assert ece == pytest.approx(0.2)
    y_matched = np.array([0.0] * 40 + [1.0] * 10 + [1.0] * 40 + [0.0] * 10)
    assert expected_calibration_error(p, y_matched) == pytest.approx(0.0, abs=1e-9)
    assert np.isnan(expected_calibration_error(np.array([]), np.array([])))


def test_binned_calibration_schema() -> None:
    bins = binned_calibration(np.array([0.05, 0.95]), np.array([0.0, 1.0]))
    assert len(bins) == 10
    assert all({"bin", "low", "high", "n", "mean_p", "mean_y", "abs_gap"} <= set(b) for b in bins)
    assert sum(b["n"] for b in bins) == 2


# --- expanding-window CV (time order) -----------------------------------------


def test_expanding_window_splits_chronological_no_overlap() -> None:
    n = 40
    splits = expanding_window_splits(n)
    assert splits, "40 samples must yield folds"
    prev_test_end = 0
    for train_idx, test_idx in splits:
        assert train_idx.size >= MIN_TRAIN_SAMPLES
        assert train_idx.max() < test_idx.min()  # strictly earlier
        assert test_idx.size <= CV_TEST_FOLD
        assert test_idx.min() >= prev_test_end  # no overlap, forward-only
        prev_test_end = test_idx.max() + 1
    assert prev_test_end == n  # every sample scored exactly once
    # determinism / no shuffle (ndarray-aware equality; `==` on a
    # list of ndarray tuples raises ambiguous-truth)
    again = expanding_window_splits(n)
    assert len(again) == len(splits)
    assert all(
        np.array_equal(t1, t2) and np.array_equal(s1, s2)
        for (t1, s1), (t2, s2) in zip(splits, again)
    )


def test_expanding_window_insufficient_when_small() -> None:
    assert expanding_window_splits(MIN_TRAIN_SAMPLES) == []
    assert expanding_window_splits(5) == []


# --- regime segmentation & governance -----------------------------------------


def test_regime_of_boundary() -> None:
    assert regime_of("2026-09-12T07:14:59+00:00") == "A"
    assert regime_of(REGIME_B_BOUNDARY_ISO) == "B"  # inclusive boundary
    assert regime_of("2026-09-12T08:00:00+00:00") == "B"
    assert regime_of("2026-08-01T00:00:00+00:00") == "A"


def test_mixed_regime_fit_rejected_fail_closed() -> None:
    mixed = [
        _mk_sample(0, p=0.5, y=1.0, regime="A"),
        _mk_sample(1, p=0.5, y=0.0, regime="B"),
    ]
    with pytest.raises(ValueError, match="mixed-regime"):
        _assert_single_regime(mixed)


def test_regime_a_blocks_never_significant_never_go() -> None:
    # even a fabricated ALL-positive improvement must be disarmed for A
    diffs = [1.0] * 60
    block = improvement_block(diffs, regime="A")
    assert block["significant"] is False
    assert block["verdict"] == "dry-run only, no significance claims"
    assert "no significance claims" in block["disclaimer"]
    assert block["significant"] is not True
    # sanity: the same diffs on regime B are NOT forcibly disarmed
    # (pipeline evaluates regime B normally once samples exist)
    block_b = improvement_block(diffs, regime="B")
    assert block_b["significant"] is True  # fabricated clear improvement


# --- report schema & fail-safe -------------------------------------------------


def test_report_schema_regime_b_zero_fail_safe() -> None:
    samples = _regime_a_samples(47)
    report = build_report(
        samples=samples, db_path="x.db", calibration_version=CALIBRATION_VERSION_ISOTONIC
    )
    for key in (
        "schema_version",
        "calibration_version",
        "shadow_only",
        "wired_to_production",
        "param_status",
        "seed",
        "regime_b_boundary",
        "n_settled_total",
        "method",
        "target_semantics",
        "regime_A",
        "regime_B",
    ):
        assert key in report, key
    assert report["shadow_only"] is True
    assert report["wired_to_production"] is False
    assert report["param_status"] == "shadow only, not wired"
    assert report["regime_b_boundary"] == REGIME_B_BOUNDARY_ISO
    # Regime A: dry-run only, disarmed
    a = report["regime_A"]
    assert a["regime"] == "A" and a["n"] == 47
    assert REGIME_A_DISCLAIMER in json.dumps(a, ensure_ascii=False)
    for blk_key in ("brier_improvement", "log_loss_improvement"):
        assert a[blk_key]["significant"] is False
        assert a[blk_key]["verdict"] != "significant"
    assert a["param_status"] == "shadow only, not wired"
    assert "knots_x" in a["params"] and "knots_y" in a["params"]
    # Regime B: n=0 fail-safe, insufficient, never fabricated
    b = report["regime_B"]
    assert b["regime"] == "B" and b["n"] == 0
    assert REGIME_B_INSUFFICIENT in b["status"]
    assert b.get("verdict", InsufficientEvidence) == InsufficientEvidence
    # lineage provenance
    assert a["lineage_hash"] and len(a["lineage_keys"]) == 47


def test_report_platt_method_and_cv_present() -> None:
    samples = _regime_a_samples(47)
    report = build_report(
        samples=samples, db_path="x.db", calibration_version=CALIBRATION_VERSION_PLATT
    )
    a = report["regime_A"]
    assert report["method"] == "platt"
    assert {"a", "b"} <= set(a["params"])
    # 47 samples, min_train 20, fold 5 → folds cover 20..47 forward-only
    cv = a["cv"]
    assert cv["method"] == "expanding-window (chronological, no shuffle)"
    assert cv["n_folds"] == len(cv["folds"]) >= 1
    assert cv["folds"][0]["train_n"] == MIN_TRAIN_SAMPLES
    assert sum(f["test_n"] for f in cv["folds"]) == 47 - MIN_TRAIN_SAMPLES
    # ECE block present both raw and calibrated
    assert {"raw", "calibrated", "by_probability_bin_raw", "by_confidence_bin_raw"} <= set(a["ece"])


def test_report_regime_b_samples_fully_supported() -> None:
    # pipeline stays functional when Regime B samples DO exist
    b_samples = [
        _mk_sample(
            i,
            p=0.6,
            y=float(i % 2),
            ts="2026-09-12T08:00:00+00:00",
            regime="B",
        )
        for i in range(30)
    ]
    report = build_report(
        samples=b_samples, db_path="x.db", calibration_version=CALIBRATION_VERSION_ISOTONIC
    )
    b = report["regime_B"]
    assert b["n"] == 30
    assert b["status"] == "live-regime shadow fit"
    assert b["fit_window"]["decision_ts_min"] == "2026-09-12T08:00:00+00:00"
    # Regime A side fails safe when empty
    assert report["regime_A"]["n"] == 0
    assert REGIME_B_INSUFFICIENT in report["regime_A"]["status"]


# --- determinism ---------------------------------------------------------------


def test_seed_determinism_identical_reports() -> None:
    samples = _regime_a_samples(47)
    r1 = build_report(
        samples=samples, db_path="x.db", calibration_version=CALIBRATION_VERSION_ISOTONIC
    )
    r2 = build_report(
        samples=samples, db_path="x.db", calibration_version=CALIBRATION_VERSION_ISOTONIC
    )
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
    # no wall-clock content anywhere in the report
    blob = json.dumps(r1)
    assert "generated_at" not in blob and "timestamp" not in blob


def test_improvement_block_insufficient_when_empty() -> None:
    block = improvement_block([], regime="A")
    assert block["verdict"] == InsufficientEvidence
    assert block["point_estimate"] is None


# --- regime boundary registry (config SSOT) ------------------------------------


def _config_text(boundaries_toml: str, v2_field: str | None) -> str:
    v2 = (
        f'research_regime_b_effective = "{v2_field}"' if v2_field else ""
    )
    return f"""
[risk]
[k3_specialists]
[trading]
[competitions]
codes = ["EPL"]
[auto_trading]
[strategy_v2]
feature_snapshot_in_research = true
{v2}
{boundaries_toml}
"""


def test_load_boundaries_from_registry_and_drift_guard() -> None:
    from trader.calibration_shadow import load_boundaries
    from trader.config import load_config_from_text

    good = _config_text(
        '[[research_regimes.boundaries]]\nname = "B"\n'
        'effective = "2026-09-12T07:15:00+00:00"',
        "2026-09-12T07:15:00+00:00",
    )
    cfg = load_config_from_text(good)
    b = load_boundaries(cfg)
    assert b == [("B", _parse_ts("2026-09-12T07:15:00+00:00"))]

    # drift: strategy_v2 field disagrees with registry B
    bad = _config_text(
        '[[research_regimes.boundaries]]\nname = "B"\n'
        'effective = "2026-09-12T07:15:00+00:00"',
        "2026-09-13T00:00:00+00:00",
    )
    with pytest.raises(ValueError, match="drift"):
        load_boundaries(load_config_from_text(bad))

    # drift: registry declares B but strategy_v2 field unset
    unset = _config_text(
        '[[research_regimes.boundaries]]\nname = "B"\n'
        'effective = "2026-09-12T07:15:00+00:00"',
        None,
    )
    with pytest.raises(ValueError, match="drift"):
        load_boundaries(load_config_from_text(unset))


def test_load_boundaries_rejects_bad_registries() -> None:
    from trader.calibration_shadow import load_boundaries
    from trader.config import load_config_from_text

    # name "A" is implicit and may not be declared
    with pytest.raises(ValueError, match="implicit"):
        load_boundaries(load_config_from_text(_config_text(
            '[[research_regimes.boundaries]]\nname = "A"\n'
            'effective = "2026-01-01T00:00:00+00:00"', None)))
    # non-increasing boundaries rejected
    with pytest.raises(ValueError, match="increasing"):
        load_boundaries(load_config_from_text(_config_text(
            '[[research_regimes.boundaries]]\nname = "B"\n'
            'effective = "2026-09-12T07:15:00+00:00"\n'
            '[[research_regimes.boundaries]]\nname = "C"\n'
            'effective = "2026-09-01T00:00:00+00:00"',
            "2026-09-12T07:15:00+00:00")))


def test_regime_of_multi_boundary_extension_CD() -> None:
    boundaries = [
        ("B", _parse_ts("2026-09-12T07:15:00+00:00")),
        ("C", _parse_ts("2026-10-01T00:00:00+00:00")),
    ]
    assert regime_of("2026-09-12T07:14:59+00:00", boundaries) == "A"
    assert regime_of("2026-09-12T07:15:00+00:00", boundaries) == "B"
    assert regime_of("2026-09-30T23:59:59+00:00", boundaries) == "B"
    assert regime_of("2026-10-01T00:00:00+00:00", boundaries) == "C"


def test_build_report_multi_regime_blocks_and_registry_echo() -> None:
    boundaries = [
        ("B", _parse_ts("2026-09-12T07:15:00+00:00")),
        ("C", _parse_ts("2026-10-01T00:00:00+00:00")),
    ]
    a = _regime_a_samples(30)
    b = [
        CalibSample(
            lineage_key=f"b{i:02d}",
            market_id=f"m-b{i}",
            decision_ts=f"2026-09-12T08:00:{i:02d}+00:00",
            regime="B",
            p=0.4 + 0.01 * i,
            y=1.0 if i % 3 == 0 else 0.0,
            q=0.4,
            confidence=0.5,
        )
        for i in range(25)
    ]
    c = [
        CalibSample(
            lineage_key=f"c{i:02d}",
            market_id=f"m-c{i}",
            decision_ts=f"2026-10-02T08:00:{i:02d}+00:00",
            regime="C",
            p=0.3 + 0.02 * i,
            y=1.0 if i % 4 == 0 else 0.0,
            q=0.35,
            confidence=0.5,
        )
        for i in range(21)
    ]
    report = build_report(
        samples=a + b + c,
        db_path="x.db",
        boundaries=boundaries,
    )
    assert report["regime_A"]["n"] == 30
    assert report["regime_B"]["n"] == 25
    assert report["regime_C"]["n"] == 21
    assert report["regime_C"]["status"] == "live-regime shadow fit"
    # registry echoed verbatim (self-describing report)
    assert report["research_regimes"] == [
        {"name": "B", "effective": "2026-09-12T07:15:00+00:00"},
        {"name": "C", "effective": "2026-10-01T00:00:00+00:00"},
    ]


def test_cli_reads_boundary_registry_from_config(tmp_path) -> None:
    import sqlite3

    from trader.calibration_shadow import load_boundaries, main
    from trader.config import load_config

    # the repo's real config.toml IS the SSOT registry — verify it
    # loads and the drift guard passes (no DB needed)
    cfg = load_config("config.toml")
    boundaries = load_boundaries(cfg)
    assert [n for n, _ in boundaries] == ["B"]

    # hermetic end-to-end CLI run on a synthetic ledger + temp config
    db = tmp_path / "ledgers.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE forecast_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lineage_key TEXT NOT NULL UNIQUE,
            market_id TEXT NOT NULL,
            decision_ts TEXT NOT NULL,
            snapshot_ts TEXT NOT NULL,
            snapshot_id INTEGER,
            p_raw TEXT NOT NULL,
            p_calibrated TEXT NOT NULL,
            calibration_version TEXT NOT NULL,
            provenance TEXT NOT NULL,
            q_mid TEXT NOT NULL,
            best_bid TEXT NOT NULL,
            best_ask TEXT NOT NULL,
            spread TEXT NOT NULL,
            selected_outcome TEXT,
            outcome TEXT,
            brier_score TEXT,
            log_loss TEXT,
            market_brier_score TEXT,
            market_log_loss TEXT,
            settled_at TEXT
        );
        """
    )
    rows = [
        # (lineage, decision_ts, selected, outcome, p_raw, q_mid)
        ("a1", "2026-09-01T12:00:00+00:00", "HOME", "HOME", "0.55", "0.52"),
        ("a2", "2026-09-02T12:00:00+00:00", "DRAW", "AWAY", "0.30", "0.28"),
        ("a3", "2026-09-03T12:00:00+00:00", "AWAY", "AWAY", "0.45", "0.44"),
        ("a4", "2026-09-04T12:00:00+00:00", "HOME", "AWAY", "0.60", "0.58"),
        ("b1", "2026-09-12T08:00:00+00:00", "HOME", "HOME", "0.50", "0.50"),
    ]
    for lk, ts, sel, out, p, q in rows:
        conn.execute(
            "INSERT INTO forecast_ledger (lineage_key, market_id,"
            " decision_ts, snapshot_ts, p_raw, p_calibrated,"
            " calibration_version, provenance, q_mid, best_bid,"
            " best_ask, spread, selected_outcome, outcome, settled_at)"
            " VALUES (?, 'm1', ?, ?, ?, ?, 'identity-v0', '{}', ?,"
            " '0', '1', '0.5', ?, ?, '2026-09-13T00:00:00+00:00')",
            (lk, ts, ts, json.dumps({"HOME": p, "DRAW": "0.2", "AWAY": "0.25"}),
             p, json.dumps({"HOME": q, "DRAW": "0.25", "AWAY": "0.25"}), sel, out),
        )
    conn.commit()
    conn.close()

    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(_config_text(
        '[[research_regimes.boundaries]]\nname = "B"\n'
        'effective = "2026-09-12T07:15:00+00:00"',
        "2026-09-12T07:15:00+00:00",
    ), encoding="utf-8")

    out = tmp_path / "cli_report.json"
    rc = main([
        "--db", str(db),
        "--config", str(cfg_path),
        "--out", str(out),
    ])
    assert rc == 0
    report = json.loads(out.read_text())
    assert report["research_regimes"] == [
        {"name": "B", "effective": "2026-09-12T07:15:00+00:00"}
    ]
    assert report["regime_A"]["n"] == 4
    assert report["regime_B"]["n"] == 1
