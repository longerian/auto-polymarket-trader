from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.health import (
    HealthReport,
    HealthService,
    backup_database,
)
from trader.storage import Storage

NOW = datetime(2026, 7, 21, 12, tzinfo=UTC)


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


def _seed_order(storage: Storage, *, status: str, created_at: str) -> None:
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES ('market-1', 'event-1', 'epl', 'Home v Away',
                      '2026-07-17T12:00:00Z', '90-minute rules', 1, 0, '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES ('research-1', 'market-1', 'T24',
                      '2026-07-16T10:00:00Z', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, status, valid_until,
                payload_json
            ) VALUES ('strategy-1', 'research-1', 'market-1', 'conservative',
                      'candidate', '2026-07-17T10:00:00Z',
                      '{"estimated_max_loss":"2.00"}')
            """
        )
        conn.execute(
            """
            INSERT INTO orders(
                id, idempotency_key, strategy_id, remote_order_id, status,
                created_at, updated_at, payload_json
            ) VALUES (1, 'key-1', 'strategy-1', NULL, ?, ?, ?, '{}')
            """,
            (status, created_at, created_at),
        )


def test_fresh_database_is_ok(storage: Storage) -> None:
    report = HealthService(storage).check(NOW)
    assert isinstance(report, HealthReport)
    assert report.status == "ok"
    names = {check.name for check in report.checks}
    assert {"migrations", "open_diagnostics", "stuck_orders"} <= names
    assert all(check.status == "ok" for check in report.checks)


def test_open_warning_diagnostic_warns(storage: Storage) -> None:
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO diagnostics(
                code, severity, scope_type, scope_id, status,
                approval_required, evidence_json, recommendation,
                first_seen_at, last_seen_at, occurrence_count
            ) VALUES ('x', 'warning', 'order', '1', 'open',
                      0, '{}', 'look', '2026-07-21T10:00:00Z',
                      '2026-07-21T10:00:00Z', 1)
            """
        )
    report = HealthService(storage).check(NOW)
    assert report.status == "warn"
    assert report.check("open_diagnostics").status == "warn"


def test_open_critical_diagnostic_degrades(storage: Storage) -> None:
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO diagnostics(
                code, severity, scope_type, scope_id, status,
                approval_required, evidence_json, recommendation,
                first_seen_at, last_seen_at, occurrence_count
            ) VALUES ('x', 'critical', 'order', '1', 'open',
                      0, '{}', 'look', '2026-07-21T10:00:00Z',
                      '2026-07-21T10:00:00Z', 1)
            """
        )
    report = HealthService(storage).check(NOW)
    assert report.status == "degraded"


def test_pending_submit_order_degrades(storage: Storage) -> None:
    _seed_order(storage, status="pending_submit", created_at="2026-07-21T11:00:00Z")
    report = HealthService(storage).check(NOW)
    assert report.status == "degraded"
    assert report.check("stuck_orders").status == "degraded"


def test_fresh_unknown_remote_warns(storage: Storage) -> None:
    _seed_order(storage, status="unknown_remote", created_at="2026-07-21T11:00:00Z")
    report = HealthService(storage).check(NOW)
    assert report.status == "warn"
    assert report.check("stuck_orders").status == "warn"


def test_stale_unknown_remote_degrades(storage: Storage) -> None:
    _seed_order(
        storage,
        status="unknown_remote",
        created_at=(NOW - timedelta(hours=48)).isoformat(),
    )
    report = HealthService(storage).check(NOW)
    assert report.status == "degraded"
    assert report.check("stuck_orders").status == "degraded"


def test_failed_workflow_warns(storage: Storage) -> None:
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO workflow_runs(
                id, source, status, stage, consecutive_failures,
                created_at, updated_at
            ) VALUES ('wf-1', 'interactive', 'failed', 'research_t24', 3,
                      '2026-07-21T10:00:00Z', '2026-07-21T10:30:00Z')
            """
        )
    report = HealthService(storage).check(NOW)
    assert report.status == "warn"
    assert report.check("failed_workflows").status == "warn"


def test_check_method_looks_up_by_name(storage: Storage) -> None:
    report = HealthService(storage).check(NOW)
    assert report.check("migrations").name == "migrations"
    assert report.check("missing") is None


def test_backup_creates_timestamped_file_and_copies_bytes(
    storage: Storage, tmp_path: Path
) -> None:
    backup_dir = tmp_path / "backups"
    summary = backup_database(
        Path(storage.conn.execute("PRAGMA database_list").fetchall()[0][2]),
        backup_dir,
        keep=5,
        now=NOW,
    )
    assert summary.destination.parent == backup_dir
    assert summary.destination.exists()
    assert summary.bytes_copied > 0
    assert summary.pruned == 0
    assert summary.destination.name.startswith("trader-")
    assert summary.destination.suffix == ".db"


def test_backup_prunes_beyond_keep(storage: Storage, tmp_path: Path) -> None:
    db_path = Path(storage.conn.execute("PRAGMA database_list").fetchall()[0][2])
    backup_dir = tmp_path / "backups"
    for hours_ago in range(4, -1, -1):
        backup_database(
            db_path,
            backup_dir,
            keep=2,
            now=NOW - timedelta(hours=hours_ago),
        )
    remaining = sorted(backup_dir.glob("trader-*.db"))
    assert len(remaining) == 2


def test_backup_missing_source_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        backup_database(
            tmp_path / "does-not-exist.db",
            tmp_path / "backups",
            keep=2,
            now=NOW,
        )
