"""Database health checks and timestamped backup.

Health checks are read-only queries against the SQLite system of record. They
summarize stuck orders, open diagnostics, failed workflows, and recent audit
failures into a single worst-case status so unattended operation can decide
whether to proceed. Backup copies the live database via the SQLite backup API
and prunes old copies to a bounded count.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

_STUCK_DEGRADE_HOURS = 24
_FAILURE_KINDS = ("error", "blocked", "failed", "exception", "unknown_remote")
_NAME_RE = re.compile(r"^trader-\d{8}T\d{6}Z\.db$")


@dataclass(frozen=True)
class HealthCheck:
    name: str
    status: str  # "ok" | "warn" | "degraded"
    detail: str


@dataclass(frozen=True)
class HealthReport:
    status: str
    checks: tuple[HealthCheck, ...]

    def check(self, name: str) -> HealthCheck | None:
        for item in self.checks:
            if item.name == name:
                return item
        return None


def _scalar(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    return int(conn.execute(sql, params).fetchone()[0] or 0)


class HealthService:
    def __init__(self, storage) -> None:
        self.storage = storage

    def check(self, now: datetime) -> HealthReport:
        conn = self.storage.conn
        checks = [
            self._migrations(conn),
            self._open_diagnostics(conn),
            self._stuck_orders(conn, now),
            self._failed_workflows(conn),
            self._recent_failures(conn, now),
        ]
        worst = "ok"
        for item in checks:
            if item.status == "degraded" or (
                item.status == "warn" and worst == "ok"
            ):
                worst = item.status
        return HealthReport(status=worst, checks=tuple(checks))

    @staticmethod
    def _migrations(conn: sqlite3.Connection) -> HealthCheck:
        try:
            version = _scalar(
                conn, "SELECT COALESCE(MAX(version), 0) FROM schema_migrations"
            )
        except sqlite3.DatabaseError as exc:
            return HealthCheck("migrations", "degraded", f"unreadable: {exc}")
        if version <= 0:
            return HealthCheck("migrations", "degraded", "no migrations recorded")
        return HealthCheck("migrations", "ok", f"latest version {version}")

    @staticmethod
    def _open_diagnostics(conn: sqlite3.Connection) -> HealthCheck:
        open_count = _scalar(
            conn, "SELECT COUNT(*) FROM diagnostics WHERE status = 'open'"
        )
        if open_count == 0:
            return HealthCheck("open_diagnostics", "ok", "0 open diagnostics")
        blockers = _scalar(
            conn,
            "SELECT COUNT(*) FROM diagnostics WHERE status = 'open' "
            "AND severity IN ('blocker', 'critical')",
        )
        if blockers > 0:
            return HealthCheck(
                "open_diagnostics",
                "degraded",
                f"{blockers} open blocker/critical diagnostic(s)",
            )
        return HealthCheck(
            "open_diagnostics", "warn", f"{open_count} open warning diagnostic(s)"
        )

    @staticmethod
    def _stuck_orders(conn: sqlite3.Connection, now: datetime) -> HealthCheck:
        pending = _scalar(
            conn, "SELECT COUNT(*) FROM orders WHERE status = 'pending_submit'"
        )
        stale_cutoff = (now - timedelta(hours=_STUCK_DEGRADE_HOURS)).isoformat()
        stale_unknown = _scalar(
            conn,
            "SELECT COUNT(*) FROM orders WHERE status = 'unknown_remote' "
            "AND created_at < ?",
            (stale_cutoff,),
        )
        fresh_unknown = _scalar(
            conn,
            "SELECT COUNT(*) FROM orders WHERE status = 'unknown_remote' "
            "AND created_at >= ?",
            (stale_cutoff,),
        )
        if pending > 0 or stale_unknown > 0:
            return HealthCheck(
                "stuck_orders",
                "degraded",
                f"{pending} pending_submit, {stale_unknown} stale unknown_remote "
                f"(>{_STUCK_DEGRADE_HOURS}h), {fresh_unknown} fresh unknown_remote",
            )
        if fresh_unknown > 0:
            return HealthCheck(
                "stuck_orders",
                "warn",
                f"{fresh_unknown} fresh unknown_remote order(s)",
            )
        return HealthCheck("stuck_orders", "ok", "no stuck orders")

    @staticmethod
    def _failed_workflows(conn: sqlite3.Connection) -> HealthCheck:
        failed = _scalar(
            conn, "SELECT COUNT(*) FROM workflow_runs WHERE status = 'failed'"
        )
        if failed > 0:
            return HealthCheck(
                "failed_workflows", "warn", f"{failed} failed workflow run(s)"
            )
        return HealthCheck("failed_workflows", "ok", "no failed workflows")

    @staticmethod
    def _recent_failures(conn: sqlite3.Connection, now: datetime) -> HealthCheck:
        cutoff = (now - timedelta(hours=24)).isoformat()
        rows = conn.execute(
            "SELECT LOWER(kind) FROM audit_events WHERE created_at >= ?",
            (cutoff,),
        ).fetchall()
        matched = sum(
            1
            for (kind,) in rows
            if any(token in kind for token in _FAILURE_KINDS)
        )
        if matched > 0:
            return HealthCheck(
                "recent_failures", "warn", f"{matched} failure audit event(s) in 24h"
            )
        return HealthCheck("recent_failures", "ok", "no recent failure audit events")


@dataclass(frozen=True)
class BackupSummary:
    destination: Path
    bytes_copied: int
    pruned: int


def backup_database(
    source: Path,
    backup_dir: Path,
    *,
    keep: int = 10,
    now: datetime | None = None,
) -> BackupSummary:
    """Copy the live SQLite database to a timestamped file and prune old copies.

    Uses the SQLite backup API so the snapshot is consistent even if a write is
    in flight. ``keep`` bounds the number of timestamped backups retained; the
    oldest are pruned by name (ISO-8601 timestamps sort lexically).
    """
    if not source.exists():
        raise FileNotFoundError(f"database not found: {source}")
    if keep < 1:
        raise ValueError("keep must be at least 1")
    timestamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    backup_dir.mkdir(parents=True, exist_ok=True)
    destination = backup_dir / f"trader-{timestamp}.db"

    source_conn = sqlite3.connect(str(source))
    try:
        dest_conn = sqlite3.connect(str(destination))
        try:
            source_conn.backup(dest_conn)
        finally:
            dest_conn.close()
    finally:
        source_conn.close()

    bytes_copied = destination.stat().st_size
    existing = sorted(
        p for p in backup_dir.glob("trader-*.db") if _NAME_RE.match(p.name)
    )
    pruned = 0
    while len(existing) > keep:
        victim = existing.pop(0)
        victim.unlink()
        pruned += 1
    return BackupSummary(
        destination=destination, bytes_copied=bytes_copied, pruned=pruned
    )


__all__ = [
    "BackupSummary",
    "HealthCheck",
    "HealthReport",
    "HealthService",
    "backup_database",
]
