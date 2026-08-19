"""Issue #52 regression: paper settlement write idempotency.

Issue #52 asks the finalize path to be safe under repeat/retry execution
(the 8/14 restart + manual rerun pattern). The settlement side of that
contract lives in scripts/paper_settle.py:

- ``strategy_results.strategy_id`` is the PRIMARY KEY (trader/schema.sql),
- ``settle_paper_order`` writes via ``ON CONFLICT(strategy_id) DO UPDATE``
  (upsert in place, never a second row),
- the auto-batch selector only picks PAPER orders whose strategy has no
  strategy_result yet (``sr.strategy_id IS NULL``).

These tests exercise the real production path — the real schema.sql, the
real seed shapes used across the suite, and the real ``main()`` entry
point — and lock the invariant: running the settlement again (auto or
manual retry) must not create duplicate rows or change settled outcomes.

Scope note: duplicate strategy_results for superseded strategy variants
of the same market are issue #45's cleanup domain and intentionally not
asserted here.
"""

import json
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.paper_settle import main as paper_settle_main  # noqa: E402

SCHEMA = (PROJECT_ROOT / "trader" / "schema.sql").read_text(encoding="utf-8")

NOW_ISO = "2026-08-19T12:00:00Z"


def _make_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "trader.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.close()
    return db_path


def _seed_market(conn: sqlite3.Connection, market_id: str = "m1") -> None:
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, 'e1', 'epl', 'Home vs Away', '2026-08-18T18:00:00Z',
                  '90 minutes', 1, 0, '{}')
        """,
        (market_id,),
    )


def _seed_strategy(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str = "m1",
    covered: str = "home",
) -> None:
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)"
        " VALUES (?, ?, 'T24', ?, '{}')",
        (f"r-{strategy_id}", market_id, NOW_ISO),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json
        ) VALUES (?, ?, ?, 'conservative', 0, 'executed',
                  '2026-08-20T00:00:00Z', ?)
        """,
        (
            strategy_id,
            f"r-{strategy_id}",
            market_id,
            json.dumps({"covered_outcomes": [covered], "side": "BUY"}),
        ),
    )


def _seed_paper_order(
    conn: sqlite3.Connection,
    order_id: int,
    strategy_id: str,
    remote_order_id: str,
    price: str = "0.60",
    size: str = "8",
) -> None:
    conn.execute(
        """
        INSERT INTO orders(
            id, idempotency_key, strategy_id, remote_order_id, status,
            created_at, updated_at, payload_json
        ) VALUES (?, ?, ?, ?, 'PAPER', ?, ?, ?)
        """,
        (
            order_id,
            f"paper-key-{order_id}",
            strategy_id,
            remote_order_id,
            NOW_ISO,
            NOW_ISO,
            json.dumps({"side": "BUY", "limit_price": price, "size": size}),
        ),
    )


def _seed_resolution(
    conn: sqlite3.Connection,
    market_id: str = "m1",
    winning_outcome: str = "home",
) -> None:
    conn.execute(
        """
        INSERT INTO market_resolutions(
            market_id, resolved_at, winning_outcome, source, payload_json
        ) VALUES (?, ?, ?, 'gamma', '{}')
        """,
        (market_id, "2026-08-19T10:00:00Z", winning_outcome),
    )


def _run_main(db_path: Path, monkeypatch, *extra: str) -> str:
    import contextlib
    import io

    argv = ["paper_settle.py", "--db", str(db_path), *extra]
    monkeypatch.setattr(sys, "argv", argv)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        paper_settle_main()
    return out.getvalue()


def _result_rows(db_path: Path) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(
            "SELECT strategy_id, market_id, winning_outcome, decision_hit,"
            " executed_cost, payout, realized_pnl, execution_status"
            " FROM strategy_results ORDER BY strategy_id"
        ).fetchall()
    finally:
        conn.close()


def test_auto_settle_rerun_is_idempotent(tmp_path, monkeypatch) -> None:
    """Repeat auto-batch execution: first run settles, rerun finds nothing,
    no duplicate rows, settled values untouched."""
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _seed_paper_order(conn, 1, "s1", "paper-1")
    _seed_resolution(conn, winning_outcome="home")
    conn.commit()
    conn.close()

    first = _run_main(db_path, monkeypatch)
    assert "Settled 1/1" in first
    rows_after_first = _result_rows(db_path)
    assert len(rows_after_first) == 1
    row = rows_after_first[0]
    assert row[0] == "s1"
    assert row[3] == 1  # covered home, winner home → hit
    assert row[7] == "paper_settled"

    # Retry (the restart + manual rerun pattern from the incident).
    second = _run_main(db_path, monkeypatch)
    assert "No unsettled paper orders found" in second
    assert _result_rows(db_path) == rows_after_first


def test_auto_settle_two_paper_orders_one_strategy_single_result(
    tmp_path, monkeypatch
) -> None:
    """A strategy with several PAPER order rows settles exactly once —
    the strategy_results PK keeps one row per strategy, never per order."""
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _seed_paper_order(conn, 1, "s1", "paper-1", price="0.60", size="8")
    _seed_paper_order(conn, 2, "s1", "paper-2", price="0.55", size="4")
    _seed_resolution(conn, winning_outcome="away")
    conn.commit()
    conn.close()

    out = _run_main(db_path, monkeypatch)
    assert "Settled" in out
    rows = _result_rows(db_path)
    assert len(rows) == 1
    assert rows[0][3] == 0  # covered home, winner away → miss

    rerun = _run_main(db_path, monkeypatch)
    assert "No unsettled paper orders found" in rerun
    assert _result_rows(db_path) == rows


def test_manual_settle_retry_upserts_in_place(tmp_path, monkeypatch) -> None:
    """The --strategy manual path (used by operator catch-up runs) is a
    PK upsert: retrying with the same outcome keeps a single row and the
    settled PnL stable."""
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _seed_paper_order(conn, 1, "s1", "paper-1", price="0.60", size="8")
    conn.commit()
    conn.close()

    args = ("--strategy", "s1", "--market", "m1", "--outcome", "home")
    first = _run_main(db_path, monkeypatch, *args)
    assert "Settled: s1" in first
    rows_after_first = _result_rows(db_path)
    assert len(rows_after_first) == 1

    second = _run_main(db_path, monkeypatch, *args)
    assert "Settled: s1" in second
    rows_after_second = _result_rows(db_path)
    assert len(rows_after_second) == 1
    assert rows_after_second == rows_after_first


def test_auto_settle_partial_progress_retry_settles_remaining(
    tmp_path, monkeypatch
) -> None:
    """Interrupted-batch retry shape: one strategy already settled, a
    second one resolves later — the next run settles only the newcomer
    and never duplicates the first."""
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _seed_paper_order(conn, 1, "s1", "paper-1")
    _seed_resolution(conn, winning_outcome="home")
    conn.commit()
    conn.close()

    first = _run_main(db_path, monkeypatch)
    assert "Settled 1/1" in first
    settled_first = _result_rows(db_path)

    # A second market/strategy resolves after the first batch ran.
    conn = sqlite3.connect(db_path)
    _seed_market(conn, "m2")
    _seed_strategy(conn, "s2", market_id="m2", covered="away")
    _seed_paper_order(conn, 2, "s2", "paper-2")
    _seed_resolution(conn, "m2", winning_outcome="home")
    conn.commit()
    conn.close()

    retry = _run_main(db_path, monkeypatch)
    assert "Settled 1/1" in retry
    rows = _result_rows(db_path)
    assert len(rows) == 2
    assert rows[0] == settled_first[0]  # s1 untouched by the retry
    assert rows[1][0] == "s2"
    assert rows[1][3] == 0  # covered away, winner home → miss
