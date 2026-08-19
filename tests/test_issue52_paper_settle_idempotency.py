"""Issue #52 regression: paper settlement write idempotency.

Issue #52 asks the finalize path to be safe under repeat/retry execution
(the 8/14 restart + manual rerun pattern). The settlement side of that
contract lives in scripts/paper_settle.py:

- ``strategy_results.strategy_id`` is the PRIMARY KEY (trader/schema.sql),
- ``settle_paper_order`` writes via ``ON CONFLICT(strategy_id) DO UPDATE``
  (upsert in place, never a second row), and on conflict preserves the
  FIRST durable ``resolved_at`` (PR #69 review 4970493821 P1-2): reporting
  (trader/reporting.py) filters/orders strategy_results by ``resolved_at``
  and derives first_observed_at / last_observed_at from it, so a timestamp
  refresh on a same-input retry would move samples across report windows,
- the auto-batch selector only picks PAPER orders whose strategy has no
  strategy_result yet (``sr.strategy_id IS NULL``).

These tests exercise the real production path — the real schema.sql, the
real seed shapes used across the suite, and the real ``main()`` entry
point — and lock the invariant: running the settlement again (auto or
manual retry) must not create duplicate rows, change settled outcomes, or
refresh ``resolved_at`` on an already-durable settlement.

Scope note: duplicate strategy_results for superseded strategy variants
of the same market are issue #45's cleanup domain and intentionally not
asserted here.
"""

import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import scripts.paper_settle as paper_settle_module  # noqa: E402
from scripts.paper_settle import main as paper_settle_main  # noqa: E402

SCHEMA = (PROJECT_ROOT / "trader" / "schema.sql").read_text(encoding="utf-8")

NOW_ISO = "2026-08-19T12:00:00Z"


class _StepClock:
    """Deterministic ``datetime`` stand-in: every ``now()`` call returns a
    strictly later instant (one tick = one second).

    PR #69 review 4970493821 P1-2: the manual retry must not refresh the
    durable ``resolved_at`` even though production passes a fresh
    ``datetime.now()`` on every invocation — with a stepped clock the two
    runs provably see different wall times, so an accidental refresh
    cannot hide behind clock granularity.
    """

    def __init__(self) -> None:
        self._ticks = 0

    def now(self, tz=None) -> datetime:
        self._ticks += 1
        return (
            datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC)
            + timedelta(seconds=self._ticks)
        )


def _install_step_clock(monkeypatch) -> _StepClock:
    clock = _StepClock()
    monkeypatch.setattr(paper_settle_module, "datetime", clock)
    return clock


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


def _result_rows(db_path: Path) -> list[sqlite3.Row]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT strategy_id, market_id, winning_outcome, decision_hit,"
            " resolved_at, executed_cost, payout, realized_pnl,"
            " execution_status"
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
    assert row["strategy_id"] == "s1"
    assert row["decision_hit"] == 1  # covered home, winner home → hit
    assert row["execution_status"] == "paper_settled"

    # Retry (the restart + manual rerun pattern from the incident).
    second = _run_main(db_path, monkeypatch)
    assert "No unsettled paper orders found" in second
    assert _result_rows(db_path) == rows_after_first


def test_auto_settle_two_paper_orders_one_strategy_single_result(
    tmp_path, monkeypatch
) -> None:
    """Row-uniqueness under multiple PAPER order rows for one strategy.

    What this pins: the strategy_results PK leaves exactly ONE row per
    strategy, never one per order, and a rerun adds nothing. It does NOT
    claim the batch settles the strategy "exactly once": production
    iterates every unsettled PAPER order row, so the durable result
    fields reflect the last order's payload (last-write-wins, documented;
    per-order attribution is issue #45's domain) — decision_hit depends
    only on covered_outcomes vs winning_outcome, which are market-level
    and stable across those writes.
    """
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
    assert rows[0]["decision_hit"] == 0  # covered home, winner away → miss
    # One single order's economics, never a sum/double-count of both:
    # Decimal("8") * Decimal("0.60") == "4.80" (paper-1) or
    # Decimal("4") * Decimal("0.55") == "2.20" (paper-2).
    assert rows[0]["executed_cost"] in ("4.80", "2.20")

    rerun = _run_main(db_path, monkeypatch)
    assert "No unsettled paper orders found" in rerun
    assert _result_rows(db_path) == rows


def test_manual_settle_retry_preserves_durable_row_and_resolved_at(
    tmp_path, monkeypatch
) -> None:
    """The --strategy manual path (used by operator catch-up runs) is a
    strictly idempotent PK upsert: retrying with the same inputs keeps a
    single row, the settled PnL stable, and — review 4970493821 P1-2 —
    the FIRST durable resolved_at, even though each invocation computes
    a fresh ``datetime.now()`` (the stepped clock proves the retry sees
    a later wall time; reporting windows derive from resolved_at).
    """
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _seed_paper_order(conn, 1, "s1", "paper-1", price="0.60", size="8")
    conn.commit()
    conn.close()

    _install_step_clock(monkeypatch)
    args = ("--strategy", "s1", "--market", "m1", "--outcome", "home")
    first = _run_main(db_path, monkeypatch, *args)
    assert "Settled: s1" in first
    rows_after_first = _result_rows(db_path)
    assert len(rows_after_first) == 1
    # The insert path still stamps a fresh clock value (12:00:01).
    clock_first = datetime(
        2026, 8, 19, 12, 0, 1, tzinfo=UTC
    ).isoformat()
    assert rows_after_first[0]["resolved_at"] == clock_first

    second = _run_main(db_path, monkeypatch, *args)
    assert "Settled: s1" in second
    rows_after_second = _result_rows(db_path)
    assert len(rows_after_second) == 1
    # Same-input retry: byte-identical durable row including resolved_at,
    # despite the retry seeing a strictly later clock (12:00:02).
    assert rows_after_second == rows_after_first
    assert rows_after_second[0]["resolved_at"] == clock_first


def test_manual_settle_retry_with_corrected_outcome_updates_fields_keeps_resolved_at(
    tmp_path, monkeypatch
) -> None:
    """A DIFFERENT-input retry (operator correcting the winning outcome)
    still upserts the corrected result fields — the upsert path stays
    usable for corrections — but the first durable resolved_at is
    preserved: the settlement keeps its original observation window.
    """
    db_path = _make_db(tmp_path)
    conn = sqlite3.connect(db_path)
    _seed_market(conn)
    _seed_strategy(conn, "s1")
    _seed_paper_order(conn, 1, "s1", "paper-1", price="0.60", size="8")
    conn.commit()
    conn.close()

    _install_step_clock(monkeypatch)
    first = _run_main(
        db_path, monkeypatch, "--strategy", "s1", "--market", "m1",
        "--outcome", "home",
    )
    assert "Settled: s1" in first
    rows_after_first = _result_rows(db_path)
    assert rows_after_first[0]["decision_hit"] == 1  # hit
    first_resolved_at = rows_after_first[0]["resolved_at"]

    corrected = _run_main(
        db_path, monkeypatch, "--strategy", "s1", "--market", "m1",
        "--outcome", "away",
    )
    assert "Settled: s1" in corrected
    rows_after_correction = _result_rows(db_path)
    assert len(rows_after_correction) == 1
    assert rows_after_correction[0]["decision_hit"] == 0  # corrected → miss
    assert rows_after_correction[0]["resolved_at"] == first_resolved_at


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
    assert rows[1]["strategy_id"] == "s2"
    assert rows[1]["decision_hit"] == 0  # covered away, winner home → miss
