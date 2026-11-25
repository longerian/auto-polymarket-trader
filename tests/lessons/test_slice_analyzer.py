"""#551 PR-1: slice_analyzer 测试（纯数学手算 fixture，零 LLM）。

覆盖：
- L1 Brier 三分量分解数学正确性（手算 2 组 fixture）、校准曲线、
  混淆矩阵；
- L2 FLB 价格带、平局低估配对检验、Elo isotonic（PAVA）；
- L3 CUSUM 换点、EWMA 控制限、冻结告警触发；
- 幂等（同 fingerprint skip）、fail-open（结构缺失降级告警）、
  audit 零落盘。
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from trader.lessons.forecast_samples import TraderDbReadError
from trader.lessons.slice_analyzer import (
    SLICE_SCHEMA_ID,
    SliceAnalyzerConfig,
    SliceSample,
    analyze,
    brier_decomposition,
    calibration_curve,
    confusion_matrix,
    cusum_changepoints,
    daily_series,
    draw_underestimation,
    elo_isotonic,
    favorite_longshot_bias,
    frozen_statistics_check,
    report_fingerprint,
    spc_control_limits,
    write_report,
)


def _sample(
    market_id: str,
    *,
    probs: dict[str, float],
    outcome: str,
    league: str | None = "epl",
    resolved_day: str = "2026-01-10",
    elo_diff: float | None = None,
) -> SliceSample:
    selected = max(("home", "draw", "away"), key=lambda o: probs[o])
    brier = sum(
        (probs[o] - (1.0 if o == outcome else 0.0)) ** 2
        for o in ("home", "draw", "away")
    )
    return SliceSample(
        market_id=market_id,
        decision_ts=f"{resolved_day}T10:00:00Z",
        league=league,
        kickoff=f"{resolved_day}T12:00:00Z",
        resolved_day=resolved_day,
        probs=probs,
        outcome=outcome,
        selected=selected,
        brier=brier,
        elo_diff=elo_diff,
    )


# ---------------------------------------------------------------------------
# fixture：受控 trader.db + football warehouse
# ---------------------------------------------------------------------------


def _build_trader_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE markets (
            market_id TEXT PRIMARY KEY, event_id TEXT NOT NULL,
            league TEXT NOT NULL, title TEXT NOT NULL,
            starts_at TEXT NOT NULL, rules TEXT NOT NULL,
            rules_verified INTEGER NOT NULL, neg_risk INTEGER NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY, resolved_at TEXT NOT NULL,
            winning_outcome TEXT NOT NULL, source TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY, market_id TEXT NOT NULL,
            phase TEXT NOT NULL, created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        );
        """
    )
    rows = [
        # market_id, league, starts_at, resolved_at, outcome, probs
        ("m1", "epl", "2026-01-10T12:00:00Z", "2026-01-10T14:00:00Z",
         "home", {"home": 0.6, "draw": 0.25, "away": 0.15}),
        ("m2", "epl", "2026-01-10T12:00:00Z", "2026-01-10T14:00:00Z",
         "draw", {"home": 0.45, "draw": 0.30, "away": 0.25}),
        ("m3", "lal", "2026-01-11T12:00:00Z", "2026-01-11T14:00:00Z",
         "away", {"home": 0.20, "draw": 0.30, "away": 0.50}),
        ("m4", "lal", "2026-01-11T12:00:00Z", "2026-01-11T14:00:00Z",
         "home", {"home": 0.70, "draw": 0.20, "away": 0.10}),
    ]
    for mid, league, starts, resolved, outcome, probs in rows:
        conn.execute(
            "INSERT INTO markets VALUES (?,?,?,?,?, ?, ?, ?, ?)",
            (mid, "e" + mid, league, "t" + mid, starts, "r", 1, 0,
             json.dumps({"market_id": mid})),
        )
        conn.execute(
            "INSERT INTO market_resolutions VALUES (?,?,?,?,?)",
            (mid, resolved, outcome, "polymarket", "{}"),
        )
        assessment = {
            "researched_at": starts.replace("12:00", "10:00"),
            "forecast_probabilities": probs,
        }
        conn.execute(
            "INSERT INTO research_runs VALUES (?,?,?,?,?)",
            ("run-" + mid, mid, "T24", starts.replace("12:00", "10:00"),
             json.dumps(assessment)),
        )
    conn.commit()
    conn.close()


def _build_football_db(path: Path, *, with_fixture_elo: bool = True) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE fixtures (
            canonical_fixture_id TEXT PRIMARY KEY,
            competition_id TEXT NOT NULL, kickoff_at TEXT NOT NULL,
            home_team_id TEXT NOT NULL, away_team_id TEXT NOT NULL,
            season TEXT NOT NULL, occurrence_key TEXT NOT NULL,
            provider TEXT NOT NULL, provider_fixture_id TEXT,
            provider_observed_at TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE feature_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT NOT NULL, entity_id TEXT NOT NULL,
            feature_key TEXT NOT NULL, observed_at TEXT NOT NULL,
            provider TEXT NOT NULL, provider_entity_id TEXT NOT NULL,
            fetched_at TEXT NOT NULL, provider_updated_at TEXT,
            source_status TEXT NOT NULL, raw_payload_hash TEXT NOT NULL,
            value_json TEXT
        );
        """
    )
    if with_fixture_elo:
        # fixture-entity elo：home/away 成对（market_id 即 entity_id）
        for mid, home_elo, away_elo in [
            ("m1", 1600.0, 1500.0),
            ("m2", 1500.0, 1500.0),
            ("m3", 1450.0, 1550.0),
            ("m4", 1650.0, 1400.0),
        ]:
            conn.execute(
                """
                INSERT INTO feature_observations
                    (entity_type, entity_id, feature_key, observed_at,
                     provider, provider_entity_id, fetched_at,
                     source_status, raw_payload_hash, value_json)
                VALUES ('fixture', ?, 'elo', '2026-01-09T00:00:00Z',
                        'clubelo', ?, '2026-01-09T00:00:00Z',
                        'fresh', 'h' || ?, ?)
                """,
                (mid, mid, mid,
                 json.dumps({"home_elo": home_elo, "away_elo": away_elo})),
            )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# L1
# ---------------------------------------------------------------------------


class TestBrierDecomposition:
    def test_hand_computed_two_groups(self):
        # 手算 fixture：2 组（epl m1/m2, lal m3/m4）
        samples = [
            _sample("m1", probs={"home": 0.6, "draw": 0.25, "away": 0.15},
                    outcome="home", league="epl"),
            _sample("m2", probs={"home": 0.45, "draw": 0.30, "away": 0.25},
                    outcome="draw", league="epl"),
            _sample("m3", probs={"home": 0.20, "draw": 0.30, "away": 0.50},
                    outcome="away", league="lal"),
            _sample("m4", probs={"home": 0.70, "draw": 0.20, "away": 0.10},
                    outcome="home", league="lal"),
        ]
        result = brier_decomposition(samples)
        assert result is not None
        # home outcome: obs = [1, 0, 0, 1]; 分组 = 去重预测值
        # p=0.6: ō_g=1; p=0.45: ō=0; p=0.2: ō=0; p=0.7: ō=1
        # rel(home) = ((.6-1)^2 + (.45-0)^2 + (.2-0)^2 + (.7-1)^2)/4
        #           = (.16 + .2025 + .04 + .09)/4 = .123125
        assert result["per_outcome"]["home"]["reliability"] == pytest.approx(
            0.123125, abs=1e-6
        )
        # res(home) = ((1-.5)^2 + (0-.5)^2 + (0-.5)^2 + (1-.5)^2)/4 = .25
        assert result["per_outcome"]["home"]["resolution"] == 0.25
        # uncertainty(home) = var of [1,0,0,1] = 0.25
        assert result["per_outcome"]["home"]["uncertainty"] == 0.25
        # 分解恒等式：逐结局 E[(p−o)²] = REL − RES + UNC 严格成立
        assert result["identity_verified"] is True
        # 逐结局平均的分解值（rel 均值 + res 均值 − unc 均值）
        rel_avg = (0.123125 + 0.045625 + 0.08625) / 3
        res_avg = (0.25 + 0.0625 + 0.1875) / 3
        unc_avg = (0.25 + 0.1875 + 0.1875) / 3
        assert result["decomposition_check"] == pytest.approx(
            rel_avg - res_avg + unc_avg, abs=1e-6
        )
        # brier_mean 手算：
        # m1: (0.4)^2+.25^2+.15^2 = .16+.0625+.0225 = .245
        # m2: .45^2+(0.3-1)^2+.25^2 = .2025+.49+.0625 = .755
        # m3: .2^2+.3^2+(0.5-1)^2 = .04+.09+.25 = .38
        # m4: (0.7-1)^2+.2^2+.1^2 = .09+.04+.01 = .14
        # mean = (0.245+0.755+0.38+0.14)/4 = 1.52/4 = 0.38
        assert result["brier_mean"] == pytest.approx(0.38, abs=1e-6)
        assert result["n"] == 4
        assert result["groups"] == {"epl": 2, "lal": 2}

    def test_resolution_positive_when_groups_differ(self):
        # epl 全 home 胜、lal 全 away 胜 → resolution > 0
        samples = [
            _sample("m1", probs={"home": 0.55, "draw": 0.25, "away": 0.20},
                    outcome="home", league="epl"),
            _sample("m2", probs={"home": 0.55, "draw": 0.25, "away": 0.20},
                    outcome="home", league="epl"),
            _sample("m3", probs={"home": 0.20, "draw": 0.25, "away": 0.55},
                    outcome="away", league="lal"),
            _sample("m4", probs={"home": 0.20, "draw": 0.25, "away": 0.55},
                    outcome="away", league="lal"),
        ]
        result = brier_decomposition(samples)
        assert result["per_outcome"]["home"]["resolution"] > 0
        # 恒等式仍成立
        assert result["identity_verified"] is True

    def test_empty_returns_none(self):
        assert brier_decomposition([]) is None


class TestCalibrationCurve:
    def test_buckets_hand_computed(self):
        samples = [
            _sample("m1", probs={"home": 0.65, "draw": 0.25, "away": 0.10},
                    outcome="home"),
            _sample("m2", probs={"home": 0.62, "draw": 0.28, "away": 0.10},
                    outcome="home"),
            _sample("m3", probs={"home": 0.05, "draw": 0.30, "away": 0.65},
                    outcome="away"),
        ]
        curve = calibration_curve(samples, outcome="home", buckets=10)
        assert curve is not None and len(curve) == 10
        # bucket 6 (0.6-0.7): n=2, pred mean .635, obs 1.0
        b6 = curve[6]
        assert b6["n"] == 2
        assert b6["predicted_mean"] == pytest.approx(0.635, abs=1e-6)
        assert b6["observed_rate"] == 1.0
        # bucket 0 (0.0-0.1): n=1, obs 0
        b0 = curve[0]
        assert b0["n"] == 1
        assert b0["observed_rate"] == 0.0


class TestConfusionMatrix:
    def test_matrix_counts(self):
        samples = [
            _sample("m1", probs={"home": 0.6, "draw": 0.3, "away": 0.1},
                    outcome="home"),
            _sample("m2", probs={"home": 0.3, "draw": 0.4, "away": 0.3},
                    outcome="draw"),
            _sample("m3", probs={"home": 0.2, "draw": 0.3, "away": 0.5},
                    outcome="away"),
        ]
        cm = confusion_matrix(samples)
        assert cm is not None
        assert cm["matrix"]["home"]["home"] == 1
        assert cm["matrix"]["draw"]["draw"] == 1
        assert cm["matrix"]["away"]["away"] == 1
        assert cm["draw_predicted_n"] == 1
        assert cm["draw_actual_n"] == 1


# ---------------------------------------------------------------------------
# L2
# ---------------------------------------------------------------------------


class TestFavoriteLongshotBias:
    def test_bands_and_slope(self):
        samples = [
            _sample(
                f"m{i}",
                probs={"home": p, "draw": 0.2, "away": 0.8 - p},
                outcome=("home" if i % 2 == 0 else "away"),
            )
            for i, p in enumerate(
                [0.60, 0.60, 0.60, 0.60, 0.60, 0.60, 0.60, 0.60]
            )
        ]
        result = favorite_longshot_bias(samples)
        assert result is not None
        # 8 个样本 selected=home p=0.60 → band 5 (0.60 附近), n=8
        total = sum(b["n"] for b in result["bands"])
        assert total == 8
        assert result["regression_slope"] is not None
        # 命中一半 → observed 0.5, implied 0.6 → slope < 1
        assert result["regression_slope"] == pytest.approx(
            0.5 / 0.6, abs=1e-6
        )
        assert result["flb_indicated"] is True

    def test_perfect_calibration_slope_one(self):
        # 10 档每档概率 p，实际胜率 = p → slope 1
        samples = []
        for i in range(1, 10):
            p = 0.05 + i * 0.09  # 分布在 0.05-0.95
            for j in range(10):
                # p% 的时间 outcome=home（用 j 索引做确定性频率）
                n_home = round(p * 10)
                outcome = "home" if j < n_home else "away"
                samples.append(
                    _sample(
                        f"m{i}-{j}",
                        probs={"home": p, "draw": 0.05, "away": 0.95 - p},
                        outcome=outcome,
                    )
                )
        result = favorite_longshot_bias(samples)
        # 离散化频率的阶梯噪声 → slope 在 1 附近（±0.1）
        assert result["regression_slope"] == pytest.approx(1.0, abs=0.1)
        assert result["flb_indicated"] is False or (
            result["regression_slope"] > 0.9
        )


class TestDrawUnderestimation:
    def test_paired_significance(self):
        # 100 样本预测 draw=0.25，实际 40% 平局 → 显著低估
        samples = [
            _sample(
                f"m{i}",
                probs={"home": 0.45, "draw": 0.25, "away": 0.30},
                outcome=("draw" if i < 40 else "home"),
            )
            for i in range(100)
        ]
        result = draw_underestimation(samples)
        assert result is not None
        assert result["predicted_draw_mean"] == 0.25
        assert result["observed_draw_rate"] == 0.4
        assert result["gap"] == pytest.approx(0.15, abs=1e-9)
        assert result["p_underprediction"] < 0.05
        assert result["underprediction_indicated"] is True

    def test_no_bias_indicated(self):
        samples = [
            _sample(
                f"m{i}",
                probs={"home": 0.45, "draw": 0.30, "away": 0.25},
                outcome=("draw" if i < 30 else "home"),
            )
            for i in range(100)
        ]
        result = draw_underestimation(samples)
        assert result["observed_draw_rate"] == 0.30
        assert result["underprediction_indicated"] is False


class TestEloIsotonic:
    def test_monotone_fit(self):
        # Elo 差大 → 主胜率高（线性），isotonic 应近单调
        samples = [
            _sample(
                f"m{i}",
                probs={"home": 0.5, "draw": 0.25, "away": 0.25},
                outcome=("home" if i % 2 == 0 else "away"),
                elo_diff=-200.0 + i * 40.0,
            )
            for i in range(11)
        ]
        result = elo_isotonic(samples)
        assert result is not None
        steps = [s["fitted_home_win_rate"] for s in result["isotonic_steps"]]
        assert steps == sorted(steps)  # PAVA 输出非降
        assert len(result["bins"]) >= 2
        assert result["n"] == 11

    def test_no_elo_returns_none(self):
        samples = [_sample("m1", probs={"home": 0.5, "draw": 0.3,
                                        "away": 0.2}, outcome="home")]
        assert elo_isotonic(samples) is None


# ---------------------------------------------------------------------------
# L3
# ---------------------------------------------------------------------------


class TestCusum:
    def test_changepoint_detected_on_shift(self):
        # 30 天 hit_rate 0.6 → 20 天 0.05：CUSUM 双侧触发
        series = []
        for day in range(50):
            d = f"2026-01-{day + 1:02d}"
            hit = 0.6 if day < 30 else 0.05
            brier = 0.4 if day < 30 else 0.9
            series.append({"day": d, "n": 10, "hit_rate": hit,
                           "brier_mean": brier})
        result = cusum_changepoints(series, "hit_rate")
        assert result is not None
        assert len(result["changepoints"]) >= 1
        directions = {c["direction"] for c in result["changepoints"]}
        assert "down" in directions
        # 存在漂移后的换点（CUSUM 滞后告警属正常）
        after_shift = [
            c for c in result["changepoints"] if c["day"] > "2026-01-30"
        ]
        assert after_shift and after_shift[0]["direction"] == "down"

    def test_flat_series_no_changepoint(self):
        series = [
            {"day": f"2026-01-{d:02d}", "n": 10, "hit_rate": 0.5,
             "brier_mean": 0.5}
            for d in range(1, 21)
        ]
        result = cusum_changepoints(series, "hit_rate")
        assert result is not None
        assert result["changepoints"] == []

    def test_short_series_none(self):
        assert cusum_changepoints([], "hit_rate") is None


class TestSpcControlLimits:
    def test_control_limits_and_violation(self):
        series = []
        for d in range(1, 31):
            brier = 0.4 if d <= 15 else 0.95  # 后 15 天剧烈漂移
            series.append(
                {"day": f"2026-01-{d:02d}", "n": 10, "hit_rate": 0.5,
                 "brier_mean": brier}
            )
        result = spc_control_limits(series, "brier_mean")
        assert result is not None
        assert result["ucl"] > result["center_line"] > result["lcl"]
        assert len(result["ewma_series"]) == 30
        assert len(result["violations"]) >= 1

    def test_short_series_none(self):
        series = [{"day": "2026-01-01", "n": 5, "hit_rate": 0.5,
                   "brier_mean": 0.4}]
        assert spc_control_limits(series, "brier_mean") is None


class TestFrozenStatistics:
    def test_frozen_triggered(self):
        # 窗口内有比赛（kickoff 2026-01-20，as_of 2026-01-25）但
        # 最近 resolved 是 2026-01-15 → 冻结
        from trader.lessons.slice_analyzer import SliceMarketMeta

        meta = [
            SliceMarketMeta(
                market_id="m1", league="epl",
                kickoff="2026-01-05T12:00:00Z",
                resolved_at="2026-01-05T14:00:00Z", winning_outcome="home",
            ),
            SliceMarketMeta(
                market_id="m2", league="epl",
                kickoff="2026-01-20T12:00:00Z",
                resolved_at="2026-01-15T14:00:00Z",
                winning_outcome="draw",
            ),
            SliceMarketMeta(
                market_id="m3", league="epl",
                kickoff="2026-01-22T12:00:00Z",
                resolved_at="2026-01-15T14:00:00Z",
                winning_outcome="away",
            ),
        ]
        result = frozen_statistics_check(
            meta, as_of="2026-01-25T00:00:00Z", consecutive_days=5,
            window_days=7,
        )
        assert result["frozen_statistics"] is True
        assert result["last_resolved_day"] == "2026-01-15"

    def test_not_frozen_with_recent_resolutions(self):
        from trader.lessons.slice_analyzer import SliceMarketMeta

        meta = [
            SliceMarketMeta(
                market_id="m1", league="epl",
                kickoff="2026-01-24T12:00:00Z",
                resolved_at="2026-01-24T14:00:00Z",
                winning_outcome="home",
            ),
        ]
        result = frozen_statistics_check(
            meta, as_of="2026-01-25T00:00:00Z", consecutive_days=5,
            window_days=7,
        )
        assert result["frozen_statistics"] is False

    def test_not_frozen_with_no_matches(self):

        result = frozen_statistics_check(
            [], as_of="2026-01-25T00:00:00Z",
        )
        assert result["frozen_statistics"] is False


class TestDailySeries:
    def test_grouping(self):
        samples = [
            _sample("m1", probs={"home": 0.6, "draw": 0.25, "away": 0.15},
                    outcome="home", resolved_day="2026-01-10"),
            _sample("m2", probs={"home": 0.45, "draw": 0.3, "away": 0.25},
                    outcome="draw", resolved_day="2026-01-10"),
            _sample("m3", probs={"home": 0.5, "draw": 0.3, "away": 0.2},
                    outcome="home", resolved_day="2026-01-11"),
        ]
        series = daily_series(samples)
        assert len(series) == 2
        assert series[0]["day"] == "2026-01-10"
        assert series[0]["n"] == 2
        assert series[0]["hit_rate"] == 0.5


# ---------------------------------------------------------------------------
# 引擎编排：fail-open / 幂等 / audit
# ---------------------------------------------------------------------------


class TestAnalyze:
    def test_full_run_with_dbs(self, tmp_path):
        trader_db = tmp_path / "trader.db"
        football_db = tmp_path / "football.db"
        _build_trader_db(trader_db)
        _build_football_db(football_db)
        report = analyze(
            trader_db=trader_db, football_db=football_db,
            as_of="2026-01-12T00:00:00Z",
        )
        assert report["schema_id"] == SLICE_SCHEMA_ID
        assert report["n_samples"] == 4
        assert report["l1"]["brier_decomposition"]["n"] == 4
        assert report["l1"]["confusion_matrix"] is not None
        assert report["l2"]["favorite_longshot_bias"] is not None
        assert report["l2"]["draw_underestimation"] is not None
        assert report["l2"]["elo_isotonic"] is not None
        assert len(report["l3"]["daily_series"]) == 2
        assert report["l3"]["spc"]["brier_mean"] is not None
        assert report["warnings"] == []

    def test_fail_open_missing_football_db(self, tmp_path):
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        report = analyze(
            trader_db=trader_db, football_db=None,
            as_of="2026-01-12T00:00:00Z",
        )
        # Elo 指标降级为 None + 告警，其余指标照常
        assert report["l2"]["elo_isotonic"] is None
        codes = {w["code"] for w in report["warnings"]}
        assert "elo_observations_unlinked" in codes
        assert report["n_samples"] == 4

    def test_fail_open_missing_tables(self, tmp_path):
        # 空 trader.db（无表）→ 空样本 + 告警，不抛异常
        trader_db = tmp_path / "empty.db"
        conn = sqlite3.connect(trader_db)
        conn.close()
        report = analyze(
            trader_db=trader_db, football_db=None,
            as_of="2026-01-12T00:00:00Z",
        )
        assert report["n_samples"] == 0
        assert report["l1"]["brier_decomposition"] is None
        codes = {w["code"] for w in report["warnings"]}
        assert "forecast_samples_empty" in codes

    def test_transient_error_raises(self, tmp_path):
        # 不可读（权限）→ TraderDbReadError 上抛（fail-closed 瞬态）
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        trader_db.chmod(0o000)
        try:
            with pytest.raises(TraderDbReadError):
                analyze(
                    trader_db=trader_db, football_db=None,
                    as_of="2026-01-12T00:00:00Z",
                )
        finally:
            trader_db.chmod(0o644)

    def test_config_fingerprint_stability(self, tmp_path):
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        r1 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        r2 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        # 同样本集、同参数、同 as_of → fingerprint 相同（真幂等）
        assert report_fingerprint(r1) == report_fingerprint(r2)
        # P1-1（review）：as_of 在指纹内 —— 不同分析时点不复用
        r3 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-02-12T00:00:00Z")
        assert report_fingerprint(r1) != report_fingerprint(r3)


class TestWriteReport:
    def _report(self, tmp_path):
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        return analyze(
            trader_db=trader_db, football_db=None,
            as_of="2026-01-12T00:00:00Z",
        )

    def test_write_and_idempotent_skip(self, tmp_path):
        reports_dir = tmp_path / "slice-reports"
        report = self._report(tmp_path)
        first = write_report(report, reports_dir=reports_dir, run_id="r1")
        assert first["written"] is True
        assert first["idempotent_skip"] is False
        path = Path(first["path"])
        assert path.exists()
        on_disk = json.loads(path.read_text())
        assert on_disk["schema_id"] == SLICE_SCHEMA_ID
        assert on_disk["fingerprint"] == first["fingerprint"]
        # 第二次（不同 run 名）→ idempotent skip
        second = write_report(report, reports_dir=reports_dir, run_id="r2")
        assert second["written"] is False
        assert second["idempotent_skip"] is True
        assert second["path"] == first["path"]
        # 目录里只有一个文件
        assert len(list(reports_dir.glob("*.json"))) == 1

    def test_different_config_not_skipped(self, tmp_path):
        reports_dir = tmp_path / "slice-reports"
        report = self._report(tmp_path)
        write_report(report, reports_dir=reports_dir, run_id="r1")
        other = dict(report)
        other["config"] = dict(report["config"],
                               calibration_buckets=5)
        result = write_report(other, reports_dir=reports_dir, run_id="r2")
        assert result["written"] is True
        assert len(list(reports_dir.glob("*.json"))) == 2


class TestRunSliceAnalyzer:
    def test_audit_zero_writes(self, tmp_path):
        from trader.lessons.slice_analyzer import run_slice_analyzer

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        reports_dir = tmp_path / "slice-reports"
        result = run_slice_analyzer(
            trader_db=trader_db, football_db=None,
            as_of="2026-01-12T00:00:00Z", reports_dir=reports_dir,
            audit=True,
        )
        assert result["audit"] is True
        assert result["write_result"] is None
        assert result["report"]["n_samples"] == 4
        # audit 零落盘（目录都不创建）
        assert not reports_dir.exists()

    def test_write_mode_creates_report(self, tmp_path):
        from trader.lessons.slice_analyzer import run_slice_analyzer

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        reports_dir = tmp_path / "slice-reports"
        result = run_slice_analyzer(
            trader_db=trader_db, football_db=None,
            as_of="2026-01-12T00:00:00Z", reports_dir=reports_dir,
            run_id="first-run",
        )
        assert result["audit"] is False
        assert result["write_result"]["written"] is True
        assert (reports_dir / "first-run.json").exists()

    def test_config_override_flows_through(self, tmp_path):
        from trader.lessons.slice_analyzer import run_slice_analyzer

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        cfg = SliceAnalyzerConfig(cusum_k_sigma=1.0, flb_bands=5)
        result = run_slice_analyzer(
            trader_db=trader_db, football_db=None,
            as_of="2026-01-12T00:00:00Z", reports_dir=tmp_path / "sr",
            config=cfg, audit=True,
        )
        assert result["report"]["config"]["cusum_k_sigma"] == 1.0
        assert result["report"]["config"]["flb_bands"] == 5
        assert len(result["report"]["l2"]["favorite_longshot_bias"]["bands"]) == 5


class TestCliSurface:
    def test_slice_analyze_action_writes_report(self, tmp_path):
        from trader.lessons.cli import run_lessons_command

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        reports_dir = tmp_path / "slice-reports"
        result = run_lessons_command(
            action="slice-analyze",
            registry_root=str(tmp_path / "registry"),
            football_db=None,
            ledgers_db=None,
            all_lessons=False,
            now="2026-01-12T00:00:00Z",
            trader_db=str(trader_db),
            reports_dir=str(reports_dir),
            run_id="cli-run",
            audit=False,
        )
        assert result["audit"] is False
        assert result["write_result"]["written"] is True
        assert (reports_dir / "cli-run.json").exists()

    def test_slice_analyze_audit_zero_writes(self, tmp_path):
        from trader.lessons.cli import run_lessons_command

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        reports_dir = tmp_path / "slice-reports"
        result = run_lessons_command(
            action="slice-analyze",
            registry_root=str(tmp_path / "registry"),
            football_db=None,
            ledgers_db=None,
            all_lessons=False,
            now="2026-01-12T00:00:00Z",
            trader_db=str(trader_db),
            reports_dir=str(reports_dir),
            audit=True,
        )
        assert result["audit"] is True
        assert result["write_result"] is None
        assert not reports_dir.exists()

    def test_slice_analyze_transient_error_rejected(self, tmp_path):
        # 瞬态 sqlite 错误（fail-closed）→ CLI 层 ValueError（退出码 2）
        from trader.lessons.cli import run_lessons_command

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        trader_db.chmod(0o000)
        try:
            with pytest.raises(ValueError):
                run_lessons_command(
                    action="slice-analyze",
                    registry_root=str(tmp_path / "registry"),
                    football_db=None,
                    ledgers_db=None,
                    all_lessons=False,
                    now="2026-01-12T00:00:00Z",
                    trader_db=str(trader_db),
                    audit=True,
                )
        finally:
            trader_db.chmod(0o644)


# ---------------------------------------------------------------------------
# Review fixes（#551 独立 review）：全部反例/回归测试
# ---------------------------------------------------------------------------


class TestP1FingerprintIncludesIdsAndAsOf:
    """P1-1：fingerprint = config + sorted(market_ids) + as_of + n。"""

    def _analyze(self, tmp_path):
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        return trader_db

    def test_different_ids_same_n_not_skipped(self, tmp_path):
        # 同 config 同 n=4 但样本集不同（第二个库的 market_id 前缀
        # 不同）→ 不得被幂等 skip 静默丢弃
        reports_dir = tmp_path / "slice-reports"
        trader_db = self._analyze(tmp_path)
        r1 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        first = write_report(r1, reports_dir=reports_dir, run_id="r1")
        assert first["written"] is True
        # 构造不同 ids 的报告（同 n、同 config）
        r2 = dict(r1)
        r2["market_ids"] = sorted(f"x{i}" for i in range(4))
        second = write_report(r2, reports_dir=reports_dir, run_id="r2")
        assert second["written"] is True
        assert second["idempotent_skip"] is False
        assert len(list(reports_dir.glob("*.json"))) == 2

    def test_same_ids_same_as_of_true_idempotent(self, tmp_path):
        reports_dir = tmp_path / "slice-reports"
        trader_db = self._analyze(tmp_path)
        r1 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        write_report(r1, reports_dir=reports_dir, run_id="r1")
        r2 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        second = write_report(r2, reports_dir=reports_dir, run_id="r2")
        assert second["written"] is False
        assert second["idempotent_skip"] is True
        assert len(list(reports_dir.glob("*.json"))) == 1

    def test_report_contains_sorted_ids_and_as_of(self, tmp_path):
        trader_db = self._analyze(tmp_path)
        r1 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        assert r1["market_ids"] == ["m1", "m2", "m3", "m4"]
        assert r1["as_of"] == "2026-01-12T00:00:00Z"


class TestP1PitCutoff:
    """P1-2：PIT cutoff = min(kickoff, decision_ts)，防 Elo 泄漏。"""

    def _build_db_with_post_kickoff_elo(self, trader_path: Path,
                                        football_path: Path) -> None:
        _build_trader_db(trader_path)
        _build_football_db(football_path, with_fixture_elo=False)
        conn = sqlite3.connect(football_path)
        # m1 的赛后 Elo 观测（observed_at 在 kickoff 之后）+ 一条
        # 赛前观测（更旧的值）
        for obs_at, home_elo, away_elo in [
            ("2026-01-09T00:00:00Z", 1600.0, 1500.0),  # 赛前 ✓
            ("2026-01-10T13:00:00Z", 9999.0, 1000.0),  # 开球后 ✗
        ]:
            conn.execute(
                """
                INSERT INTO feature_observations
                    (entity_type, entity_id, feature_key, observed_at,
                     provider, provider_entity_id, fetched_at,
                     source_status, raw_payload_hash, value_json)
                VALUES ('fixture', 'm1', 'elo', ?,
                        'clubelo', 'm1', ?,
                        'fresh', 'h1', ?)
                """,
                (obs_at, obs_at,
                 json.dumps({"home_elo": home_elo,
                             "away_elo": away_elo})),
            )
        conn.commit()
        conn.close()

    def test_post_kickoff_elo_excluded(self, tmp_path):
        from trader.lessons.slice_analyzer import build_samples

        trader_db = tmp_path / "trader.db"
        football_db = tmp_path / "football.db"
        self._build_db_with_post_kickoff_elo(trader_db, football_db)
        # as_of 远晚于 kickoff（分析时点），但 PIT cutoff 独立于 as_of
        samples, warnings = build_samples(
            trader_db, football_db, as_of="2026-06-01T00:00:00Z"
        )
        m1 = next(s for s in samples if s.market_id == "m1")
        # 赛后 9999 的 Elo 必须被排除；取到的是赛前 1600-1500=100
        assert m1.elo_diff == 100.0

    def test_late_decision_kickoff_branch_wins(self, tmp_path):
        """R2 P3 观察：decision_ts > kickoff 时 cutoff 取 kickoff。

        反例：kickoff 12:00、decision 13:00、一条 12:30 的赛后
        Elo（9999）。若 cutoff 误用 decision_ts，12:30 观测会泄漏
        进来（12:30 <= 13:00）；正确 cutoff=kickoff 时它被排除。
        """
        from trader.lessons.slice_analyzer import build_samples

        trader_db = tmp_path / "trader.db"
        football_db = tmp_path / "football.db"
        self._build_db_with_post_kickoff_elo(trader_db, football_db)
        # 决策时点移到开球之后（decision_ts > kickoff）
        conn = sqlite3.connect(trader_db)
        conn.execute(
            "UPDATE research_runs SET created_at = '2026-01-10T13:00:00Z' "
            "WHERE market_id = 'm1'"
        )
        conn.execute(
            "UPDATE market_resolutions SET resolved_at = '2026-01-10T13:30:00Z' "
            "WHERE market_id = 'm1'"
        )
        conn.commit()
        conn.close()
        # 一条介于 kickoff 与 decision 之间的赛后 Elo
        conn = sqlite3.connect(football_db)
        conn.execute(
            """
            INSERT INTO feature_observations
                (entity_type, entity_id, feature_key, observed_at,
                 provider, provider_entity_id, fetched_at,
                 source_status, raw_payload_hash, value_json)
            VALUES ('fixture', 'm1', 'elo', '2026-01-10T12:30:00Z',
                    'clubelo', 'm1', '2026-01-10T12:30:00Z',
                    'fresh', 'h1', ?)
            """,
            (json.dumps({"home_elo": 9999.0, "away_elo": 1000.0}),),
        )
        conn.commit()
        conn.close()
        samples, _ = build_samples(
            trader_db, football_db, as_of="2026-06-01T00:00:00Z"
        )
        m1 = next(s for s in samples if s.market_id == "m1")
        # kickoff（12:00）而非 decision_ts（13:00）必须胜出：
        # 12:30 的 9999 被排除，仅剩赛前 1600-1500=100
        assert m1.elo_diff == 100.0

    def test_kickoff_missing_warns_and_excludes_elo(self, tmp_path):
        from trader.lessons.slice_analyzer import build_samples

        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        # 删除 m1 的 market 元数据（kickoff 缺失路径：直接断
        # markets 关联 —— 用 meta 空表模拟最简单）
        conn = sqlite3.connect(trader_db)
        conn.execute("DELETE FROM markets WHERE market_id = 'm1'")
        conn.commit()
        conn.close()
        football_db = tmp_path / "football.db"
        _build_football_db(football_db)  # 有 m1 elo
        samples, warnings = build_samples(
            trader_db, football_db, as_of="2026-06-01T00:00:00Z"
        )
        m1 = next(s for s in samples if s.market_id == "m1")
        assert m1.elo_diff is None
        codes = {w["code"] for w in warnings}
        assert "elo_kickoff_missing" in codes


class TestP2CalibrationBucketRightEdge:
    """P2-1：末桶无条件含右端点 p==1.0。"""

    def test_p_equals_one_counted_in_last_bucket(self):
        for p in (0.92, 0.95, 1.0):
            samples = [
                _sample("m", probs={"home": p, "draw": 0.0,
                                    "away": 1.0 - p},
                        outcome="home")
            ]
            curve = calibration_curve(samples, outcome="home",
                                      buckets=10)
            total = sum(b["n"] for b in curve)
            assert total == 1, f"p={p} lost from calibration buckets"
            if p == 1.0:
                assert curve[9]["n"] == 1
                assert curve[9]["predicted_mean"] == 1.0


class TestP2EloBinsNoDoubleCount:
    """P2-2：Elo 分箱左闭右开 + 末桶右闭，sum(bins.n) == n。"""

    def test_bins_sum_equals_n(self):
        samples = [
            _sample(
                f"m{i}",
                probs={"home": 0.5, "draw": 0.25, "away": 0.25},
                outcome=("home" if i % 2 == 0 else "away"),
                elo_diff=-200.0 + i * 40.0,
            )
            for i in range(11)
        ]
        result = elo_isotonic(samples)
        assert result is not None
        assert sum(b["n"] for b in result["bins"]) == result["n"] == 11


class TestP2MurphyBinnedGrouping:
    """P2-3：binned 口径输出 + 两口径恒等式。"""

    def test_binned_fields_present(self):
        samples = [
            _sample("m1", probs={"home": 0.6, "draw": 0.25,
                                 "away": 0.15}, outcome="home"),
            _sample("m2", probs={"home": 0.45, "draw": 0.30,
                                 "away": 0.25}, outcome="draw"),
        ]
        result = brier_decomposition(samples)
        for po in result["per_outcome"].values():
            for key in ("rel_predvalue", "res_predvalue",
                        "rel_binned", "res_binned"):
                assert key in po
        assert "decomposition_grouping" in result
        assert "rel_binned" in result and "res_binned" in result

    def test_identity_both_groupings(self):
        samples = [
            _sample("m1", probs={"home": 0.6, "draw": 0.25,
                                 "away": 0.15}, outcome="home"),
            _sample("m2", probs={"home": 0.45, "draw": 0.30,
                                 "away": 0.25}, outcome="draw"),
            _sample("m3", probs={"home": 0.20, "draw": 0.30,
                                 "away": 0.50}, outcome="away"),
            _sample("m4", probs={"home": 0.70, "draw": 0.20,
                                 "away": 0.10}, outcome="home"),
        ]
        result = brier_decomposition(samples)
        assert result["identity_verified"] is True
        # 手算校验（分箱口径恒等式也严格成立）
        for outcome in ("home", "draw", "away"):
            po = result["per_outcome"][outcome]
            pairs = [
                (s.probs.get(outcome, 0.0),
                 1.0 if s.outcome == outcome else 0.0)
                for s in samples
            ]
            tot = sum((p - o) ** 2 for p, o in pairs) / 4
            assert po["rel_binned"] - po["res_binned"] + \
                po["uncertainty"] == pytest.approx(tot, abs=1e-6)
            assert po["rel_predvalue"] - po["res_predvalue"] + \
                po["uncertainty"] == pytest.approx(tot, abs=1e-6)


class TestP3FlbTopBandRightEdge:
    """P3-①：FLB 顶带含 p==hi 端点。"""

    def test_p_at_max_prob_counted(self):
        samples = [
            _sample("m", probs={"home": 0.95, "draw": 0.05,
                                "away": 0.0}, outcome="home")
        ]
        result = favorite_longshot_bias(samples)
        total = sum(b["n"] for b in result["bands"])
        assert total == 1
        assert result["bands"][-1]["n"] == 1


class TestP3IdentityUnrounded:
    """P3-②：identity 用未舍入值（构造舍入敏感 fixture）。"""

    def test_identity_robust_to_rounding(self):
        # 预测值带 >6 位小数：若 identity 用舍入分量会失真
        samples = [
            _sample("m1", probs={"home": 0.1234567891,
                                 "draw": 0.3765432109,
                                 "away": 0.5}, outcome="away"),
            _sample("m2", probs={"home": 0.7333333333,
                                 "draw": 0.2666666667,
                                 "away": 0.0}, outcome="home"),
        ]
        result = brier_decomposition(samples)
        assert result["identity_verified"] is True


class TestP3DailyMinN:
    """P3-⑥：逐日聚合最小 n 过滤。"""

    def test_below_min_n_days_excluded_from_cusum(self):
        # 20 天正常 + 1 天 n=1 剧烈离群：该日不进 CUSUM/SPC
        series = [
            {"day": f"2026-01-{d:02d}", "n": 10, "hit_rate": 0.5,
             "brier_mean": 0.4}
            for d in range(1, 21)
        ]
        series.append(
            {"day": "2026-01-21", "n": 1, "hit_rate": 0.0,
             "brier_mean": 1.0}
        )
        result = cusum_changepoints(series, "hit_rate")
        assert result is not None
        assert result["changepoints"] == []
        spc = spc_control_limits(series, "brier_mean")
        assert len(spc["ewma_series"]) == 20  # 离群日被排除

    def test_daily_series_flags_below_min_n(self):
        samples = [
            _sample("m1", probs={"home": 0.6, "draw": 0.25,
                                 "away": 0.15}, outcome="home",
                    resolved_day="2026-01-10"),
            _sample("m2", probs={"home": 0.45, "draw": 0.3,
                                 "away": 0.25}, outcome="draw",
                    resolved_day="2026-01-10"),
            _sample("m3", probs={"home": 0.5, "draw": 0.3,
                                 "away": 0.2}, outcome="home",
                    resolved_day="2026-01-11"),
        ]
        series = daily_series(samples, min_n=2)
        assert series[0]["below_min_n"] is False
        assert series[1]["below_min_n"] is True

    def test_daily_min_n_default(self):
        from trader.lessons.slice_analyzer import DAILY_MIN_N

        assert 1 <= DAILY_MIN_N <= 5  # 小值护栏

    def test_report_notes_daily_min_n(self, tmp_path):
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        report = analyze(trader_db=trader_db, football_db=None,
                         as_of="2026-01-12T00:00:00Z")
        assert report["l3"]["daily_min_n"] >= 1


class TestP3WriteReportOexcl:
    """P3-④：O_EXCL 原子创建防 TOCTOU。"""

    def test_duplicate_run_id_rejected(self, tmp_path):
        import os

        reports_dir = tmp_path / "slice-reports"
        trader_db = tmp_path / "trader.db"
        _build_trader_db(trader_db)
        r1 = analyze(trader_db=trader_db, football_db=None,
                     as_of="2026-01-12T00:00:00Z")
        write_report(r1, reports_dir=reports_dir, run_id="dup")
        # 先占位一个不同 fingerprint 的同名文件（模拟 TOCTOU 窗口
        # 内出现的文件）
        other = dict(r1)
        other["market_ids"] = ["z1"]
        with pytest.raises(OSError):
            write_report(other, reports_dir=reports_dir, run_id="dup")
        assert os.path.exists(reports_dir / "dup.json")


class TestP3ReportsDirDefault:
    """P3-⑤：默认 reports dir 锚定仓库根。"""

    def test_default_is_absolute_repo_root_path(self):
        from trader.lessons.slice_analyzer import (
            DEFAULT_SLICE_REPORTS_DIR,
        )

        assert DEFAULT_SLICE_REPORTS_DIR.is_absolute()
        assert DEFAULT_SLICE_REPORTS_DIR.parts[-3:] == (
            "data", "lesson-registry", "slice-reports"
        )
