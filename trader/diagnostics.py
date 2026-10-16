import json
import sqlite3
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

# Issue #127 P1: the system-scope Account Trust Gate code opened by
# AutoExecutionService on remote-side-effect failures.
AUTO_HALT_CODE = "auto_execution_halted"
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

    def account_unknown_obligations(self) -> dict[str, int]:
        """Issue #127 P1: count every account-level unknown obligation.

        An obligation exists when the remote side effect of an order is
        unproven: an order still in ``unknown_remote`` (paper orders are
        excluded — they have no remote side effect) or an open order-scope
        ``remote_order_detail_unavailable`` diagnostic. This is the SAME
        authority mark_remote_unknown() writes; no second reconciliation
        bookkeeping is introduced.
        """
        return _account_unknown_obligations(self.operations.conn)

    def try_auto_unhalt(
        self, *, now: datetime, source: str = "sync"
    ) -> dict[str, object]:
        """Issue #127 P1: bounded-reconciliation auto-unhalt of the gate.

        The caller (ExecutionService.sync) is the bounded reconciliation
        pass covering prepared remote_order_id lookups, remote open orders,
        trades/fills, positions and cash/collateral/account state. It must
        call this only when the pass completed without incomplete lookups
        or attribution errors (fail closed on any remote unavailability).

        Resolve rules (all required, review P1-1/P1-2):
          1. the open system halt is explicitly marked ``auto_reconcilable``
             (the durable #127 failure classes remote_submission_unknown /
             remote_confirmed_local_failure). Generic/unclassified
             fail-closed halts NEVER auto-resolve — manual only.
          2. every unknown order was authoritatively classified by remote
             state and the local ledger repaired (the obligations below are
             the residue of unclassified orders);
          3. aggregate account-level unknown obligations are ZERO — one
             successful per-order reconcile never releases the gate alone.

        Durable atomic authority (review P1-2): the aggregate-obligation
        read AND the diagnostic resolution happen inside ONE BEGIN
        IMMEDIATE transaction — a concurrent in-flight execution that
        adds an unknown obligation cannot slip between the read and the
        resolve; it either commits its obligation first (aggregate > 0,
        gate stays open) or finds the gate already resolved but its own
        post-boundary failure re-opens it.

        Resolution is durable: the diagnostic resolution event plus an
        audit record; nothing is silently deleted.
        """
        storage = self.operations.storage
        # Issue #127 review (non-blocker): the audit record is written in
        # the SAME transaction as the diagnostic resolve — a crash between
        # the two can no longer leave a resolved diagnostic without its
        # durable auto-resolve audit trail.
        with storage.transaction() as conn:
            halt_row = conn.execute(
                """
                SELECT id, evidence_json FROM diagnostics
                WHERE code = ? AND scope_type = 'system' AND status = 'open'
                LIMIT 1
                """,
                (AUTO_HALT_CODE,),
            ).fetchone()
            if halt_row is None:
                result: dict[str, object] = {
                    "halt_open": False,
                    "resolved": False,
                }
            else:
                result = self._try_auto_unhalt_in_transaction(
                    conn, halt_row, now=now, source=source
                )
            if result.get("resolved"):
                conn.execute(
                    """
                    INSERT INTO audit_events(created_at, kind, payload_json)
                    VALUES (?, ?, ?)
                    """,
                    (
                        _normalize_timestamp(now),
                        "auto_execution_halt_auto_resolved",
                        json.dumps(
                            _json_ready(
                                {
                                    "auto_unhalt": True,
                                    "source": source,
                                    "aggregate_obligations": 0,
                                    **{
                                        key: value
                                        for key, value in result.items()
                                        if key not in {"halt_open", "resolved"}
                                    },
                                    "proof": (
                                        "bounded reconciliation completed against "
                                        "authoritative remote order/trade/account "
                                        "state and every account-level unknown "
                                        "obligation is zero"
                                    ),
                                }
                            )
                        ),
                    ),
                )
            elif result.get("halt_open") and result.get("audit_incomplete"):
                conn.execute(
                    """
                    INSERT INTO audit_events(created_at, kind, payload_json)
                    VALUES (?, ?, ?)
                    """,
                    (
                        _normalize_timestamp(now),
                        "auto_execution_halt_reconcile_incomplete",
                        json.dumps(
                            _json_ready(
                                {
                                    "source": source,
                                    **{
                                        key: value
                                        for key, value in result.items()
                                        if key
                                        not in {
                                            "halt_open",
                                            "resolved",
                                            "audit_incomplete",
                                            "auto_reconcilable",
                                        }
                                    },
                                }
                            )
                        ),
                    ),
                )
        return result

    def _try_auto_unhalt_in_transaction(
        self,
        conn: sqlite3.Connection,
        halt_row: Any,
        *,
        now: datetime,
        source: str,
    ) -> dict[str, object]:
        """In-transaction resolve decision for one open system halt."""
        try:
            halt_evidence = json.loads(halt_row["evidence_json"] or "{}")
        except (TypeError, ValueError):
            halt_evidence = {}
        if not isinstance(halt_evidence, dict):
            halt_evidence = {}
        # P1-1: only halts explicitly opened by the #127 auto-reconcilable
        # failure classes may be auto-resolved; everything else (generic /
        # unclassified / manual) stays fail-closed for a human.
        if halt_evidence.get("auto_reconcilable") is not True:
            return {
                "halt_open": True,
                "resolved": False,
                "auto_reconcilable": False,
            }
        obligations = _account_unknown_obligations(conn)
        aggregate = sum(obligations.values())
        if aggregate > 0:
            return {
                "halt_open": True,
                "resolved": False,
                "audit_incomplete": True,
                **obligations,
                "aggregate_obligations": aggregate,
            }
        evidence = {
            "auto_unhalt": True,
            "source": source,
            "aggregate_obligations": 0,
            **obligations,
            "proof": (
                "bounded reconciliation completed against authoritative "
                "remote order/trade/account state and every account-level "
                "unknown obligation is zero"
            ),
        }
        self.operations.resolve_diagnostic_in_transaction(
            conn, int(halt_row["id"]), evidence=evidence, now=now
        )
        return {"halt_open": False, "resolved": True, **obligations}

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


def _account_unknown_obligations(conn: Any) -> dict[str, int]:
    """Count account-level unknown obligations on the given connection.

    Shared by the public ``account_unknown_obligations`` read and the
    in-transaction auto-unhalt re-check (issue #127 review P1-2): both
    must read the SAME authority.
    """
    unknown_orders = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM orders
            WHERE status = 'unknown_remote'
              AND (remote_order_id IS NULL
                   OR remote_order_id NOT LIKE 'paper-%')
            """
        ).fetchone()[0]
    )
    open_remote_detail = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM diagnostics
            WHERE code = ? AND scope_type = 'order' AND status = 'open'
            """,
            (REMOTE_DETAIL_CODE,),
        ).fetchone()[0]
    )
    # Issue #127 review P1-3: a durable non-paper ``pending_submit`` row
    # whose prepared remote order id is known is an account-trust
    # obligation too. It covers (a) an in-flight submission at the POST
    # boundary, (b) a remote-CONFIRMED submission whose local
    # submitted-ledger write failed (RemoteConfirmedLocalFailure before
    # the halt upsert), and (c) a crash anywhere around the side-effect
    # boundary — in all three the durable DB holds a row whose remote
    # outcome is unproven. The obligation clears automatically once
    # sync/reconcile moves the order to an authoritative terminal/live
    # state (status leaves ``pending_submit``).
    pending_submit_orders = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM orders
            WHERE status = 'pending_submit'
              AND remote_order_id IS NOT NULL
              AND remote_order_id NOT LIKE 'paper-%'
            """
        ).fetchone()[0]
    )
    return {
        "unknown_remote_orders": unknown_orders,
        "open_remote_order_diagnostics": open_remote_detail,
        "pending_submit_orders": pending_submit_orders,
    }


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

# Order statuses that are always unresolved exposure for the owning market.
_ALWAYS_UNRESOLVED_ORDER_STATUSES = (
    "live",
    "delayed",
    "pending_submit",
    "unknown_remote",
)

# Issue #416: order statuses that are terminal for approval-exemption
# purposes — the order can no longer carry an in-flight remote obligation.
# Everything else (live/delayed/pending_submit/unknown_remote/matched/
# filled/PAPER-without-paper-payload) fails closed below.
#
# "settled" is NOT redundant: it is a distinct terminal status returned by
# the Polymarket CLOB API for orders resolved at settlement (see
# trader/execution.py terminal-status sets), separate from "cancelled"/
# "expired" and distinct from market-level settlement.
#
# Trust premise (issue #416 review P2-2): the terminal-live exemption relies
# on local bookkeeping being truthful. It can misfire only if ALL of the
# following coincide: (a) the locally recorded terminal status is wrong,
# (b) the market is already durably settled, and (c) the order has no
# confirmed fills of its own. That triple coincidence is accepted residual
# risk; live orders are never exempted on bookkeeping alone.
_APPROVAL_EXEMPT_TERMINAL_ORDER_STATUSES = (
    "cancelled",
    "expired",
    "settled",  # CLOB terminal status, kept deliberately (see comment above)
)
# Matched/filled orders stay unresolved exposure until durable resolution.
_PRE_SETTLEMENT_UNRESOLVED_ORDER_STATUSES = (
    *_ALWAYS_UNRESOLVED_ORDER_STATUSES,
    "matched",
    "filled",
)


def _market_durable_resolution(
    conn: sqlite3.Connection, market_id: str | None
) -> bool:
    """Durable market terminal evidence.

    ``market_resolutions`` is the current authority; legacy ``settlements``
    rows remain compatible for historical data.
    """
    if not market_id:
        return False
    row = conn.execute(
        "SELECT 1 FROM market_resolutions WHERE market_id = ? LIMIT 1",
        (market_id,),
    ).fetchone()
    if row is not None:
        return True
    row = conn.execute(
        "SELECT 1 FROM settlements WHERE market_id = ? LIMIT 1",
        (market_id,),
    ).fetchone()
    return row is not None


def has_execution_ambiguity(
    conn: sqlite3.Connection, *, market_id: str | None, workflow_id: str | None
) -> bool:
    """Shared fail-closed execution/monitoring ambiguity predicate (#57 alignment).

    Used by both the t2_recheck_missing reconciler and the health check so
    the two can never disagree:

    * Any ``execution_approvals`` row for the workflow fails closed unless
      every row is individually proven terminal-safe (issue #416): an
      unconsumed approval may be mid-flight, a live (non-paper) consumed one
      has a live remote order, and even an invalidated one may have reached
      the venue before the local failure (identical authority to the #57
      lifecycle reconcile fail-closed rule). A consumed approval is
      terminal-safe only when its order is paper-only, the order's market
      has a durable resolution, and — for non-paper (live terminal) orders
      — the order has no confirmed fills of its own.
    * Workflow in ``EXECUTING`` or ``MONITORING`` stage fails closed: these
      are remote-obligation stages defined by the #57 lifecycle reconcile
      and represent live trading/position state that cannot be terminalized
      from cutoff/age alone.
    * Orders on the same market are unresolved exposure while active.
      Matched/filled orders additionally stay unresolved until the market
      has a durable resolution record (``market_resolutions`` authority,
      legacy ``settlements`` kept compatible), because their settlement
      outcome is not yet final.
    * Confirmed ``order_fills`` for the market are unresolved exposure while
      the market has no durable resolution, regardless of the terminal order
      status. A partially-filled-then-cancelled/expired order still carries
      position risk.
    """
    if workflow_id:
        if _workflow_approvals_ambiguous(conn, workflow_id):
            return True

        row = conn.execute(
            """
            SELECT 1 FROM workflow_runs
            WHERE id = ? AND stage IN ('executing', 'monitoring')
            LIMIT 1
            """,
            (workflow_id,),
        ).fetchone()
        if row is not None:
            return True

    market_resolved = _market_durable_resolution(conn, market_id)

    # Order statuses
    statuses = (
        _PRE_SETTLEMENT_UNRESOLVED_ORDER_STATUSES
        if not market_resolved
        else _ALWAYS_UNRESOLVED_ORDER_STATUSES
    )
    placeholders = ",".join("?" for _ in statuses)
    row = conn.execute(
        f"""
        SELECT 1
        FROM orders o
        JOIN strategies s ON o.strategy_id = s.id
        JOIN research_runs rr ON s.research_id = rr.id
        WHERE rr.market_id = ? AND o.status IN ({placeholders})
        LIMIT 1
        """,
        (market_id or "", *statuses),
    ).fetchone()
    if row is not None:
        return True

    # Confirmed fills for the market before durable resolution. Only a
    # confirmed fill is durable project-owned exposure; a non-confirmed
    # fill row is pending/unmatched bookkeeping and does not block.
    if not market_resolved:
        row = conn.execute(
            """
            SELECT 1
            FROM order_fills f
            JOIN orders o ON f.order_id = o.id
            JOIN strategies s ON o.strategy_id = s.id
            JOIN research_runs rr ON s.research_id = rr.id
            WHERE rr.market_id = ? AND f.status = 'confirmed'
            LIMIT 1
            """,
            (market_id or "",),
        ).fetchone()
        if row is not None:
            return True

    return False


def _workflow_approvals_ambiguous(
    conn: sqlite3.Connection, workflow_id: str
) -> bool:
    """Issue #416: per-approval terminal-safety evaluation.

    An approval row no longer blocks when ALL of the following hold:
      1. it is consumed and links to a durable order row (order_id NOT NULL);
      2. the order is paper-only (payload_json.paper_trading truthy or
         status = 'PAPER') or carries an otherwise terminal status
         (cancelled/expired/settled) -- no remote venue obligation can
         still be in flight;
      3. the order's market (via strategies -> research_runs) has a durable
         resolution, so settlement is final;
      4. for non-paper orders: no confirmed order_fills exist for that
         order itself. Paper fills are exempt from this check (issue #417
         review P3-1): a paper fill carries no real capital obligation, so
         a filled PAPER order on a durably settled market must not block
         the diagnostic forever.

    Any deviation (unconsumed/unlinked approval, live order, unresolved
    market, confirmed fills on a live order) keeps the fail-closed block.
    All rows must be terminal-safe for the workflow to pass.
    """
    rows = conn.execute(
        """
        SELECT a.order_id AS order_id
        FROM execution_approvals a
        WHERE a.workflow_id = ?
        """,
        (workflow_id,),
    ).fetchall()
    if not rows:
        return False

    for row in rows:
        if row["order_id"] is None:
            # Unconsumed or invalidated without a durable order link: the
            # approval may be mid-flight or may have reached the venue.
            return True

        order = conn.execute(
            "SELECT status, payload_json FROM orders WHERE id = ?",
            (row["order_id"],),
        ).fetchone()
        if order is None:
            # Approval consumed but order row missing: obligation unknown.
            return True

        try:
            payload = json.loads(order["payload_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        is_paper = bool(payload.get("paper_trading")) or order["status"] == "PAPER"
        terminal_live = order["status"] in _APPROVAL_EXEMPT_TERMINAL_ORDER_STATUSES
        if not (is_paper or terminal_live):
            # Live order: remote obligation may exist regardless of local
            # bookkeeping state.
            return True

        order_market = conn.execute(
            """
            SELECT rr.market_id AS market_id
            FROM orders o
            JOIN strategies s ON o.strategy_id = s.id
            JOIN research_runs rr ON s.research_id = rr.id
            WHERE o.id = ?
            LIMIT 1
            """,
            (row["order_id"],),
        ).fetchone()
        if order_market is None:
            # Cannot prove which market the order belongs to.
            return True

        if not _market_durable_resolution(conn, order_market["market_id"]):
            # Settlement outcome not final yet.
            return True

        if not is_paper:
            # Live (terminal-status) order: a confirmed fill still represents
            # a real executed obligation, so keep blocking. Paper orders skip
            # this check (issue #417 review P3-1) — paper fills have no real
            # capital obligation.
            fill = conn.execute(
                """
                SELECT 1
                FROM order_fills f
                WHERE f.order_id = ? AND f.status = 'confirmed'
                LIMIT 1
                """,
                (row["order_id"],),
            ).fetchone()
            if fill is not None:
                return True

    return False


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


@dataclass(frozen=True)
class _T2RecheckCandidateEvidence:
    """Terminal evidence proven for one candidate inside a single evaluation."""

    workflow_id: str
    market_id: str
    kickoff: str
    terminal_reason: str


def _evaluate_t2_recheck_candidate(
    conn: sqlite3.Connection,
    *,
    diagnostic_id: int,
    automation_run_id: str,
    now_utc: datetime,
) -> tuple[str | None, _T2RecheckCandidateEvidence | None]:
    """Evaluate one candidate from scratch on the given connection.

    Returns ``(skip_reason, None)`` when the diagnostic must stay open
    (fail-closed), or ``(None, evidence)`` when terminal evidence is proven.
    Shared verbatim by the scan phase and the apply-phase atomic recheck so
    a scan→apply race can never resolve on stale evidence.
    """
    row = conn.execute(
        "SELECT status FROM diagnostics WHERE id = ?", (diagnostic_id,)
    ).fetchone()
    if row is None or row["status"] != "open":
        return "diagnostic_not_open", None

    run = conn.execute(
        "SELECT * FROM automation_runs WHERE id = ?", (automation_run_id,)
    ).fetchone()
    if run is None:
        return "orphan_scope", None

    workflow_id = run["workflow_id"]
    market_id = run["scope_key"]

    # Run must be terminal (failed, missed, or completed)
    if run["status"] not in ("failed", "missed", "completed"):
        return "run_not_terminal", None

    # Kickoff from markets.starts_at (durable) or finding_json.kickoff
    market = conn.execute(
        "SELECT starts_at FROM markets WHERE market_id = ?", (market_id,)
    ).fetchone()
    kickoff_str = market["starts_at"] if market else None
    if kickoff_str is None:
        finding = json.loads(run["finding_json"])
        kickoff_str = finding.get("kickoff")

    kickoff = _parse_timestamp(kickoff_str) if kickoff_str else None
    if kickoff is None:
        return "kickoff_unknown", None

    # Fail-closed: shared execution ambiguity predicate (#57 alignment).
    # Any execution_approval row, plus matched/confirmed unresolved exposure
    # before durable settlement, keeps the diagnostic open.
    if has_execution_ambiguity(conn, market_id=market_id, workflow_id=workflow_id):
        return "ambiguous_execution", None

    # Terminal evidence (resolve when any is proven)
    resolved_reason: str | None = None

    # E2: durable market resolution. market_resolutions is the current
    # authority; legacy settlements rows remain compatible.
    if _market_durable_resolution(conn, market_id):
        resolved_reason = "market_resolved"
    # E1: past usable cutoff (kickoff - 60s, the #53/#55 boundary)
    elif now_utc >= kickoff - _USABLE_WINDOW_MARGIN:
        resolved_reason = "candidate_past_usable_cutoff"
    else:
        # E3: owning workflow COMPLETED with no remaining obligation
        workflow = conn.execute(
            "SELECT status FROM workflow_runs WHERE id = ?", (workflow_id,)
        ).fetchone()
        if workflow and workflow["status"] == "completed":
            resolved_reason = "workflow_terminal"

    if resolved_reason is None:
        return "live_window_open", None
    return None, _T2RecheckCandidateEvidence(
        workflow_id=workflow_id,
        market_id=market_id,
        kickoff=kickoff_str,
        terminal_reason=resolved_reason,
    )


def _resolution_from_evidence(
    diagnostic_id: int,
    automation_run_id: str,
    evidence: _T2RecheckCandidateEvidence,
) -> T2RecheckResolution:
    return T2RecheckResolution(
        diagnostic_id=diagnostic_id,
        automation_run_id=automation_run_id,
        workflow_id=evidence.workflow_id,
        market_id=evidence.market_id,
        kickoff=evidence.kickoff,
        terminal_reason=evidence.terminal_reason,
    )


def _apply_t2_recheck_resolution(
    conn: sqlite3.Connection,
    *,
    diagnostic_id: int,
    automation_run_id: str,
    evidence: _T2RecheckCandidateEvidence,
    now_utc: datetime,
) -> None:
    """Resolve one diagnostic and append its audit event on ``conn``.

    Must be called inside the caller's write transaction so the resolution
    UPDATE and the audit event commit atomically.
    """
    timestamp = _normalize_timestamp(now_utc)
    evidence_json = _canonical_json(
        {
            "diagnostic_id": diagnostic_id,
            "code": T2_RECHECK_MISSING_CODE,
            "workflow_id": evidence.workflow_id,
            "market_id": evidence.market_id,
            "automation_run_id": automation_run_id,
            "kickoff": evidence.kickoff,
            "terminal_reason": evidence.terminal_reason,
            "resolved_by": "t2_recheck_diagnostic_reconcile",
        }
    )
    existing = conn.execute(
        "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
    ).fetchone()
    prior_state_json = _diagnostic_state_json(existing)
    conn.execute(
        """
        UPDATE diagnostics
        SET status = 'resolved', last_seen_at = ?, resolved_at = ?
        WHERE id = ?
        """,
        (timestamp, timestamp, diagnostic_id),
    )
    current = conn.execute(
        "SELECT * FROM diagnostics WHERE id = ?", (diagnostic_id,)
    ).fetchone()
    new_state_json = _diagnostic_state_json(current)
    conn.execute(
        """
        INSERT INTO diagnostic_events(
            diagnostic_id, occurred_at, event_type, prior_state_json,
            evidence_json, new_state_json
        ) VALUES (?, ?, 'resolved', ?, ?, ?)
        """,
        (diagnostic_id, timestamp, prior_state_json, evidence_json, new_state_json),
    )


def reconcile_t2_recheck_diagnostics(
    operations: OperationsStorage,
    *,
    now: datetime,
    dry_run: bool = False,
) -> T2RecheckReconcileReport:
    """Issue #56: idempotent, evidence-driven lifecycle reconciliation.

    For each open ``t2_recheck_missing`` diagnostic (scope_type=automation_run):
      - Resolves deterministically when terminal evidence is provable:
        * Durable market resolution (market_resolutions authority, legacy
          settlements compatible)
        * Past usable cutoff (kickoff - 60s, the #53/#55 boundary)
        * Owning workflow COMPLETED with no execution/monitoring obligation
      - Fail-closed keeps open when:
        * Automation_run not found (orphan scope) or not terminal
        * Kickoff not determinable (no market, no finding.kickoff)
        * Execution ambiguity (shared predicate with health, #57 aligned):
          any execution_approval row, non-terminal orders, or matched/filled
          unresolved exposure before durable resolution

    Dry-run computes proposals without mutating. Apply opens a
    ``BEGIN IMMEDIATE`` transaction per candidate and re-proves all evidence
    inside it (#57-style): a scan→apply race — another writer committing
    orders/approvals/resolutions between the scan and the apply — fails
    closed instead of resolving on stale evidence. Apply is idempotent
    (resolved diagnostics are never reprocessed).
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

        skip, evidence = _evaluate_t2_recheck_candidate(
            conn,
            diagnostic_id=diagnostic_id,
            automation_run_id=automation_run_id,
            now_utc=now_utc,
        )
        if skip is not None or evidence is None:
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason=skip or "unevaluated",
                )
            )
            continue

        if dry_run:
            resolved.append(
                _resolution_from_evidence(diagnostic_id, automation_run_id, evidence)
            )
            continue

        # Apply: BEGIN IMMEDIATE + atomic evidence recheck (#57 style).
        apply_skip: str | None = None
        apply_evidence: _T2RecheckCandidateEvidence | None = None
        with operations.storage.transaction() as tx:
            apply_skip, apply_evidence = _evaluate_t2_recheck_candidate(
                tx,
                diagnostic_id=diagnostic_id,
                automation_run_id=automation_run_id,
                now_utc=now_utc,
            )
            if apply_skip is None and apply_evidence is not None:
                _apply_t2_recheck_resolution(
                    tx,
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    evidence=apply_evidence,
                    now_utc=now_utc,
                )

        if apply_skip is not None or apply_evidence is None:
            skipped.append(
                T2RecheckSkip(
                    diagnostic_id=diagnostic_id,
                    automation_run_id=automation_run_id,
                    reason=apply_skip or "unevaluated",
                )
            )
            continue
        resolved.append(
            _resolution_from_evidence(
                diagnostic_id, automation_run_id, apply_evidence
            )
        )

    return T2RecheckReconcileReport(
        now=now_utc,
        dry_run=dry_run,
        resolved=tuple(resolved),
        skipped=tuple(skipped),
    )
