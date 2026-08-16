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
            self._open_diagnostics(conn, now),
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

    def _open_diagnostics(self, conn: sqlite3.Connection, now: datetime) -> HealthCheck:
        now_utc = now.astimezone(UTC)
        # Query open diagnostics with automation_run join for t2_recheck_missing classification
        rows = conn.execute(
            """
            SELECT d.id, d.code, d.severity, d.last_seen_at,
                   a.status AS run_status, a.scope_key AS market_id, a.workflow_id,
                   a.finding_json, m.starts_at AS market_kickoff
            FROM diagnostics d
            LEFT JOIN automation_runs a ON a.id = d.scope_id AND d.scope_type='automation_run'
            LEFT JOIN markets m ON m.market_id = a.scope_key
            WHERE d.status = 'open'
            ORDER BY d.id
            """
        ).fetchall()

        active_blockers = 0
        active_warnings = 0
        stale_count = 0

        for row in rows:
            code = row["code"]
            severity = row["severity"]
            last_seen = datetime.fromisoformat(
                row["last_seen_at"].replace("Z", "+00:00")
            ).astimezone(UTC)

            # For non-t2_recheck_missing codes, always active
            if code != "t2_recheck_missing":
                if severity in ("blocker", "critical"):
                    active_blockers += 1
                else:
                    active_warnings += 1
                continue

            # t2_recheck_missing: classify active vs stale
            run_status = row["run_status"]
            market_kickoff = row["market_kickoff"]
            workflow_id = row["workflow_id"]
            market_id = row["market_id"]
            finding_json = row["finding_json"]

            # Orphan run (scope not found) or non-terminal run: active
            if run_status not in ("failed", "missed", "completed"):
                active_blockers += 1
                continue

            # Determine kickoff
            kickoff_str = market_kickoff
            if kickoff_str is None and finding_json:
                import json
                finding = json.loads(finding_json)
                kickoff_str = finding.get("kickoff")

            # Kickoff unknown: active (fail-closed)
            if kickoff_str is None:
                active_blockers += 1
                continue

            kickoff = datetime.fromisoformat(
                kickoff_str.replace("Z", "+00:00")
            ).astimezone(UTC)

            # Live window open (not past usable cutoff): active
            if now_utc < kickoff - timedelta(seconds=60):
                active_blockers += 1
                continue

            # Execution ambiguity check (non-terminal orders or valid approvals)
            ambiguous = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM orders o
                JOIN strategies s ON o.strategy_id = s.id
                JOIN research_runs rr ON s.research_id = rr.id
                WHERE rr.market_id = ? AND o.status NOT IN
                      ('matched','filled','cancelled','expired','settled','rejected')
                """,
                (market_id or "",),
            ).fetchone()["cnt"]
            if ambiguous > 0:
                active_blockers += 1
                continue

            ambiguous = conn.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM execution_approvals
                WHERE workflow_id = ? AND invalidated_at IS NULL
                """,
                (workflow_id or "",),
            ).fetchone()["cnt"]
            if ambiguous > 0:
                active_blockers += 1
                continue

            # Check staleness: old + no recurrence (TTL)
            # Kickoff past usable cutoff + no ambiguity = obligation window closed
            # Last_seen < 48h ago = stale (no recent recurrence)
            if last_seen < now_utc - timedelta(hours=48):
                stale_count += 1
            else:
                # Recent recurrence or still within TTL: active
                active_blockers += 1

        if active_blockers > 0:
            detail = f"{active_blockers} active blocker/critical diagnostic(s)"
            if stale_count > 0:
                detail += f" (+{stale_count} stale historical, non-degrading)"
            return HealthCheck("open_diagnostics", "degraded", detail)
        if active_warnings > 0:
            detail = f"{active_warnings} open warning diagnostic(s)"
            if stale_count > 0:
                detail += f" (+{stale_count} stale historical, non-degrading)"
            return HealthCheck("open_diagnostics", "warn", detail)
        if stale_count > 0:
            return HealthCheck(
                "open_diagnostics",
                "ok",
                f"0 active diagnostics ({stale_count} stale historical t2_recheck_missing, listed separately)",
            )
        return HealthCheck("open_diagnostics", "ok", "0 open diagnostics")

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
