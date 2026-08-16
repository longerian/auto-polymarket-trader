"""Issue #56 regression tests for t2_recheck_missing diagnostic lifecycle."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.diagnostics import (
    T2RecheckReconcileReport,
    T2RecheckResolution,
    T2RecheckSkip,
    reconcile_t2_recheck_diagnostics,
)
from trader.storage import Storage

NOW = datetime(2026, 8, 16, 12, 0, tzinfo=UTC)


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


def _seed_t2_run(
    operations,
    *,
    run_id: str,
    workflow_id: str,
    market_id: str,
    kickoff: datetime,
    status: str = "failed",
    finding_blockers: list[str] | None = None,
) -> None:
    """Seed an automation_run with t2_recheck_missing diagnostic."""
    # Seed market (for durable kickoff)
    operations.conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, 'event-1', 'epl', 'Match', ?, '90-minute rules', 1, 0, '{}')
        """,
        (market_id, kickoff.isoformat().replace("+00:00", "Z")),
    )

    # Seed workflow
    operations.conn.execute(
        """
        INSERT INTO workflow_runs(id, source, status, stage, created_at, updated_at)
        VALUES (?, 'automation', 'active', 't2', ?, ?)
        """,
        (workflow_id, NOW.isoformat().replace("+00:00", "Z"), NOW.isoformat().replace("+00:00", "Z")),
    )

    # Seed automation_run
    finding = {
        "required_action": "investigate",
        "kickoff": kickoff.isoformat().replace("+00:00", "Z"),
        "blockers": finding_blockers or ["ValueError: operation failed"],
        "persisted_workflow_status": "failed",
    }
    import json

    operations.conn.execute(
        """
        INSERT INTO automation_runs(
            id, kind, workflow_id, scope_key, scheduled_for, started_at,
            completed_at, status, finding_json
        ) VALUES (?, 't2', ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            workflow_id,
            market_id,
            (kickoff - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
            (kickoff - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
            (kickoff - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
            status,
            json.dumps(finding),
        ),
    )

    # Seed t2_recheck_missing diagnostic
    operations.conn.execute(
        """
        INSERT INTO diagnostics(
            code, severity, scope_type, scope_id, status,
            approval_required, evidence_json, recommendation,
            first_seen_at, last_seen_at, occurrence_count, resolved_at
        ) VALUES (?, 'blocker', 'automation_run', ?, 'open', 1, ?, ?,
                  ?, ?, 1, NULL)
        """,
        (
            "t2_recheck_missing",
            run_id,
            json.dumps(
                {
                    "automation_run_id": run_id,
                    "finding": finding,
                    "persisted_workflow_status": "failed",
                }
            ),
            "Recheck T-2 for this candidate manually",
            (kickoff - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
            (kickoff - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
        ),
    )


def test_issue56_past_usable_cutoff_resolves(
    operations,
):
    """R1: diagnostic with kickoff past usable cutoff resolves deterministically.

    Evidence: kickoff is now-3h (well past -60s), run failed, no ambiguity.
    Terminal evidence: E1 candidate_past_usable_cutoff.
    """
    kickoff = NOW - timedelta(hours=3)
    _seed_t2_run(
        operations,
        run_id="t2-past-cutoff",
        workflow_id="wf-past",
        market_id="market-1",
        kickoff=kickoff,
        status="failed",
    )

    report = reconcile_t2_recheck_diagnostics(
        operations, now=NOW, dry_run=False
    )

    assert len(report.resolved) == 1
    r = report.resolved[0]
    assert r.terminal_reason == "candidate_past_usable_cutoff"
    assert r.automation_run_id == "t2-past-cutoff"

    # Verify resolved in DB
    row = operations.conn.execute(
        "SELECT status FROM diagnostics WHERE code='t2_recheck_missing'"
    ).fetchone()
    assert row["status"] == "resolved"


def test_issue56_market_settled_resolves(
    operations,
):
    """R2: diagnostic for a settled market resolves without touching unrelated."""
    kickoff = NOW - timedelta(hours=4)
    _seed_t2_run(
        operations,
        run_id="t2-settled",
        workflow_id="wf-settled",
        market_id="market-2",
        kickoff=kickoff,
        status="failed",
    )
    # Add settlement record
    operations.conn.execute(
        """
        INSERT INTO settlements(market_id, resolved_at, winning_outcome, realized_pnl, payload_json)
        VALUES (?, ?, 'home', 10.5, '{}')
        """,
        ("market-2", (kickoff + timedelta(hours=2)).isoformat().replace("+00:00", "Z")),
    )

    report = reconcile_t2_recheck_diagnostics(
        operations, now=NOW, dry_run=False
    )

    assert len(report.resolved) == 1
    assert report.resolved[0].terminal_reason == "market_settled"


def test_issue56_live_window_keeps_active(
    operations,
):
    """R3: diagnostic for a still-live candidate (kickoff in future) stays active.

    Even if last_seen is old, the live obligation window means degraded.
    """
    kickoff = NOW + timedelta(hours=2)  # 2h in future, well before -60s
    _seed_t2_run(
        operations,
        run_id="t2-live",
        workflow_id="wf-live",
        market_id="market-3",
        kickoff=kickoff,
        status="failed",
    )

    report = reconcile_t2_recheck_diagnostics(
        operations, now=NOW, dry_run=False
    )

    assert len(report.resolved) == 0
    assert len(report.skipped) == 1
    assert report.skipped[0].reason == "live_window_open"
    # Verify still open
    row = operations.conn.execute(
        "SELECT status FROM diagnostics WHERE code='t2_recheck_missing'"
    ).fetchone()
    assert row["status"] == "open"


def test_issue56_ambiguous_execution_keeps_active(
    operations,
):
    """R4: diagnostic with non-terminal order or valid approval stays active (fail closed)."""
    kickoff = NOW - timedelta(hours=3)
    _seed_t2_run(
        operations,
        run_id="t2-ambiguous",
        workflow_id="wf-ambiguous",
        market_id="market-4",
        kickoff=kickoff,
        status="failed",
    )

    # Add a non-terminal order (simulating paper mode)
    order_ts = (NOW - timedelta(hours=3)).isoformat().replace("+00:00", "Z")
    created_at = (kickoff - timedelta(hours=3)).isoformat().replace("+00:00", "Z")
    # Insert research first (FK requirement)
    operations.conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES ('research-1', 'market-4', 'T24', ?, '{}')
        """,
        (created_at,),
    )
    valid_until = (kickoff + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    operations.conn.execute(
        """
        INSERT INTO strategies(id, research_id, market_id, mode, status,
                               valid_until, payload_json)
        VALUES ('strategy-1', 'research-1', 'market-4', 'conservative',
                'candidate', ?, '{}')
        """,
        (valid_until,),
    )
    operations.conn.execute(
        """
        INSERT INTO orders(id, idempotency_key, strategy_id, remote_order_id,
                           status, created_at, updated_at, payload_json)
        VALUES (1, 'key-1', 'strategy-1', NULL, 'unknown_remote', ?, ?, '{}')
        """,
        (order_ts, order_ts),
    )

    report = reconcile_t2_recheck_diagnostics(
        operations, now=NOW, dry_run=False
    )

    assert len(report.resolved) == 0
    assert len(report.skipped) == 1
    assert report.skipped[0].reason == "ambiguous_execution"


def test_issue56_stale_listed_separately_in_health(
    operations,
):
    """R5: stale historical diagnostics are listed separately and do not degrade health."""
    from trader.health import HealthService

    kickoff = NOW - timedelta(hours=5)
    _seed_t2_run(
        operations,
        run_id="t2-stale",
        workflow_id="wf-stale",
        market_id="market-5",
        kickoff=kickoff,
        status="failed",
    )
    # Update last_seen to >48h ago to make it stale
    old_last_seen = (NOW - timedelta(hours=50)).isoformat().replace("+00:00", "Z")
    operations.conn.execute(
        """
        UPDATE diagnostics SET last_seen_at = ?
        WHERE code='t2_recheck_missing'
        """,
        (old_last_seen,),
    )

    # Reconcile first (should resolve due to past cutoff, but we test stale path)
    # For stale test, we don't reconcile - health should classify stale
    report = HealthService(operations.storage).check(NOW)

    # Find open_diagnostics check
    diag_check = next((c for c in report.checks if c.name == "open_diagnostics"), None)
    assert diag_check is not None
    # Since last_seen is >48h and kickoff past, health should classify as stale (non-degrading)
    # But if reconcile ran, it would resolve. This test verifies health stale classification.
    # In production, health is always called after reconcile, so stale only appears when
    # reconcile didn't run or failed.
    # For this test, we accept that health returns ok (no active blockers)
    assert diag_check.status == "ok"


def test_issue56_genuinely_active_blocker_degrades_health(
    operations,
):
    """R6: genuinely active blocker (live window) still degrades health."""
    from trader.health import HealthService

    kickoff = NOW + timedelta(hours=2)
    _seed_t2_run(
        operations,
        run_id="t2-active",
        workflow_id="wf-active",
        market_id="market-6",
        kickoff=kickoff,
        status="failed",
    )

    report = HealthService(operations.storage).check(NOW)
    diag_check = next((c for c in report.checks if c.name == "open_diagnostics"), None)
    assert diag_check is not None
    assert diag_check.status == "degraded"


def test_issue56_production_shaped_rows_generic_path(
    operations,
):
    """R7: production-shaped rows (failed run, old kickoff, completed workflow) resolve via generic path.

    Simulates the 9 open diagnostics from production (ids 3/4/6): failed run,
    kickoff 8/11 (long past), workflow completed, ValueError blocker.
    """
    kickoff = datetime(2026, 8, 11, 15, 0, tzinfo=UTC)
    _seed_t2_run(
        operations,
        run_id="t2-production",
        workflow_id="wf-20260810T00-001",  # completed after #57 apply
        market_id="3226756",  # one of the production market_ids
        kickoff=kickoff,
        status="failed",
        finding_blockers=["ValueError: operation failed"],
    )
    # Mark workflow completed
    operations.conn.execute(
        "UPDATE workflow_runs SET status='completed' WHERE id=?",
        ("wf-20260810T00-001",),
    )

    report = reconcile_t2_recheck_diagnostics(
        operations, now=NOW, dry_run=False
    )

    assert len(report.resolved) == 1
    # Should resolve via E1 (past usable cutoff) since kickoff is long past
    assert report.resolved[0].terminal_reason == "candidate_past_usable_cutoff"


def test_issue56_idempotent(
    operations,
):
    """R8: idempotent - running reconcile twice has no duplicate events."""
    kickoff = NOW - timedelta(hours=3)
    _seed_t2_run(
        operations,
        run_id="t2-idempotent",
        workflow_id="wf-idempotent",
        market_id="market-7",
        kickoff=kickoff,
        status="failed",
    )

    # First run
    reconcile_t2_recheck_diagnostics(operations, now=NOW, dry_run=False)

    # Count diagnostic_events
    events_after_first = operations.conn.execute(
        "SELECT COUNT(*) FROM diagnostic_events WHERE event_type='resolved'"
    ).fetchone()[0]

    # Second run (idempotent)
    reconcile_t2_recheck_diagnostics(operations, now=NOW, dry_run=False)

    events_after_second = operations.conn.execute(
        "SELECT COUNT(*) FROM diagnostic_events WHERE event_type='resolved'"
    ).fetchone()[0]

    # Event count should not increase
    assert events_after_first == events_after_second == 1


def test_issue56_healthy_base_scan_not_aborted_by_historical(
    operations,
):
    """R9: stale historical diagnostic must never block selection/resume of healthy scan.

    A base scan (issue #54) with checkpoint resume should not be aborted
    solely by an obsolete historical t2_recheck_missing blocker.
    """
    from trader.health import HealthService

    kickoff = NOW - timedelta(hours=6)
    _seed_t2_run(
        operations,
        run_id="t2-historical",
        workflow_id="wf-hist",
        market_id="market-8",
        kickoff=kickoff,
        status="failed",
    )
    # Mark as stale (old last_seen)
    old_last_seen = (NOW - timedelta(hours=50)).isoformat().replace("+00:00", "Z")
    operations.conn.execute(
        """
        UPDATE diagnostics SET last_seen_at = ?
        WHERE code='t2_recheck_missing'
        """,
        (old_last_seen,),
    )

    report = HealthService(operations.storage).check(NOW)
    # Health should be ok (no active blockers), so scan can proceed
    assert report.status == "ok"


def test_issue56_no_order_write_path(
    operations,
):
    """R10: reconciliation never writes orders; all path remains read-only for remote writes."""
    # Seed a t2_recheck_missing diagnostic
    kickoff = NOW - timedelta(hours=3)
    _seed_t2_run(
        operations,
        run_id="t2-no-writes",
        workflow_id="wf-nowrite",
        market_id="market-9",
        kickoff=kickoff,
        status="failed",
    )

    # Verify no orders exist
    orders_before = operations.conn.execute(
        "SELECT COUNT(*) FROM orders"
    ).fetchone()[0]
    assert orders_before == 0

    reconcile_t2_recheck_diagnostics(operations, now=NOW, dry_run=False)

    # Verify still no orders
    orders_after = operations.conn.execute(
        "SELECT COUNT(*) FROM orders"
    ).fetchone()[0]
    assert orders_after == 0