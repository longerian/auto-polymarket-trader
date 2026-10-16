"""Issue #416 regression tests: paper+resolved approvals must not block ambiguity."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.diagnostics import (
    has_execution_ambiguity,
    reconcile_t2_recheck_diagnostics,
)
from trader.storage import Storage

NOW = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)
ISO = NOW.isoformat().replace("+00:00", "Z")


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def operations(storage: Storage):
    from trader.operations_storage import OperationsStorage

    return OperationsStorage(storage)


def _seed_market(conn, market_id: str, kickoff: datetime) -> None:
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, 'event-1', 'uel', 'Match', ?, '90-minute rules', 1, 0, '{}')
        """,
        (market_id, kickoff.isoformat().replace("+00:00", "Z")),
    )


def _seed_workflow(conn, workflow_id: str) -> None:
    conn.execute(
        """
        INSERT INTO workflow_runs(id, source, status, stage, created_at, updated_at)
        VALUES (?, 'automation', 'active', 'awaiting_trade_approval', ?, ?)
        """,
        (workflow_id, ISO, ISO),
    )


def _seed_diagnostic_run(
    conn, run_id: str, workflow_id: str, market_id: str, kickoff: datetime
) -> None:
    finding = {
        "required_action": "none",
        "kickoff": kickoff.isoformat().replace("+00:00", "Z"),
        "blockers": ["automatic trading is halted by an open diagnostic"],
        "persisted_workflow_status": "active",
    }
    conn.execute(
        """
        INSERT INTO automation_runs(
            id, kind, workflow_id, scope_key, scheduled_for, started_at,
            completed_at, status, finding_json
        ) VALUES (?, 't2', ?, ?, ?, ?, ?, 'failed', ?)
        """,
        (run_id, workflow_id, market_id, ISO, ISO, ISO, json.dumps(finding)),
    )
    conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status,
            approval_required, evidence_json, recommendation,
            first_seen_at, last_seen_at, occurrence_count, resolved_at
        ) VALUES (?, 'blocker', 'automation_run', ?, 'open', 0, ?, ?,
                  ?, ?, 1, NULL)
        """,
        (
            "t2_recheck_missing",
            run_id,
            json.dumps({"automation_run_id": run_id, "finding": finding}),
            "Run the T-2 recheck manually before kickoff",
            ISO,
            ISO,
        ),
    )


def _seed_paper_order(
    conn,
    *,
    order_id: int,
    strategy_id: str,
    market_id: str,
    status: str = "PAPER",
    payload: dict | None = None,
) -> None:
    research_id = f"{strategy_id}-research"
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json) "
        "VALUES (?, ?, 'T2', ?, '{}')",
        (research_id, market_id, ISO),
    )
    conn.execute(
        "INSERT INTO strategies(id, research_id, market_id, mode, is_baseline, "
        "status, valid_until, payload_json, strategy_definition_id, "
        "market_snapshot_id, decision_phase, definition_lifecycle, created_at) "
        "VALUES (?, ?, ?, 'conservative', 0, 'active', ?, '{}', 1, NULL, "
        "'T2', 'live', ?)",
        (strategy_id, research_id, market_id, ISO, ISO),
    )
    conn.execute(
        """
        INSERT INTO orders(
            id, idempotency_key, strategy_id, remote_order_id, status,
            created_at, updated_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            order_id,
            f"idem-{order_id}",
            strategy_id,
            f"paper-{order_id}",
            status,
            ISO,
            ISO,
            json.dumps(payload or {"paper_trading": True}),
        ),
    )


def _seed_approval(
    conn,
    *,
    workflow_id: str,
    strategy_id: str,
    order_id: int | None,
    status: str = "consumed",
) -> None:
    conn.execute(
        """
        INSERT INTO execution_approvals(
            workflow_id, strategy_id, fingerprint, phrase, status,
            approved_at, order_id
        ) VALUES (?, ?, 'fp', 'auto-policy:pilot-v1', ?, ?, ?)
        """,
        (workflow_id, strategy_id, status, ISO, order_id),
    )


def _seed_settlement(conn, market_id: str) -> None:
    conn.execute(
        """
        INSERT INTO settlements(market_id, resolved_at, winning_outcome, realized_pnl, payload_json)
        VALUES (?, ?, 'home', 0.0, '{}')
        """,
        (market_id, ISO),
    )


def test_paper_resolved_approval_no_longer_blocks(operations):
    """paper + durable settlement + no fills → ambiguity False → resolves."""
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416a", kickoff)
    _seed_workflow(conn, "wf-416a")
    _seed_diagnostic_run(conn, "t2-416a", "wf-416a", "mkt-416a", kickoff)
    _seed_paper_order(conn, order_id=9001, strategy_id="strat-416a", market_id="mkt-416a")
    _seed_approval(conn, workflow_id="wf-416a", strategy_id="strat-416a", order_id=9001)
    _seed_settlement(conn, "mkt-416a")
    conn.commit()

    assert not has_execution_ambiguity(
        conn, market_id="mkt-416a", workflow_id="wf-416a"
    )

    report = reconcile_t2_recheck_diagnostics(operations, now=NOW, dry_run=False)
    assert len(report.resolved) == 1
    assert report.resolved[0].automation_run_id == "t2-416a"
    row = conn.execute(
        "SELECT status FROM diagnostics WHERE scope_id='t2-416a'"
    ).fetchone()
    assert row["status"] == "resolved"


def test_live_approval_still_blocks(operations):
    """live (non-paper) consumed approval → ambiguity True (fail-closed)."""
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416b", kickoff)
    _seed_workflow(conn, "wf-416b")
    _seed_diagnostic_run(conn, "t2-416b", "wf-416b", "mkt-416b", kickoff)
    _seed_paper_order(
        conn,
        order_id=9002,
        strategy_id="strat-416b",
        market_id="mkt-416b",
        status="matched",
        payload={"paper_trading": False},
    )
    _seed_approval(conn, workflow_id="wf-416b", strategy_id="strat-416b", order_id=9002)
    _seed_settlement(conn, "mkt-416b")
    conn.commit()

    assert has_execution_ambiguity(conn, market_id="mkt-416b", workflow_id="wf-416b")

    report = reconcile_t2_recheck_diagnostics(operations, now=NOW, dry_run=False)
    assert len(report.resolved) == 0
    assert report.skipped[0].reason == "ambiguous_execution"


def test_paper_unresolved_market_still_blocks(operations):
    """paper approval but market not durably settled → ambiguity True."""
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416c", kickoff)
    _seed_workflow(conn, "wf-416c")
    _seed_diagnostic_run(conn, "t2-416c", "wf-416c", "mkt-416c", kickoff)
    _seed_paper_order(conn, order_id=9003, strategy_id="strat-416c", market_id="mkt-416c")
    _seed_approval(conn, workflow_id="wf-416c", strategy_id="strat-416c", order_id=9003)
    # no settlement
    conn.commit()

    assert has_execution_ambiguity(conn, market_id="mkt-416c", workflow_id="wf-416c")


def test_paper_filled_and_settled_no_longer_blocks(operations):
    """paper + confirmed fill + settled market → ambiguity False.

    Issue #417 review P3-1: a paper fill carries no real capital
    obligation, so it must not keep the diagnostic blocked forever once
    the market is durably resolved.
    """
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416d", kickoff)
    _seed_workflow(conn, "wf-416d")
    _seed_diagnostic_run(conn, "t2-416d", "wf-416d", "mkt-416d", kickoff)
    _seed_paper_order(conn, order_id=9004, strategy_id="strat-416d", market_id="mkt-416d")
    _seed_approval(conn, workflow_id="wf-416d", strategy_id="strat-416d", order_id=9004)
    _seed_settlement(conn, "mkt-416d")
    conn.execute(
        """
        INSERT INTO order_fills(
            remote_trade_id, order_id, status, matched_at, token_id, side,
            price, size, liquidity_role, updated_at, payload_json
        ) VALUES ('rt-1', 9004, 'confirmed', ?, 'tok', 'BUY', '0.73', '10', 'taker', ?, '{}')
        """,
        (ISO, ISO),
    )
    conn.commit()

    assert not has_execution_ambiguity(conn, market_id="mkt-416d", workflow_id="wf-416d")


def test_live_terminal_with_confirmed_fill_still_blocks(operations):
    """live terminal order (cancelled/expired/settled) + confirmed fill
    → still ambiguous: a filled live order retains a real obligation."""
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416f2", kickoff)
    _seed_workflow(conn, "wf-416f2")
    _seed_diagnostic_run(conn, "t2-416f2", "wf-416f2", "mkt-416f2", kickoff)
    _seed_paper_order(
        conn,
        order_id=9006,
        strategy_id="strat-416f2",
        market_id="mkt-416f2",
        status="cancelled",
        payload={"paper_trading": False},
    )
    _seed_approval(conn, workflow_id="wf-416f2", strategy_id="strat-416f2", order_id=9006)
    _seed_settlement(conn, "mkt-416f2")
    conn.execute(
        """
        INSERT INTO order_fills(
            remote_trade_id, order_id, status, matched_at, token_id, side,
            price, size, liquidity_role, updated_at, payload_json
        ) VALUES ('rt-2', 9006, 'confirmed', ?, 'tok', 'BUY', '0.73', '10', 'taker', ?, '{}')
        """,
        (ISO, ISO),
    )
    conn.commit()

    assert has_execution_ambiguity(conn, market_id="mkt-416f2", workflow_id="wf-416f2")


def test_cross_workflow_fill_scoping(operations):
    """Issue #417 review P3-2: fills are scoped to the approval's own
    order only. A confirmed fill on another workflow's order (even on the
    same market) must not block this workflow's paper approval, while the
    live-filled workflow itself stays blocked."""
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416g", kickoff)

    # Workflow A: paper order, no fills of its own.
    _seed_workflow(conn, "wf-416g-a")
    _seed_diagnostic_run(conn, "t2-416g-a", "wf-416g-a", "mkt-416g", kickoff)
    _seed_paper_order(conn, order_id=9007, strategy_id="strat-416g-a", market_id="mkt-416g")
    _seed_approval(conn, workflow_id="wf-416g-a", strategy_id="strat-416g-a", order_id=9007)

    # Workflow B: live terminal order WITH a confirmed fill, same market.
    _seed_workflow(conn, "wf-416g-b")
    _seed_diagnostic_run(conn, "t2-416g-b", "wf-416g-b", "mkt-416g", kickoff)
    _seed_paper_order(
        conn,
        order_id=9008,
        strategy_id="strat-416g-b",
        market_id="mkt-416g",
        status="settled",
        payload={"paper_trading": False},
    )
    _seed_approval(conn, workflow_id="wf-416g-b", strategy_id="strat-416g-b", order_id=9008)

    _seed_settlement(conn, "mkt-416g")
    conn.execute(
        """
        INSERT INTO order_fills(
            remote_trade_id, order_id, status, matched_at, token_id, side,
            price, size, liquidity_role, updated_at, payload_json
        ) VALUES ('rt-3', 9008, 'confirmed', ?, 'tok', 'BUY', '0.73', '10', 'taker', ?, '{}')
        """,
        (ISO, ISO),
    )
    conn.commit()

    # Workflow A: clean — the other workflow's fill must not leak in.
    assert not has_execution_ambiguity(
        conn, market_id="mkt-416g", workflow_id="wf-416g-a"
    )
    # Workflow B: blocked by its own confirmed live fill.
    assert has_execution_ambiguity(
        conn, market_id="mkt-416g", workflow_id="wf-416g-b"
    )


def test_unconsumed_approval_still_blocks(operations):
    """approval without order_id (unconsumed/invalidated) → ambiguity True."""
    kickoff = NOW - timedelta(hours=4)
    conn = operations.conn
    _seed_market(conn, "mkt-416e", kickoff)
    _seed_workflow(conn, "wf-416e")
    _seed_diagnostic_run(conn, "t2-416e", "wf-416e", "mkt-416e", kickoff)
    _seed_paper_order(conn, order_id=9005, strategy_id="strat-416e", market_id="mkt-416e")
    _seed_approval(conn, workflow_id="wf-416e", strategy_id="strat-416e", order_id=None)
    _seed_settlement(conn, "mkt-416e")
    conn.commit()

    assert has_execution_ambiguity(conn, market_id="mkt-416e", workflow_id="wf-416e")
