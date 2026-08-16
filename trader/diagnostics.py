import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from trader.operations_models import (
    DiagnosticRecord,
    DiagnosticSeverity,
    DiagnosticStatus,
)
from trader.operations_storage import OperationsStorage
from trader.reconciliation import attribute_trade

REMOTE_DETAIL_CODE = "remote_order_detail_unavailable"
REMOTE_DETAIL_RECOMMENDATION = (
    "Synchronize again; do not resubmit while remote state is unknown."
)


@dataclass(frozen=True)
class RepairSummary:
    local_order_id: int
    fills_upserted: int
    confirmed_fills: int
    confirmed_size: str
    confirmed_cost: str
    diagnostics_resolved: tuple[int, ...]
    repaired_at: datetime


class DiagnosticService:
    def __init__(self, operations: OperationsStorage):
        self.operations = operations

    def open(
        self,
        *,
        code: str,
        severity: DiagnosticSeverity,
        scope_type: str,
        scope_id: str,
        approval_required: bool,
        evidence: dict[str, object],
        recommendation: str,
        now: datetime,
    ) -> DiagnosticRecord:
        evidence = self._merge_failure_evidence(
            code=code,
            scope_type=scope_type,
            scope_id=scope_id,
            evidence=evidence,
        )
        return self.operations.upsert_diagnostic(
            code=code,
            severity=severity,
            scope_type=scope_type,
            scope_id=scope_id,
            approval_required=approval_required,
            evidence=evidence,
            recommendation=recommendation,
            now=now,
        )

    def resolve(
        self,
        *,
        code: str,
        scope_type: str,
        scope_id: str,
        evidence: dict[str, object],
        now: datetime,
    ) -> DiagnosticRecord | None:
        row = self.operations.conn.execute(
            """
            SELECT id FROM diagnostics
            WHERE code = ? AND scope_type = ? AND scope_id = ?
              AND status = 'open'
            """,
            (code, scope_type, scope_id),
        ).fetchone()
        if row is None:
            return None
        return self.operations.resolve_diagnostic(
            int(row["id"]), evidence=evidence, now=now
        )

    def mark_remote_unknown(
        self,
        *,
        local_order_id: int,
        remote_order_id: str,
        error: str,
        now: datetime,
    ) -> None:
        timestamp = _normalize_timestamp(now)
        evidence = {"remote_order_id": remote_order_id, "error": error}
        evidence_json = _canonical_json(evidence)
        storage = self.operations.storage
        with storage.transaction() as conn:
            order = conn.execute(
                "SELECT remote_order_id FROM orders WHERE id = ?",
                (local_order_id,),
            ).fetchone()
            if order is None:
                raise LookupError(f"order {local_order_id} does not exist")
            if str(order["remote_order_id"] or "") != remote_order_id:
                raise ValueError("remote order identity does not match local order")
            conn.execute(
                "UPDATE orders SET status = 'unknown_remote', updated_at = ? "
                "WHERE id = ?",
                (timestamp, local_order_id),
            )
            existing = conn.execute(
                """
                SELECT * FROM diagnostics
                WHERE code = ? AND scope_type = 'order' AND scope_id = ?
                """,
                (REMOTE_DETAIL_CODE, str(local_order_id)),
            ).fetchone()
            if existing is None:
                cursor = conn.execute(
                    """
                    INSERT INTO diagnostics(
                        code, severity, scope_type, scope_id, status,
                        approval_required, evidence_json, recommendation,
                        first_seen_at, last_seen_at, occurrence_count, resolved_at
                    ) VALUES (?, 'blocker', 'order', ?, 'open', 1, ?, ?,
                              ?, ?, 1, NULL)
                    """,
                    (
                        REMOTE_DETAIL_CODE,
                        str(local_order_id),
                        evidence_json,
                        REMOTE_DETAIL_RECOMMENDATION,
                        timestamp,
                        timestamp,
                    ),
                )
                diagnostic_id = int(cursor.lastrowid)
                event_type = "opened"
                prior_state_json = None
            else:
                diagnostic_id = int(existing["id"])
                event_type = (
                    "repeated" if existing["status"] == "open" else "opened"
                )
                prior_state_json = _diagnostic_state_json(existing)
                conn.execute(
                    """
                    UPDATE diagnostics
                    SET severity = 'blocker', status = 'open',
                        approval_required = 1, evidence_json = ?,
                        recommendation = ?, last_seen_at = ?,
                        occurrence_count = occurrence_count + 1,
                        resolved_at = NULL
                    WHERE id = ?
                    """,
                    (
                        evidence_json,
                        REMOTE_DETAIL_RECOMMENDATION,
                        timestamp,
                        diagnostic_id,
                    ),
                )
            current = conn.execute(
                "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
            ).fetchone()
            conn.execute(
                """
                INSERT INTO diagnostic_events(
                    diagnostic_id, occurred_at, event_type, prior_state_json,
                    evidence_json, new_state_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    diagnostic_id,
                    timestamp,
                    event_type,
                    prior_state_json,
                    evidence_json,
                    _diagnostic_state_json(current),
                ),
            )

    def repair_derived_state(
        self,
        *,
        local_order_id: int,
        authoritative_fills: Iterable[dict[str, Any]],
        now: datetime,
    ) -> RepairSummary:
        fills = tuple(authoritative_fills)
        order = self.operations.conn.execute(
            "SELECT id, remote_order_id FROM orders WHERE id = ?", (local_order_id,)
        ).fetchone()
        if order is None:
            raise LookupError(f"order {local_order_id} does not exist")
        remote_order_id = str(order["remote_order_id"] or "")
        if not remote_order_id:
            raise ValueError("local order has no remote order identity")
        attributed_fills: list[dict[str, Any]] = []
        for fill in fills:
            raw = fill.get("raw")
            attributed = (
                attribute_trade(raw, remote_order_id)
                if isinstance(raw, dict)
                else None
            )
            if attributed is None:
                raise ValueError(
                    f"authoritative fill is not attributed to order {remote_order_id}"
                )
            attributed_fills.append(attributed.as_storage_dict())
        resolved_ids: list[int] = []
        storage = self.operations.storage
        with storage.transaction() as conn:
            for fill in attributed_fills:
                storage.upsert_order_fill_in_transaction(
                    conn, local_order_id, fill, now
                )

            confirmed = conn.execute(
                """
                SELECT price, size, fee_amount
                FROM order_fills
                WHERE order_id = ? AND status = 'confirmed'
                ORDER BY id
                """,
                (local_order_id,),
            ).fetchall()
            persisted_fills = conn.execute(
                """
                SELECT remote_trade_id, fee_amount
                FROM order_fills
                WHERE order_id = ?
                ORDER BY id
                """,
                (local_order_id,),
            ).fetchall()
            persisted_by_trade_id = {
                str(row["remote_trade_id"]): row for row in persisted_fills
            }
            confirmed_size = sum(
                (Decimal(row["size"]) for row in confirmed), Decimal(0)
            )
            confirmed_cost = sum(
                (
                    Decimal(row["price"]) * Decimal(row["size"])
                    + (
                        Decimal(row["fee_amount"])
                        if row["fee_amount"] is not None
                        else Decimal(0)
                    )
                    for row in confirmed
                ),
                Decimal(0),
            )
            incomplete_fee_trade_ids = sorted(
                str(row["remote_trade_id"])
                for row in persisted_fills
                if row["fee_amount"] is None
            )
            repair_evidence = {
                "local_order_id": local_order_id,
                "authoritative_trade_ids": sorted(
                    str(fill["remote_trade_id"]) for fill in attributed_fills
                ),
                "persisted_trade_ids": sorted(persisted_by_trade_id),
                "incomplete_fee_trade_ids": incomplete_fee_trade_ids,
                "confirmed_fills": len(confirmed),
                "confirmed_size": str(confirmed_size),
                "confirmed_cost": str(confirmed_cost),
            }

            attribution = self._open_diagnostic_row(
                conn, "fill_attribution_error", "order", str(local_order_id)
            )
            if attribution is not None and _exact_failures_are_persisted(
                attribution, persisted_by_trade_id
            ):
                self._repair_and_resolve(
                    conn, attribution, repair_evidence, now
                )
                resolved_ids.append(int(attribution["id"]))

            fee_incomplete = self._open_diagnostic_row(
                conn,
                "fill_fee_reconstruction_incomplete",
                "order",
                str(local_order_id),
            )
            if fee_incomplete is not None and _all_failed_fees_are_complete(
                fee_incomplete,
                persisted_by_trade_id,
                incomplete_fee_trade_ids,
            ):
                self._repair_and_resolve(
                    conn, fee_incomplete, repair_evidence, now
                )
                resolved_ids.append(int(fee_incomplete["id"]))

            if not resolved_ids:
                diagnostic = self.operations.upsert_diagnostic_in_transaction(
                    conn,
                    code="local_derived_state_repair",
                    severity=DiagnosticSeverity.INFO,
                    scope_type="order",
                    scope_id=str(local_order_id),
                    approval_required=False,
                    evidence=repair_evidence,
                    recommendation=(
                        "No remote action is required for this local repair."
                    ),
                    now=now,
                )
                self._repair_and_resolve(
                    conn, {"id": diagnostic.id}, repair_evidence, now
                )
                resolved_ids.append(diagnostic.id)
        return RepairSummary(
            local_order_id=local_order_id,
            fills_upserted=len(attributed_fills),
            confirmed_fills=len(confirmed),
            confirmed_size=str(confirmed_size),
            confirmed_cost=str(confirmed_cost),
            diagnostics_resolved=tuple(resolved_ids),
            repaired_at=_utc_datetime(now),
        )

    def _merge_failure_evidence(
        self,
        *,
        code: str,
        scope_type: str,
        scope_id: str,
        evidence: dict[str, object],
    ) -> dict[str, object]:
        if code not in {
            "fill_attribution_error",
            "fill_fee_reconstruction_incomplete",
        }:
            return evidence
        merged = dict(evidence)
        current = self._open_diagnostic(code, scope_type, scope_id)
        remote_trade_ids = _diagnostic_remote_trade_ids(merged)
        unscoped_failure_count = 0
        if current is not None:
            remote_trade_ids.update(_diagnostic_remote_trade_ids(current.evidence))
            unscoped_failure_count = int(
                current.evidence.get("unscoped_failure_count", 0)
            )
        if not _diagnostic_remote_trade_ids(merged):
            unscoped_failure_count += 1
        merged.pop("remote_trade_id", None)
        if remote_trade_ids:
            merged["remote_trade_ids"] = sorted(remote_trade_ids)
        if unscoped_failure_count:
            merged["unscoped_failure_count"] = unscoped_failure_count
        return merged

    def _open_diagnostic_row(
        self,
        conn: Any,
        code: str,
        scope_type: str,
        scope_id: str,
    ) -> Any:
        return conn.execute(
            """
            SELECT * FROM diagnostics
            WHERE code = ? AND scope_type = ? AND scope_id = ?
              AND status = 'open'
            """,
            (code, scope_type, scope_id),
        ).fetchone()

    def _repair_and_resolve(
        self,
        conn: Any,
        diagnostic: Any,
        evidence: dict[str, object],
        now: datetime,
    ) -> None:
        diagnostic_id = int(diagnostic["id"])
        self.operations.record_repair_event_in_transaction(
            conn, diagnostic_id, evidence=evidence, now=now
        )
        self.operations.resolve_diagnostic_in_transaction(
            conn, diagnostic_id, evidence=evidence, now=now
        )

    def _open_diagnostic(
        self, code: str, scope_type: str, scope_id: str
    ) -> DiagnosticRecord | None:
        row = self.operations.conn.execute(
            """
            SELECT * FROM diagnostics
            WHERE code = ? AND scope_type = ? AND scope_id = ?
              AND status = 'open'
            """,
            (code, scope_type, scope_id),
        ).fetchone()
        if row is None:
            return None
        return DiagnosticRecord(
            id=int(row["id"]),
            code=str(row["code"]),
            severity=DiagnosticSeverity(row["severity"]),
            scope_type=str(row["scope_type"]),
            scope_id=str(row["scope_id"]),
            status=DiagnosticStatus(row["status"]),
            approval_required=bool(row["approval_required"]),
            evidence=json.loads(row["evidence_json"]),
            recommendation=str(row["recommendation"]),
            first_seen_at=_parse_timestamp(row["first_seen_at"]),
            last_seen_at=_parse_timestamp(row["last_seen_at"]),
            occurrence_count=int(row["occurrence_count"]),
            resolved_at=None,
        )


def _diagnostic_remote_trade_ids(evidence: dict[str, object]) -> set[str]:
    remote_trade_ids: set[str] = set()
    single = evidence.get("remote_trade_id")
    if single is not None and str(single).strip():
        remote_trade_ids.add(str(single))
    multiple = evidence.get("remote_trade_ids")
    if isinstance(multiple, (list, tuple)):
        remote_trade_ids.update(
            str(value) for value in multiple if str(value).strip()
        )
    return remote_trade_ids


def _diagnostic_failure_evidence(row: Any) -> tuple[set[str], int]:
    evidence = json.loads(row["evidence_json"])
    return (
        _diagnostic_remote_trade_ids(evidence),
        int(evidence.get("unscoped_failure_count", 0)),
    )


def _exact_failures_are_persisted(
    diagnostic: Any,
    persisted_by_trade_id: dict[str, Any],
) -> bool:
    remote_trade_ids, unscoped_failure_count = _diagnostic_failure_evidence(
        diagnostic
    )
    return (
        bool(remote_trade_ids)
        and unscoped_failure_count == 0
        and remote_trade_ids.issubset(persisted_by_trade_id)
    )


def _all_failed_fees_are_complete(
    diagnostic: Any,
    persisted_by_trade_id: dict[str, Any],
    incomplete_fee_trade_ids: list[str],
) -> bool:
    remote_trade_ids, unscoped_failure_count = _diagnostic_failure_evidence(
        diagnostic
    )
    return (
        bool(remote_trade_ids)
        and unscoped_failure_count == 0
        and not incomplete_fee_trade_ids
        and remote_trade_ids.issubset(persisted_by_trade_id)
        and all(
            persisted_by_trade_id[trade_id]["fee_amount"] is not None
            for trade_id in remote_trade_ids
        )
    )


def _diagnostic_state_json(row: Any) -> str:
    return _canonical_json(
        {
            "approval_required": bool(row["approval_required"]),
            "occurrence_count": int(row["occurrence_count"]),
            "recommendation": row["recommendation"],
            "resolved_at": row["resolved_at"],
            "severity": row["severity"],
            "status": row["status"],
        }
    )


def _canonical_json(value: Any) -> str:
    return json.dumps(_json_ready(value), sort_keys=True, separators=(",", ":"))


def _json_ready(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value


def _normalize_timestamp(value: datetime) -> str:
    return _utc_datetime(value).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)


# ---------- Issue #56: t2_recheck_missing diagnostic lifecycle ----------

T2_RECHECK_MISSING_CODE = "t2_recheck_missing"
_USABLE_WINDOW_MARGIN = timedelta(seconds=60)  # kickoff - 60s = usable cutoff
_STALE_TTL = timedelta(hours=48)  # stale historical TTL for health display


@dataclass(frozen=True)
class T2RecheckResolution:
    """A resolved t2_recheck_missing diagnostic with terminal evidence."""
    diagnostic_id: int
    automation_run_id: str
    workflow_id: str
    market_id: str
    kickoff: str | None
    terminal_reason: str


@dataclass(frozen=True)
class T2RecheckSkip:
    """A diagnostic that remains open due to fail-closed safety."""
    diagnostic_id: int
    automation_run_id: str
    reason: str


@dataclass(frozen=True)
class T2RecheckReconcileReport:
    """Idempotent reconciliation outcome."""
    now: datetime
    dry_run: bool
    resolved: tuple[T2RecheckResolution, ...]
    skipped: tuple[T2RecheckSkip, ...]


def reconcile_t2_recheck_diagnostics(
    operations: OperationsStorage,
    *,
    now: datetime,
    dry_run: bool = False,
) -> T2RecheckReconcileReport:
    """Issue #56: idempotent, evidence-driven lifecycle reconciliation.

    For each open ``t2_recheck_missing`` diagnostic (scope_type=automation_run):
      - Resolves deterministically when terminal evidence is provable:
        * Market durably settled (local settlement record)
        * Past usable cutoff (kickoff - 60s, the #53/#55 boundary)
        * Owning workflow COMPLETED with no execution/monitoring obligation
      - Fail-closed keeps open when:
        * Automation_run not found (orphan scope)
        * Kickoff not determinable (no market, no finding.kickoff)
        * Execution ambiguity: non-terminal orders or valid approvals
        * Run not in terminal state (scheduled/running)

    Dry-run computes proposals without mutating; apply performs exactly
    the reported transitions and is idempotent (resolved diagnostics
    are never reprocessed).
    """
    now_utc = _utc_datetime(now)
    conn = operations.conn

    # Query open t2_recheck_missing diagnostics scoped to automation_runs
    rows = conn.execute(
        """
        SELECT id, scope_id
        FROM diagnostics
        WHERE code = ? AND scope_type = 'automation_run' AND status = 'open'
        ORDER BY id
        """,
        (T2_RECHECK_MISSING_CODE,),
    ).fetchall()

    resolved: list[T2RecheckResolution] = []
    skipped: list[T2RecheckSkip] = []

    for row in rows:
        diagnostic_id = int(row["id"])
        automation_run_id = str(row["scope_id"])

        # Fetch the owning automation_run and its workflow/market
        run = conn.execute(
            "SELECT * FROM automation_runs WHERE id = ?",
            (automation_run_id,),
        ).fetchone()
        if run is None:
            # Orphan scope: fail-closed, keep open
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason="orphan_scope",
                )
            )
            continue

        workflow_id = run["workflow_id"]
        market_id = run["scope_key"]

        # Run must be terminal (failed, missed, or completed)
        if run["status"] not in ("failed", "missed", "completed"):
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason="run_not_terminal",
                )
            )
            continue

        # Determine kickoff from markets.starts_at (durable) or finding_json.kickoff
        market = conn.execute(
            "SELECT starts_at FROM markets WHERE market_id = ?",
            (market_id,),
        ).fetchone()
        kickoff_str = market["starts_at"] if market else None
        if kickoff_str is None:
            # Fallback to finding_json.kickoff
            finding = json.loads(run["finding_json"])
            kickoff_str = finding.get("kickoff")

        kickoff = _parse_timestamp(kickoff_str) if kickoff_str else None

        # Fail-closed: kickoff unknown (cannot prove terminality)
        if kickoff is None:
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason="kickoff_unknown",
                )
            )
            continue

        # Fail-closed: execution ambiguity check
        # 1) Non-terminal orders for this market
        ambiguous = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM orders o
            JOIN strategies s ON o.strategy_id = s.id
            JOIN research_runs rr ON s.research_id = rr.id
            WHERE rr.market_id = ? AND o.status NOT IN
                  ('matched','filled','cancelled','expired','settled','rejected')
            """,
            (market_id,),
        ).fetchone()["cnt"]
        if ambiguous > 0:
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason="ambiguous_execution",
                )
            )
            continue

        # 2) Valid execution_approvals for this workflow
        ambiguous = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM execution_approvals
            WHERE workflow_id = ? AND invalidated_at IS NULL
            """,
            (workflow_id,),
        ).fetchone()["cnt"]
        if ambiguous > 0:
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason="ambiguous_execution",
                )
            )
            continue

        # Now check terminal evidence (resolve if any satisfied)
        resolved_reason = None

        # E2: Market durably settled
        settled = conn.execute(
            "SELECT COUNT(*) AS cnt FROM settlements WHERE market_id = ?",
            (market_id,),
        ).fetchone()["cnt"]
        if settled > 0:
            resolved_reason = "market_settled"
        # E1: Past usable cutoff (kickoff - 60s)
        elif now_utc >= kickoff - _USABLE_WINDOW_MARGIN:
            resolved_reason = "candidate_past_usable_cutoff"
        else:
            # E3: Workflow COMPLETED + no remaining obligation
            workflow = conn.execute(
                "SELECT status FROM workflow_runs WHERE id = ?",
                (workflow_id,),
            ).fetchone()
            if workflow and workflow["status"] == "completed":
                # Workflow terminal: obligation ended (T-2 recheck dead after kickoff)
                resolved_reason = "workflow_terminal"

        if resolved_reason is None:
            # No terminal evidence proven: live window or unproven
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason="live_window_open",
                )
            )
            continue

        # Terminal evidence proven: resolve
        if dry_run:
            resolved.append(
                T2RecheckResolution(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    workflow_id=workflow_id,
                    market_id=market_id,
                    kickoff=kickoff_str,
                    terminal_reason=resolved_reason,
                )
            )
        else:
            with conn:
                timestamp = _normalize_timestamp(now_utc)
                evidence_json = _canonical_json(
                    {
                        "diagnostic_id": diagnostic_id,
                        "code": T2_RECHECK_MISSING_CODE,
                        "workflow_id": workflow_id,
                        "market_id": market_id,
                        "automation_run_id": automation_run_id,
                        "kickoff": kickoff_str,
                        "terminal_reason": resolved_reason,
                        "resolved_by": "t2_recheck_diagnostic_reconcile",
                    }
                )
                # Get existing for audit trail
                existing = conn.execute(
                    "SELECT * FROM diagnostics WHERE id = ?",
                    (diagnostic_id,),
                ).fetchone()
                prior_state_json = _diagnostic_state_json(existing)
                # Update
                conn.execute(
                    """
                    UPDATE diagnostics
                    SET status = 'resolved', last_seen_at = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (timestamp, timestamp, diagnostic_id),
                )
                current = conn.execute(
                    "SELECT * FROM diagnostics WHERE id = ?",
                    (diagnostic_id,),
                ).fetchone()
                new_state_json = _diagnostic_state_json(current)
                # Record event
                conn.execute(
                    """
                    INSERT INTO diagnostic_events(
                        diagnostic_id, occurred_at, event_type, prior_state_json,
                        evidence_json, new_state_json
                    ) VALUES (?, ?, 'resolved', ?, ?, ?)
                    """,
                    (diagnostic_id, timestamp, prior_state_json, evidence_json, new_state_json),
                )
                resolved.append(
                    T2RecheckResolution(
                        diagnostic_id=diagnostic_id,
                        automation_run_id=automation_run_id,
                        workflow_id=workflow_id,
                        market_id=market_id,
                        kickoff=kickoff_str,
                        terminal_reason=resolved_reason,
                    )
                )

    return T2RecheckReconcileReport(
        now=now_utc,
        dry_run=dry_run,
        resolved=tuple(resolved),
        skipped=tuple(skipped),
    )
