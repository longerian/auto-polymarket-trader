import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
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
        for fill in attributed_fills:
            self.operations.storage.upsert_order_fill(local_order_id, fill, now)

        confirmed = self.operations.conn.execute(
            """
            SELECT price, size, fee_amount
            FROM order_fills
            WHERE order_id = ? AND status = 'confirmed'
            ORDER BY id
            """,
            (local_order_id,),
        ).fetchall()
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
        resolvable_codes = []
        if attributed_fills:
            resolvable_codes.append("fill_attribution_error")
        if attributed_fills and all(
            fill.get("fee_amount") is not None for fill in attributed_fills
        ):
            resolvable_codes.append("fill_fee_reconstruction_incomplete")

        resolved_ids: list[int] = []
        repair_evidence = {
            "local_order_id": local_order_id,
            "authoritative_trade_ids": [
                str(fill["remote_trade_id"]) for fill in attributed_fills
            ],
            "confirmed_fills": len(confirmed),
            "confirmed_size": str(confirmed_size),
            "confirmed_cost": str(confirmed_cost),
        }
        for code in resolvable_codes:
            diagnostic = self._open_diagnostic(code, "order", str(local_order_id))
            if diagnostic is None:
                continue
            self._record_repair_event(diagnostic, repair_evidence, now)
            resolved = self.operations.resolve_diagnostic(
                diagnostic.id,
                evidence=repair_evidence,
                now=now,
            )
            resolved_ids.append(resolved.id)
        if not resolved_ids:
            diagnostic = self.open(
                code="local_derived_state_repair",
                severity=DiagnosticSeverity.INFO,
                scope_type="order",
                scope_id=str(local_order_id),
                approval_required=False,
                evidence=repair_evidence,
                recommendation="No remote action is required for this local repair.",
                now=now,
            )
            self._record_repair_event(diagnostic, repair_evidence, now)
            resolved = self.operations.resolve_diagnostic(
                diagnostic.id,
                evidence=repair_evidence,
                now=now,
            )
            resolved_ids.append(resolved.id)
        return RepairSummary(
            local_order_id=local_order_id,
            fills_upserted=len(attributed_fills),
            confirmed_fills=len(confirmed),
            confirmed_size=str(confirmed_size),
            confirmed_cost=str(confirmed_cost),
            diagnostics_resolved=tuple(resolved_ids),
            repaired_at=_utc_datetime(now),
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

    def _record_repair_event(
        self,
        diagnostic: DiagnosticRecord,
        evidence: dict[str, object],
        now: datetime,
    ) -> None:
        row = self.operations.conn.execute(
            "SELECT * FROM diagnostics WHERE id = ?", (diagnostic.id,)
        ).fetchone()
        with self.operations.storage.transaction() as conn:
            conn.execute(
                """
                INSERT INTO diagnostic_events(
                    diagnostic_id, occurred_at, event_type, prior_state_json,
                    evidence_json, new_state_json
                ) VALUES (?, ?, 'repaired', ?, ?, ?)
                """,
                (
                    diagnostic.id,
                    _normalize_timestamp(now),
                    _diagnostic_state_json(row),
                    _canonical_json(evidence),
                    _diagnostic_state_json(row),
                ),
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
