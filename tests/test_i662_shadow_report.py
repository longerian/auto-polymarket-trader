"""#662 tests: the live-gate shadow settlement + same-match comparison
report (scripts/live_gate_shadow_report.py)."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.football import live_gate as lg  # noqa: E402
from trader.ledgers import LedgerStore  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "live_gate_shadow_report",
        PROJECT_ROOT / "scripts" / "live_gate_shadow_report.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def report_mod():
    return _load_script()


EPOCH = "2026-12-10T00:00:00+00:00"
NOW = "2026-12-10T19:45:00+00:00"


def _seed_trader_db(path: Path):
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE strategies (
            id TEXT PRIMARY KEY, research_id TEXT, market_id TEXT,
            mode TEXT, is_baseline INTEGER, status TEXT, valid_until TEXT,
            payload_json TEXT, strategy_definition_id TEXT,
            market_snapshot_id INTEGER, decision_phase TEXT,
            payload_schema_version TEXT, definition_lifecycle TEXT,
            parameters_json TEXT, code_revision TEXT, created_at TEXT
        );
        CREATE TABLE strategy_results (
            strategy_id TEXT, market_id TEXT, resolved_at TEXT,
            winning_outcome TEXT, decision_hit INTEGER,
            decision_return_per_share TEXT, execution_status TEXT,
            executed_shares TEXT, executed_cost TEXT, fee_amount TEXT,
            payout TEXT, realized_pnl TEXT, payload_json TEXT
        );
        CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY, resolved_at TEXT,
            winning_outcome TEXT, source TEXT, payload_json TEXT
        );
        """
    )
    conn.commit()
    return conn


def _t2_strategy_row(
    conn, *, market_id, strategy_id, covered, hit, return_per_share,
    winning, created_at="2026-12-10T18:30:00+00:00",
):
    conn.execute(
        "INSERT INTO strategies (id, market_id, decision_phase, "
        "payload_json, created_at) VALUES (?, ?, 'T2', ?, ?)",
        (
            strategy_id,
            market_id,
            json.dumps({"covered_outcomes": [covered]}),
            created_at,
        ),
    )
    conn.execute(
        "INSERT INTO strategy_results (strategy_id, market_id, "
        "winning_outcome, decision_hit, decision_return_per_share, "
        "execution_status) VALUES (?, ?, ?, ?, ?, 'not_executed')",
        (strategy_id, market_id, winning, 1 if hit else 0, return_per_share),
    )
    conn.commit()


def _decision(
    fixture_id, action, *, decided_at=NOW, attempt_delta="-0.25",
    source=lg.RULE_ENGINE_SOURCE,
):
    return lg.LiveGateDecision(
        fixture_id=fixture_id,
        decided_at=decided_at,
        kickoff_at=f"2026-12-10T20:20:00+00:00",
        competition_id="eng.1",
        baseline_at="2026-12-09T20:30:00+00:00",
        action=action,
        reason="test",
        data_gaps=(),
        confidence_delta=attempt_delta,
        executed_price_hint=None,
        triggered_conditions=(),
        source=source,
    )


def _record(store, fixture_id, action, *, market_id=None, decided_at=NOW,
            confidence_delta="-0.25", source=lg.RULE_ENGINE_SOURCE,
            delta_extra=None):
    delta = {
        "fixture_id": fixture_id,
        "kickoff_at": "2026-12-10T20:20:00+00:00",
        "decision_at": decided_at,
        "baseline_at": "2026-12-09T20:30:00+00:00",
        "data_gaps": [],
    }
    if delta_extra:
        delta.update(delta_extra)
    decision = _decision(
        fixture_id, action, decided_at=decided_at,
        attempt_delta=confidence_delta, source=source,
    )
    return lg.record_live_gate_decision(
        store, delta=delta, decision=decision, market_id=market_id
    )


def test_settlement_from_market_resolutions(tmp_path, report_mod):
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(store, "fx-a", "confirm", market_id="70001")
    trader = _seed_trader_db(tmp_path / "trader.db")
    trader.execute(
        "INSERT INTO market_resolutions (market_id, resolved_at, "
        "winning_outcome) VALUES ('70001', '2026-12-10T22:00:00+00:00', "
        "'home')"
    )
    trader.commit()
    conn = report_mod._open_trader_readonly(tmp_path / "trader.db")
    settled = report_mod.settle_ledger(store, conn)
    conn.close()
    assert settled == 1
    row = store.live_gate_records(fixture_id="fx-a")[0]
    assert row["settled_outcome"] == "home"
    # idempotent second pass
    conn = report_mod._open_trader_readonly(tmp_path / "trader.db")
    assert report_mod.settle_ledger(store, conn) == 0
    conn.close()


def test_comparison_cohort_and_incremental_stats(tmp_path, report_mod):
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    trader_conn = _seed_trader_db(tmp_path / "trader.db")
    # fixture A: T-2 HIT, live gate confirm -> factor 1, incremental 0
    _t2_strategy_row(
        trader_conn, market_id="70001", strategy_id="s-a",
        covered="home", hit=1, return_per_share="0.45", winning="home",
    )
    _record(store, "fx-a", "confirm", market_id="70001",
            confidence_delta="0")
    # fixture B: T-2 MISS, live gate downgrade (rule engine, -0.25)
    # -> factor 0.75, shadow loses less: incremental = -(-0.55)*0.25
    _t2_strategy_row(
        trader_conn, market_id="70002", strategy_id="s-b",
        covered="away", hit=0, return_per_share="-0.55", winning="home",
    )
    _record(store, "fx-b", "downgrade", market_id="70002",
            confidence_delta="-0.25")
    # fixture C: system-failure abstain -> counted, excluded from P&L
    _t2_strategy_row(
        trader_conn, market_id="70003", strategy_id="s-c",
        covered="draw", hit=0, return_per_share="-0.30", winning="home",
    )
    _record(store, "fx-c", "abstain", market_id="70003",
            confidence_delta="-1")
    # fixture D: pre-epoch row -> excluded from cohort
    _t2_strategy_row(
        trader_conn, market_id="70004", strategy_id="s-d",
        covered="home", hit=1, return_per_share="0.40", winning="home",
    )
    _record(store, "fx-d", "confirm", market_id="70004",
            decided_at="2026-12-09T19:45:00+00:00", confidence_delta="0")
    # fixture E: no market bound -> unmatched
    _record(store, "fx-e", "confirm")
    trader_conn.commit()

    conn = report_mod._open_trader_readonly(tmp_path / "trader.db")
    report = report_mod.build_report(store, conn, epoch=EPOCH)
    conn.close()

    assert report["cohort_n"] == 3  # a, b, c (d pre-epoch, e unmatched)
    assert report["pre_epoch_n"] == 1
    assert report["compared_n"] == 2  # abstain excluded from P&L
    assert report["abstain_n"] == 1
    by_fixture = {row["fixture_id"]: row for row in report["rows"]}
    a = by_fixture["fx-a"]
    assert a["stake_factor"] == "1"
    assert a["incremental_per_share"] == "0.00"
    b = by_fixture["fx-b"]
    assert b["stake_factor"] == "0.75"
    assert Decimal(b["shadow_return_per_share"]) == Decimal("-0.4125")
    assert Decimal(b["incremental_per_share"]) == Decimal("0.1375")
    assert "shadow_return_per_share" not in by_fixture["fx-c"]
    pnl = report["pnl_per_share"]
    assert pnl["on_t2_hit"]["n"] == 1
    assert pnl["on_t2_miss"]["n"] == 1
    assert Decimal(pnl["incremental_sum"]) == Decimal("0.1375")
    assert len(report["unmatched"]) == 1
    assert report["unmatched"][0]["reason"] == "no_market_id"


def test_final_call_is_max_attempt(tmp_path, report_mod):
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    trader_conn = _seed_trader_db(tmp_path / "trader.db")
    _t2_strategy_row(
        trader_conn, market_id="70001", strategy_id="s-a",
        covered="home", hit=1, return_per_share="0.45", winning="home",
    )
    # same fixture, two window firings: attempt 1 confirm, attempt 2
    # downgrade — the FINAL call (attempt 2) is what the comparison uses
    _record(store, "fx-a", "confirm", market_id="70001",
            decided_at="2026-12-10T19:35:00+00:00", confidence_delta="0")
    _record(store, "fx-a", "downgrade", market_id="70001",
            decided_at="2026-12-10T19:45:00+00:00",
            confidence_delta="-0.25")
    trader_conn.commit()
    conn = report_mod._open_trader_readonly(tmp_path / "trader.db")
    report = report_mod.build_report(store, conn, epoch=EPOCH)
    conn.close()
    assert report["cohort_n"] == 1
    row = report["rows"][0]
    assert row["action"] == "downgrade"
    assert row["stake_factor"] == "0.75"


def test_preferred_t2_strategy_id_wins(tmp_path, report_mod):
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    trader_conn = _seed_trader_db(tmp_path / "trader.db")
    # two T-2 strategy versions on the same market; the newer 1_4_0
    # row would win by created_at, but the ledger row froze the 1_1_1
    # chain — the exact bound strategy wins the join
    _t2_strategy_row(
        trader_conn, market_id="70001", strategy_id="s-111",
        covered="home", hit=1, return_per_share="0.45", winning="home",
        created_at="2026-12-10T18:30:00+00:00",
    )
    _t2_strategy_row(
        trader_conn, market_id="70001", strategy_id="s-140",
        covered="home", hit=0, return_per_share="-0.40", winning="away",
        created_at="2026-12-10T18:40:00+00:00",
    )
    _record(
        store, "fx-a", "confirm", market_id="70001",
        confidence_delta="0",
        delta_extra={
            "t2_revision": {"strategy_id": "s-111",
                            "selected_best_ask": "0.55"}
        },
    )
    trader_conn.commit()
    conn = report_mod._open_trader_readonly(tmp_path / "trader.db")
    report = report_mod.build_report(store, conn, epoch=EPOCH)
    conn.close()
    assert report["rows"][0]["t2_strategy_id"] == "s-111"
    assert report["rows"][0]["t2_hit"] is True


def test_main_writes_report_json(tmp_path, report_mod, capsys):
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(store, "fx-a", "confirm", market_id="70001",
            confidence_delta="0")
    trader_conn = _seed_trader_db(tmp_path / "trader.db")
    _t2_strategy_row(
        trader_conn, market_id="70001", strategy_id="s-a",
        covered="draw", hit=0, return_per_share="-0.30", winning="draw",
    )
    trader_conn.execute(
        "INSERT INTO market_resolutions (market_id, resolved_at, "
        "winning_outcome) VALUES ('70001', '2026-12-10T22:00:00+00:00', "
        "'draw')"
    )
    trader_conn.commit()
    trader_conn.close()
    out = tmp_path / "reports" / "shadow.json"
    rc = report_mod.main(
        [
            "--ledgers-db", str(ledgers),
            "--trader-db", str(tmp_path / "trader.db"),
            "--out", str(out),
            "--epoch", EPOCH,
        ]
    )
    assert rc == 0
    assert "cohort_n=1" in capsys.readouterr().out
    payload = json.loads(out.read_text())
    assert payload["report"] == "live_gate_shadow"
    # settlement happened during the run
    assert store.live_gate_records(fixture_id="fx-a")[0][
        "settled_outcome"
    ] == "draw"


def test_stake_factor_clamps(report_mod):
    assert report_mod._stake_factor("confirm", "0") == Decimal("1")
    assert report_mod._stake_factor("downgrade", "-0.25") == Decimal("0.75")
    assert report_mod._stake_factor("downgrade", "-2") == Decimal("0")
    assert report_mod._stake_factor("confirm", "0.5") == Decimal("1")
    assert report_mod._stake_factor("downgrade", "garbage") == Decimal("1")
    assert report_mod._stake_factor("abstain", "-1") == Decimal("0")
