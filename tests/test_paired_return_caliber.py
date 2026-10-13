"""Regression tests for paired-evaluator return-caliber normalization.

Issue #389 (PR-A follow-up): decision_return_per_share is written by two
producers with different semantics:

- scripts/paper_settle.py  (payload paper_trading=1)  -> payout per share
  (win=1.0 / loss=0.0, no cost), regardless of execution_status;
- trader/settlement.py     (payload not_cash_pnl=1)   -> net per share
  (win=1-limit_price / loss=-limit_price), including rows written with
  execution_status='paper_settled' when paper_only=True with fills.

Production shape (V1.2 exp-15f3006fc38d8a6b, 111 paired rows):
baseline = 49 payout-writer rows (29 wins, sum 29.00)
         + 20 settlement/paper_settled net rows (13 wins, sum 0.20)
         + 42 settlement/not_executed net rows (29 wins, sum 1.85)
shadow   = 111 settlement/not_executed net rows (71 wins, sum 0.09)

These tests verify that mixed-writer cohorts become comparable under the
read-only net normalization, that raw values are preserved untouched, and
that realized_pnl (cash caliber) is never derived from decision returns.
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

from trader.paired_evaluator import (
    PairRow,
    WRITER_CONFLICT,
    WRITER_NET_PER_SHARE,
    WRITER_PAYOUT_PER_SHARE,
    WRITER_UNKNOWN,
    compute_group_metrics,
    infer_writer_semantics,
    load_paired_rows,
    normalized_net_return,
)


def _row(
    *,
    hit: int,
    recorded: str,
    limit_price: str | None,
    semantics: str,
) -> PairRow:
    return PairRow(
        pair_key=f"test:{semantics}",
        market_id="m1",
        decision_phase="T2",
        research_id="r1",
        market_snapshot_id=1,
        league="epl",
        baseline_strategy_id=1,
        shadow_strategy_id=2,
        baseline_decision_hit=hit,
        shadow_decision_hit=hit,
        baseline_decision_return=Decimal(recorded),
        shadow_decision_return=Decimal(recorded),
        baseline_writer_semantics=semantics,
        shadow_writer_semantics=WRITER_NET_PER_SHARE,
        baseline_decision_return_normalized=normalized_net_return(
            hit=hit,
            limit_price=(
                None if limit_price is None else Decimal(limit_price)
            ),
            as_recorded=Decimal(recorded),
            semantics=semantics,
        ),
        shadow_decision_return_normalized=normalized_net_return(
            hit=hit,
            limit_price=(
                None if limit_price is None else Decimal(limit_price)
            ),
            as_recorded=Decimal(recorded),
            semantics=WRITER_NET_PER_SHARE,
        ),
        baseline_execution_status="paper_settled",
        shadow_execution_status="not_executed",
        baseline_realized_pnl=None,
        baseline_executed_cost=None,
        baseline_risk_budget_multiplier=Decimal("1"),
        shadow_risk_budget_multiplier=Decimal("1"),
        created_at="2026-09-12T00:00:00Z",
        resolved_at="2026-09-13T00:00:00Z",
    )


# ── Unit: writer inference and normalization ────────────────────────────


def test_writer_inference_from_payload_provenance() -> None:
    assert infer_writer_semantics('{"paper_trading": true, "side": "BUY"}') == (
        WRITER_PAYOUT_PER_SHARE
    )
    assert infer_writer_semantics('{"not_cash_pnl": true}') == (
        WRITER_NET_PER_SHARE
    )
    # execution_status alone is NOT used: paper_settled with not_cash_pnl
    # provenance is still the settlement.py net writer.
    assert infer_writer_semantics('{"not_cash_pnl": true, "paper": 1}') == (
        WRITER_NET_PER_SHARE
    )
    assert infer_writer_semantics(None) == WRITER_UNKNOWN
    assert infer_writer_semantics("not-json") == WRITER_UNKNOWN
    assert infer_writer_semantics("{}") == WRITER_UNKNOWN
    # malformed JSON that parses to non-dict must not raise
    assert infer_writer_semantics("[]") == WRITER_UNKNOWN
    assert infer_writer_semantics("null") == WRITER_UNKNOWN
    assert infer_writer_semantics('"text"') == WRITER_UNKNOWN
    assert infer_writer_semantics("123") == WRITER_UNKNOWN
    # conflicting provenance: both flags -> conflict, never guess a writer
    assert infer_writer_semantics(
        '{"paper_trading": true, "not_cash_pnl": true}'
    ) == WRITER_CONFLICT


def test_payout_writer_rows_are_recomputed_to_net() -> None:
    # win @ 0.94 -> 1 - 0.94 = 0.06 (not 1.0)
    r = normalized_net_return(
        hit=1, limit_price=Decimal("0.94"),
        as_recorded=Decimal("1.0"), semantics=WRITER_PAYOUT_PER_SHARE,
    )
    assert r == Decimal("0.06")
    # loss @ 0.94 -> -0.94 (not 0.0)
    r = normalized_net_return(
        hit=0, limit_price=Decimal("0.94"),
        as_recorded=Decimal("0"), semantics=WRITER_PAYOUT_PER_SHARE,
    )
    assert r == Decimal("-0.94")
    # missing limit_price -> None: the raw 1.0 may be a payout figure and
    # must NOT leak into net statistics (fail closed, no fabrication)
    r = normalized_net_return(
        hit=1, limit_price=None,
        as_recorded=Decimal("1.0"), semantics=WRITER_PAYOUT_PER_SHARE,
    )
    assert r is None
    # invalid limit prices -> None (non-finite, out of range)
    for bad in ("NaN", "0", "1", "1.5", "-0.1"):
        r = normalized_net_return(
            hit=1, limit_price=Decimal(bad) if bad != "NaN" else Decimal("NaN"),
            as_recorded=Decimal("1.0"), semantics=WRITER_PAYOUT_PER_SHARE,
        )
        assert r is None, bad


def test_net_writer_rows_pass_through_unchanged() -> None:
    for hit, lp, recorded in ((1, "0.10", "0.90"), (0, "0.10", "-0.10")):
        r = normalized_net_return(
            hit=hit, limit_price=Decimal(lp),
            as_recorded=Decimal(recorded), semantics=WRITER_NET_PER_SHARE,
        )
        assert r == Decimal(recorded)


def test_unknown_and_conflict_semantics_fail_closed() -> None:
    # unknown provenance: as-recorded value may be payout (1/0) — must be
    # excluded from net statistics entirely
    for sem in (WRITER_UNKNOWN, WRITER_CONFLICT):
        r = normalized_net_return(
            hit=1, limit_price=Decimal("0.5"),
            as_recorded=Decimal("1.0"), semantics=sem,
        )
        assert r is None, sem


# ── Integration: 49/20/42 producer-split regression on a fixture DB ─────


def _build_caliber_db(tmp_path: Path) -> Path:
    """Fixture mirroring the production V1.2 paired shape (scaled 1/3)."""
    db = tmp_path / "trader.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE strategy_definitions (
          id INTEGER PRIMARY KEY, strategy_key TEXT, version TEXT,
          lifecycle TEXT, payload_schema_version INTEGER,
          parameters_json TEXT, code_revision TEXT, created_at TEXT,
          UNIQUE(strategy_key, version));
        CREATE TABLE strategies (
          id INTEGER PRIMARY KEY, market_id TEXT, decision_phase TEXT,
          research_id TEXT, market_snapshot_id INTEGER,
          strategy_definition_id INTEGER, payload_json TEXT,
          created_at TEXT);
        CREATE TABLE strategy_results (
          strategy_id INTEGER PRIMARY KEY, market_id TEXT, resolved_at TEXT,
          winning_outcome TEXT, decision_hit INTEGER,
          decision_return_per_share TEXT, execution_status TEXT,
          executed_shares TEXT, executed_cost TEXT, fee_amount TEXT,
          payout TEXT, realized_pnl TEXT, payload_json TEXT);
        CREATE TABLE market_resolutions (market_id TEXT PRIMARY KEY);
        CREATE TABLE research_runs (id INTEGER PRIMARY KEY);
        CREATE TABLE markets (market_id TEXT PRIMARY KEY, league TEXT);
        """
    )
    conn.execute(
        "INSERT INTO strategy_definitions VALUES (4,'football_1x2_bounded_loss',"
        "'1.1.1','live',1,'{}','sha','2026-08-28T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO strategy_definitions VALUES (7,'football_1x2_bounded_loss',"
        "'1.2.0','shadow',1,'{}','sha','2026-09-12T00:00:00Z')"
    )

    # Cohorts (baseline writer mix): 16 payout + 7 settlement/paper_settled
    # + 14 settlement/not_executed  (~ production 49/20/42 scaled by ~1/3).
    # limit prices chosen so payout-writer recomputation differs from 1/0.
    cohorts = (
        # (count, hits, writer, baseline_status, limit_price)
        (16, 9, WRITER_PAYOUT_PER_SHARE, "paper_settled", "0.85"),
        (7, 4, WRITER_NET_PER_SHARE, "paper_settled", "0.85"),
        (14, 9, WRITER_NET_PER_SHARE, "not_executed", "0.85"),
    )
    sid = 0
    mid = 0
    for count, hits, writer, status, lp in cohorts:
        for i in range(count):
            mid += 1
            hit = 1 if i < hits else 0
            market = f"m{mid}"
            if writer == WRITER_PAYOUT_PER_SHARE:
                b_ret = "1.0" if hit else "0.0"
                b_result_payload = '{"paper_trading": true, "bet_hit": %d}' % hit
            else:
                b_ret = (
                    str(Decimal("1") - Decimal(lp)) if hit
                    else "-" + lp
                )
                b_result_payload = '{"not_cash_pnl": true}'
            sid += 1
            conn.execute(
                "INSERT INTO strategies VALUES (?,'m%d','T2',1,1,4,?,"
                "'2026-09-12T00:00:00Z')" % mid,
                (sid, '{"limit_price": "%s", "risk_budget_multiplier": "1"}' % lp),
            )
            sql = (
                "INSERT INTO strategy_results VALUES "
                "(?,'m{0}','2026-09-13T00:00:00Z','home',?,?,'{1}',"
                "'1','0.85','0',NULL,NULL,?)".format(mid, status)
            )
            conn.execute(sql, (sid, hit, b_ret, b_result_payload))
            # shadow row: always settlement.py net writer, not_executed
            sid += 1
            s_ret = str(Decimal("1") - Decimal(lp)) if hit else "-" + lp
            conn.execute(
                "INSERT INTO strategies VALUES (?,'m%d','T2',1,1,7,?,"
                "'2026-09-12T00:00:00Z')" % mid,
                (sid, '{"limit_price": "%s", "risk_budget_multiplier": "1"}' % lp),
            )
            conn.execute(
                "INSERT INTO strategy_results VALUES "
                "(?,'m%d','2026-09-13T00:00:00Z','home',?,?,'not_executed',"
                "NULL,NULL,'0',NULL,NULL,'{\"not_cash_pnl\": true}')",
                (sid, hit, s_ret),
            )
            conn.execute(
                "INSERT INTO markets VALUES (?,'epl')", (market,)
            )
            conn.execute(
                "INSERT INTO market_resolutions VALUES (?)", (market,)
            )
    conn.execute("INSERT INTO research_runs VALUES (1)")
    conn.commit()
    conn.close()
    return db


def test_49_20_42_mixed_writer_cohorts_are_comparable(tmp_path: Path) -> None:
    db = _build_caliber_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows, unpaired_b, unpaired_s = load_paired_rows(
        conn, "football_1x2_bounded_loss", "1.1.1", "1.2.0"
    )
    assert (unpaired_b, unpaired_s) == (0, 0)
    assert len(rows) == 37  # 16 + 7 + 14

    by_sem = {}
    for r in rows:
        by_sem.setdefault(r.baseline_writer_semantics, []).append(r)
    assert len(by_sem[WRITER_PAYOUT_PER_SHARE]) == 16
    assert len(by_sem[WRITER_NET_PER_SHARE]) == 21  # 7 + 14

    # Producer x status matrix matches the declared 16/7/14 cohorts:
    # 16 payout-writer/paper_settled + 7 net-writer/paper_settled
    # + 14 net-writer/not_executed (execution_status is NOT the writer
    # discriminator; this asserts the fixture really mirrors production).
    matrix = {}
    for r in rows:
        matrix[(r.baseline_writer_semantics, r.baseline_execution_status)] = (
            matrix.get(
                (r.baseline_writer_semantics, r.baseline_execution_status), 0
            ) + 1
        )
    assert matrix == {
        (WRITER_PAYOUT_PER_SHARE, "paper_settled"): 16,
        (WRITER_NET_PER_SHARE, "paper_settled"): 7,
        (WRITER_NET_PER_SHARE, "not_executed"): 14,
    }

    # Raw as-recorded sums reproduce the mixed-writer artifact:
    #   payout cohort:      9 wins  -> 9*1.0                =  9.00
    #   settlement settled: 4 hits  -> 4*0.15 - 3*0.85      = -1.95
    #   settlement notexec: 9 hits  -> 9*0.15 - 5*0.85      = -2.90
    raw_sum = sum(r.baseline_decision_return for r in rows)
    assert raw_sum == Decimal("4.15")

    # ...while normalized sums are producer-invariant: every row contributes
    # 1-lp on hit / -lp on miss regardless of writer, so baseline normalized
    # total == shadow normalized total when hits coincide.
    norm_b = sum(r.baseline_decision_return_normalized for r in rows)
    norm_s = sum(r.shadow_decision_return_normalized for r in rows)
    assert norm_b == norm_s
    metrics = compute_group_metrics(rows)
    assert metrics is not None
    assert metrics.delta_cumulative_return == 0.0
    assert metrics.baseline_hit_rate == metrics.shadow_hit_rate

    # Raw values are preserved untouched on every row.
    for r in rows:
        if r.baseline_writer_semantics == WRITER_PAYOUT_PER_SHARE:
            assert r.baseline_decision_return in (Decimal("1.0"), Decimal("0.0"))
            assert r.baseline_decision_return_normalized != r.baseline_decision_return


def test_raw_fixture_sums_match_artifact_math(tmp_path: Path) -> None:
    """Explicit arithmetic: mixed raw sum vs normalized sum."""
    db = _build_caliber_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows, _, _ = load_paired_rows(
        conn, "football_1x2_bounded_loss", "1.1.1", "1.2.0"
    )
    lp = Decimal("0.85")
    wins = 22  # 9 + 4 + 9
    n = len(rows)
    raw = sum(r.baseline_decision_return for r in rows)
    # payout cohort: 9 wins -> 9.0; settlement cohorts use net already
    expected_raw = Decimal(9) + (
        Decimal(4) * (Decimal(1) - lp) - Decimal(3) * lp
    ) + (
        Decimal(9) * (Decimal(1) - lp) - Decimal(5) * lp
    )
    assert raw == expected_raw
    norm = sum(r.baseline_decision_return_normalized for r in rows)
    expected_norm = Decimal(wins) * (Decimal(1) - lp) - Decimal(n - wins) * lp
    assert norm == expected_norm
    assert norm != raw  # the artifact is real and the fix removes it

# ── Final rework: JSON serialization contract + boundary semantics ─────
# These use the full-schema builder from test_paired_evaluator because
# evaluate_paired() runs extra lineage/snapshot validation queries.


def _full_db(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "test_paired_evaluator",
        Path(__file__).parent / "test_paired_evaluator.py",
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod._build_test_db(tmp_path)


def _paired_base_row(db) -> int:
    """Rowid of one strategy_results row whose baseline strategy has a shadow
    partner on the same market (caliber_total counts pairs, not raw rows)."""
    import sqlite3
    conn = sqlite3.connect(db)
    rid = conn.execute(
        "SELECT sr.rowid FROM strategy_results sr "
        "JOIN strategies s ON sr.strategy_id=s.id "
        "JOIN strategy_definitions d ON s.strategy_definition_id=d.id "
        "JOIN strategies s2 ON s2.market_id=s.market_id "
        "JOIN strategy_definitions d2 ON s2.strategy_definition_id=d2.id "
        "WHERE d.version='1.1.1' AND d2.version='1.2.0' LIMIT 1"
    ).fetchone()[0]
    conn.close()
    return rid


def test_to_dict_serializes_caliber_fields(tmp_path) -> None:
    """evaluate_paired(...).to_dict()['overall'] must carry the caliber
    denominators/reasons/coverage — downstream agents read the JSON, not
    the dataclass (review BLOCKER)."""
    from trader.paired_evaluator import evaluate_paired, build_evidence_bundle
    db = _full_db(tmp_path)
    ev = evaluate_paired(str(db), "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    d = ev.to_dict()["overall"]
    assert d["caliber_total"] == ev.pair_count
    assert d["caliber_valid"] == d["caliber_total"]
    assert d["caliber_invalid"] == 0
    assert d["caliber_invalid_reasons"] == []
    assert d["caliber_coverage"] == 1.0
    assert d["metrics_status"] == "ok"
    bundle = build_evidence_bundle(ev)
    ob = bundle.to_dict()["paired_metrics"]["overall"]
    assert ob["caliber_total"] == d["caliber_total"]
    assert ob["caliber_valid"] == d["caliber_valid"]
    assert ob["metrics_status"] == "ok"


def test_partial_invalid_serializes_denominators(tmp_path) -> None:
    import sqlite3
    from trader.paired_evaluator import evaluate_paired
    db = _full_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE strategy_results SET payload_json='{}' WHERE rowid=?",
        (_paired_base_row(db),)
    )
    conn.commit(); conn.close()
    ev = evaluate_paired(str(db), "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    d = ev.to_dict()["overall"]
    total = ev.pair_count
    assert d["caliber_total"] == total
    assert d["caliber_invalid"] == 1
    assert d["caliber_valid"] == total - 1
    assert d["caliber_invalid_reasons"] == ["unknown_semantics:1"]
    assert round(d["caliber_coverage"], 6) == round((total - 1) / total, 6)
    assert d["metrics_status"] == "ok"
    assert any("return_caliber_incomplete" in g for g in ev.to_dict()["evidence_gaps"])


def test_all_invalid_reports_unavailable_not_zero(tmp_path) -> None:
    """0/N valid must never present unknown returns as zero returns: the
    JSON carries metrics_status='unavailable' + caliber_valid=0 so no
    downstream consumer can mistake placeholders for real 0.0 returns."""
    import sqlite3
    from trader.paired_evaluator import evaluate_paired
    db = _full_db(tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE strategy_results SET payload_json='{}'")
    conn.commit(); conn.close()
    ev = evaluate_paired(str(db), "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    d = ev.to_dict()["overall"]
    total = ev.pair_count
    assert d["caliber_valid"] == 0
    assert d["caliber_invalid"] == total
    assert d["metrics_status"] == "unavailable"
    assert d["caliber_coverage"] == 0.0
    assert ev.pair_count == total
    assert d["sample_count"] == 0


def test_empty_pair_set_reports_unavailable(tmp_path) -> None:
    """Review final: a true 0/0 empty pair set must serialize
    metrics_status='unavailable' (not 'ok' with zero returns) end-to-end,
    and the gate must HOLD."""
    import sqlite3
    from trader.paired_evaluator import evaluate_paired, build_evidence_bundle
    from trader.paired_promotion_gate import evaluate_paired_promotion_gate
    db = _full_db(tmp_path)
    # delete all SHADOW results -> zero paired rows remain
    conn = sqlite3.connect(db)
    conn.execute(
        "DELETE FROM strategy_results WHERE strategy_id IN "
        "(SELECT s.id FROM strategies s JOIN strategy_definitions d "
        "ON s.strategy_definition_id=d.id WHERE d.version='1.2.0')"
    )
    conn.commit(); conn.close()
    ev = evaluate_paired(str(db), "football_1x2_bounded_loss", "1.1.1", "1.2.0")
    assert ev.pair_count == 0
    d = ev.to_dict()["overall"]
    assert d["sample_count"] == 0
    assert d["caliber_total"] == 0 and d["caliber_valid"] == 0
    assert d["caliber_invalid"] == 0
    assert d["caliber_coverage"] is None
    assert d["metrics_status"] == "unavailable"
    ob = build_evidence_bundle(ev).to_dict()["paired_metrics"]["overall"]
    assert ob["metrics_status"] == "unavailable"
    gate = evaluate_paired_promotion_gate(ev)
    assert gate.outcome == "HOLD"
