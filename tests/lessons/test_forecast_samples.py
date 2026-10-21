"""#446 回归测试：V1/V1L settled-forecast 样本读取层（hermetic）。

覆盖：
- join 口径：research_runs(含 forecast_probabilities) ×
  market_resolutions → settled 行字段（brier / selected / hit /
  provenance sha）；
- 排除面：无 forecast_probabilities / 概率不全 / winning_outcome
  越界的记录不产生样本；
- canonical 口径：同 market 最早 decision_ts 胜出；
- fail-closed：表缺失 → 空集（结构缺失≠故障）；sqlite 瞬态错误 →
  TraderDbReadError（可重试，绝不误判为"无样本"）；
- distiller 集成：resolved-but-no-forecast-sample drop、瞬态读
  错误 → trader_db_read_error（不进 watermark）。
"""
from __future__ import annotations

import json
import sqlite3
from hashlib import sha256

import pytest

from trader.lessons.domain_distiller import (
    RESOLVED_NO_FORECAST_SAMPLE,
    _settled_canonical_by_market,
)
from trader.lessons.forecast_samples import (
    TraderDbReadError,
    resolved_market_ids,
    settled_forecast_samples,
)

MARKET = "3688206"


def _assessment(market_id, probs=None, researched_at="2026-08-30T00:12:00Z"):
    if probs is None:
        probs = {"home": "0.27", "draw": "0.25", "away": "0.48"}
    return {
        "market_id": market_id,
        "researched_at": researched_at,
        "forecast_probabilities": probs,
        "confidence": "medium",
        "evidence": [],
        "veto_reasons": [],
        "summary": "n/a",
    }


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "trader.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE markets (market_id TEXT PRIMARY KEY, league TEXT);
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        );
        CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY,
            resolved_at TEXT NOT NULL,
            winning_outcome TEXT NOT NULL,
            source TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()
    return path


def _add_run(db, run_id, market_id, assessment, created_at="2026-08-30T00:20:00Z"):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO research_runs VALUES (?, ?, 'T24', ?, ?)",
        (run_id, market_id, created_at, json.dumps(assessment)),
    )
    conn.commit()
    conn.close()


def _resolve(db, market_id, winning="away", resolved_at="2026-08-30T21:00:00Z"):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO market_resolutions VALUES (?, ?, ?, 'gamma', '{}')",
        (market_id, resolved_at, winning),
    )
    conn.commit()
    conn.close()


# -- reading layer -------------------------------------------------------------


def test_join_produces_settled_row_fields(db):
    _add_run(db, f"rr-{MARKET}", MARKET, _assessment(MARKET))
    _resolve(db, MARKET, winning="away")
    rows = settled_forecast_samples(db)
    assert len(rows) == 1
    row = rows[0]
    assert row["market_id"] == MARKET
    assert row["decision_ts"] == "2026-08-30T00:12:00Z"
    assert row["selected_outcome"] == "away"  # argmax of 0.48
    assert row["outcome"] == "away"
    assert row["decision_hit"] is True
    # brier = (0.27)^2 + (0.25)^2 + (1-0.48)^2 = 0.4018
    # P3-1 (review): brier rounded to 12 decimals — no float-repr artifacts
    assert row["brier_score"] == "0.4058"
    assessment_raw = json.dumps(_assessment(MARKET))
    assert row["provenance"] == {
        "research_run_id": f"rr-{MARKET}",
        "assessment_sha256": (
            "sha256:" + sha256(assessment_raw.encode()).hexdigest()
        ),
    }


def test_selected_argmax_and_decision_hit_false(db):
    _add_run(
        db,
        "rr-miss",
        "1111111",
        _assessment("1111111", probs={"home": "0.5", "draw": "0.3", "away": "0.2"}),
    )
    _resolve(db, "1111111", winning="draw")
    row = settled_forecast_samples(db)[0]
    assert row["selected_outcome"] == "home"
    assert row["outcome"] == "draw"
    assert row["decision_hit"] is False


def test_rows_without_full_probabilities_excluded(db):
    # ranking-only assessment (932-row majority shape): no sample
    _add_run(
        db,
        "rr-rank",
        "2222222",
        {
            "market_id": "2222222",
            "researched_at": "2026-08-30T00:12:00Z",
            "ranking": ["home", "draw", "away"],
            "confidence": "medium",
        },
    )
    _resolve(db, "2222222")
    # partial probabilities: excluded, never guessed
    _add_run(
        db,
        "rr-partial",
        "2222223",
        _assessment("2222223", probs={"home": "0.5", "draw": "0.5"}),
    )
    _resolve(db, "2222223")
    assert settled_forecast_samples(db) == []


def test_nan_probability_excluded_deterministically(db):
    # P2-1 (review): json.loads accepts bare NaN literals — a NaN
    # prob must be excluded, never become an argmax-"home" sample.
    _add_run(
        db,
        "rr-nan",
        "2222230",
        {
            "market_id": "2222230",
            "researched_at": "2026-08-30T00:12:00Z",
            "forecast_probabilities": {
                "home": float("nan"),
                "draw": 0.25,
                "away": 0.25,
            },
        },
    )
    _resolve(db, "2222230")
    assert settled_forecast_samples(db) == []


def test_unresolved_or_foreign_outcome_excluded(db):
    _add_run(db, "rr-unres", "3333333", _assessment("3333333"))
    # no market_resolutions row → no settled sample
    assert settled_forecast_samples(db) == []
    _resolve(db, "3333333", winning="Yes/No-ish")
    assert settled_forecast_samples(db) == []


def test_canonical_earliest_decision_wins(db):
    early = _assessment(MARKET, researched_at="2026-08-29T10:00:00Z")
    late = _assessment(MARKET, researched_at="2026-08-30T10:00:00Z")
    _add_run(db, "rr-late", MARKET, late, created_at="2026-08-30T10:05:00Z")
    _add_run(db, "rr-early", MARKET, early, created_at="2026-08-29T10:05:00Z")
    _resolve(db, MARKET)
    by_market = _settled_canonical_by_market(db)
    assert list(by_market) == [MARKET]
    assert by_market[MARKET]["decision_ts"] == "2026-08-29T10:00:00Z"
    assert by_market[MARKET]["provenance"]["research_run_id"] == "rr-early"


def test_missing_tables_fail_closed_empty(db):
    conn = sqlite3.connect(db)
    conn.execute("DROP TABLE research_runs")
    conn.execute("DROP TABLE market_resolutions")
    conn.commit()
    conn.close()
    assert settled_forecast_samples(db) == []
    assert resolved_market_ids(db) == set()
    assert _settled_canonical_by_market(db) == {}


def test_transient_sqlite_error_raises_retryable(db, monkeypatch):
    import trader.lessons.forecast_samples as fs

    def _boom(path):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(fs, "_connect_ro", _boom)
    with pytest.raises(TraderDbReadError):
        settled_forecast_samples(db)
    with pytest.raises(TraderDbReadError):
        resolved_market_ids(db)


def test_resolved_market_ids(db):
    assert resolved_market_ids(db) == set()
    _resolve(db, MARKET)
    assert resolved_market_ids(db) == {MARKET}


# -- distiller integration ------------------------------------------------------


@pytest.fixture()
def distill_env(db, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO markets VALUES (?, 'Premier League')", (MARKET,)
    )
    conn.commit()
    conn.close()
    adir = tmp_path / "attributions"
    adir.mkdir()
    for mid in (MARKET, "4444444"):
        (adir / f"{mid}.json").write_text(
            json.dumps(
                {
                    "market_id": mid,
                    "attribution_class": "execution_of_known_risk",
                    "post_match_evidence": [
                        {
                            "post_match_claim": "主队大轮换",
                            "post_match_source_url": "https://x.example/1",
                            "post_match_source_name": "club",
                            "post_match_source_type": "official_club",
                            "post_match_published_at": "2026-08-30T20:00:00Z",
                            "reliability_note": "official lineup sheet",
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    _add_run(db, f"rr-{MARKET}", MARKET, _assessment(MARKET))
    _resolve(db, MARKET, winning="away")
    # 4444444: resolved upstream, no usable forecast sample
    _resolve(db, "4444444", winning="home")
    return {
        "root": tmp_path,
        "trader_db": db,
        "adir": adir,
        "registry_root": tmp_path / "registry",
    }


def _emit(env, **kwargs):
    from trader.lessons.domain_distiller import emit_v2_domain_insight_lessons

    return emit_v2_domain_insight_lessons(
        env["registry_root"],
        env["root"] / "ledgers.db",  # retired V2 face: no longer read
        attributions_dir=env["adir"],
        trader_db=env["trader_db"],
        distill_call=lambda p: "{}",
        as_of="2026-10-21T21:40:00+00:00",
        **kwargs,
    )


def test_resolved_but_no_forecast_sample_drop_via_emit(distill_env):
    report = _emit(distill_env)
    assert report["drop_reasons"].get(RESOLVED_NO_FORECAST_SAMPLE) == 1
    assert not report["drop_reasons"].get("not_settled")
    # permanent → absorbed into the watermark this very run
    assert "4444444" in report["consumed"]


def test_transient_read_error_retryable_not_absorbed(distill_env, monkeypatch):
    import trader.lessons.domain_distiller as dd

    def _boom(trader_db):
        raise TraderDbReadError("database is locked")

    monkeypatch.setattr(dd, "_settled_canonical_by_market", _boom)
    report = _emit(distill_env)
    assert report["drop_reasons"].get("trader_db_read_error") == 2
    assert report["consumed"] == []
    assert not (distill_env["registry_root"] / "domain-distill-state.json").exists()


def test_legacy_v2_watermark_entries_freed_once(distill_env):
    state_file = distill_env["registry_root"] / "domain-distill-state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(
            {
                "version": 1,
                "consumed": {
                    MARKET: {
                        "at": "2026-10-01T21:40:00+00:00",
                        "outcome": (
                            "dropped_permanent:resolved_but_no_v2_sample"
                        ),
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    report = _emit(distill_env)
    # MARKET freed from the legacy watermark → re-enters the pool
    # (here it drops as an LLM-parse failure, i.e. it was PROCESSED —
    # not silently drained as consumed)
    assert MARKET not in json.loads(
        state_file.read_text(encoding="utf-8")
    )["consumed"]
    assert MARKET not in report["consumed"]
    assert MARKET in {
        d["market_id"] for d in report["drops"]
    } or report["candidates"] >= 1
    # the fresh permanent drop (4444444) is absorbed as usual
    assert "4444444" in report["consumed"]


def test_audit_does_not_persist_watermark_migration(distill_env):
    state_file = distill_env["registry_root"] / "domain-distill-state.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(
            {
                "version": 1,
                "consumed": {
                    MARKET: {
                        "at": "2026-10-01T21:40:00+00:00",
                        "outcome": (
                            "dropped_permanent:resolved_but_no_v2_sample"
                        ),
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    report = _emit(distill_env, audit=True)
    assert report["dry_run"] is True
    # audit never writes: legacy bytes untouched
    assert (
        json.loads(state_file.read_text(encoding="utf-8"))["consumed"][MARKET][
            "outcome"
        ]
        == "dropped_permanent:resolved_but_no_v2_sample"
    )
