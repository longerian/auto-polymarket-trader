import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from trader.diagnostics import DiagnosticService
from trader.operations_models import DiagnosticSeverity
from trader.operations_storage import OperationsStorage

MISMATCH_CODE = "token_cash_reconciliation_mismatch"
AMBIGUOUS_CODE = "token_cash_reconciliation_ambiguous"
UNAVAILABLE_CODE = "token_cash_reconciliation_unavailable"
REDEMPTION_GRACE = timedelta(hours=48)


@dataclass(frozen=True)
class CashReconciliationSummary:
    checked: int
    matched: int
    pending: int
    mismatched: int
    ambiguous: int
    unavailable: int


class CashReconciliationService:
    def __init__(self, storage: Any):
        self.storage = storage
        self.diagnostics = DiagnosticService(OperationsStorage(storage))

    def reconcile(self, now: datetime) -> CashReconciliationSummary:
        now = _utc(now)
        remote = self.storage.latest_remote_account_state() or {}
        positions = _position_sizes(remote.get("positions", []))
        project = _project_groups(self.storage)
        external = _external_groups(self.storage)
        redemptions = _redemptions(self.storage)
        status_counts = {
            "matched": 0,
            "pending": 0,
            "mismatch": 0,
            "ambiguous": 0,
            "unavailable": 0,
        }

        for key, group in project.items():
            condition_id, token_id = key
            outcome = group["outcome"]
            scope_id = f"{condition_id or 'unknown'}:{token_id}"
            project_shares = group["project_shares"]
            expected_payout = group["expected_payout"]
            remote_shares = positions.get(token_id, Decimal("0"))
            attribution_key = (condition_id, outcome)
            condition_external = external.get(attribution_key, {})
            external_shares = condition_external.get(token_id, Decimal("0"))
            observed_redemption = redemptions.get(attribution_key, Decimal("0"))
            status = _status(
                condition_id=condition_id,
                project_token_count=int(group["condition_token_count"]),
                has_external_activity=bool(condition_external),
                project_shares=project_shares,
                remote_shares=remote_shares,
                expected_payout=expected_payout,
                observed_redemption=observed_redemption,
                resolved_at=group["resolved_at"],
                now=now,
            )
            evidence = {
                "strategy_ids": sorted(group["strategy_ids"]),
                "condition_id": condition_id,
                "token_id": token_id,
                "outcome": outcome,
                "project_shares": str(project_shares),
                "external_shares": str(external_shares),
                "remote_shares": str(remote_shares),
                "expected_payout": (
                    None if expected_payout is None else str(expected_payout)
                ),
                "observed_redemption": str(observed_redemption),
                "same_condition_external_activity": bool(condition_external),
                "status": status,
            }
            self.storage.save_token_reconciliation(
                {
                    **evidence,
                    "evidence": evidence,
                },
                now,
            )
            self._update_diagnostics(status, scope_id, evidence, now)
            status_counts[status] += 1

        return CashReconciliationSummary(
            checked=len(project),
            matched=status_counts["matched"],
            pending=status_counts["pending"],
            mismatched=status_counts["mismatch"],
            ambiguous=status_counts["ambiguous"],
            unavailable=status_counts["unavailable"],
        )

    def _update_diagnostics(
        self,
        status: str,
        scope_id: str,
        evidence: dict[str, object],
        now: datetime,
    ) -> None:
        if status == "mismatch":
            self.diagnostics.open(
                code=MISMATCH_CODE,
                severity=DiagnosticSeverity.BLOCKER,
                scope_type="token",
                scope_id=scope_id,
                approval_required=True,
                evidence=evidence,
                recommendation=(
                    "Synchronize account activity and positions; do not rely on "
                    "strategy cash P&L until the payout difference is explained."
                ),
                now=now,
            )
        else:
            self.diagnostics.resolve(
                code=MISMATCH_CODE,
                scope_type="token",
                scope_id=scope_id,
                evidence=evidence,
                now=now,
            )

        if status == "ambiguous":
            self.diagnostics.open(
                code=AMBIGUOUS_CODE,
                severity=DiagnosticSeverity.WARNING,
                scope_type="token",
                scope_id=scope_id,
                approval_required=False,
                evidence=evidence,
                recommendation=(
                    "Review platform-direct trades for this condition; exact "
                    "project payout attribution is intentionally withheld."
                ),
                now=now,
            )
        else:
            self.diagnostics.resolve(
                code=AMBIGUOUS_CODE,
                scope_type="token",
                scope_id=scope_id,
                evidence=evidence,
                now=now,
            )

        if status == "unavailable":
            self.diagnostics.open(
                code=UNAVAILABLE_CODE,
                severity=DiagnosticSeverity.WARNING,
                scope_type="token",
                scope_id=scope_id,
                approval_required=False,
                evidence=evidence,
                recommendation=(
                    "Synchronize authoritative fills containing the market "
                    "condition id before cash reconciliation."
                ),
                now=now,
            )
        else:
            self.diagnostics.resolve(
                code=UNAVAILABLE_CODE,
                scope_type="token",
                scope_id=scope_id,
                evidence=evidence,
                now=now,
            )


def _project_groups(storage: Any) -> dict[tuple[str | None, str], dict[str, Any]]:
    rows = storage.conn.execute(
        """
        SELECT orders.strategy_id, order_fills.token_id, order_fills.side,
               order_fills.size, order_fills.payload_json,
               strategy_results.payout, strategy_results.resolved_at
        FROM order_fills
        JOIN orders ON orders.id = order_fills.order_id
        LEFT JOIN strategy_results
          ON strategy_results.strategy_id = orders.strategy_id
        WHERE order_fills.status = 'confirmed'
          AND orders.status != 'PAPER'
        ORDER BY order_fills.id
        """
    ).fetchall()
    groups: dict[tuple[str | None, str], dict[str, Any]] = {}
    condition_tokens: dict[tuple[str | None, str | None], set[str]] = {}
    for row in rows:
        condition_id = _condition_id(row["payload_json"])
        outcome = _outcome(row["payload_json"])
        token_id = str(row["token_id"])
        condition_tokens.setdefault((condition_id, outcome), set()).add(token_id)
        group = groups.setdefault(
            (condition_id, token_id),
            {
                "project_shares": Decimal("0"),
                "strategy_ids": set(),
                "strategy_payouts": {},
                "resolved_at": None,
                "outcome": outcome,
            },
        )
        direction = Decimal("1") if str(row["side"]).upper() == "BUY" else Decimal("-1")
        group["project_shares"] += direction * Decimal(str(row["size"]))
        strategy_id = str(row["strategy_id"])
        group["strategy_ids"].add(strategy_id)
        if row["payout"] is not None:
            group["strategy_payouts"][strategy_id] = Decimal(str(row["payout"]))
            group["resolved_at"] = _parse_time(row["resolved_at"])
    for (condition_id, _), group in groups.items():
        payouts = group.pop("strategy_payouts")
        group["expected_payout"] = (
            sum(payouts.values(), Decimal("0")) if payouts else None
        )
        group["condition_token_count"] = len(
            condition_tokens[(condition_id, group["outcome"])]
        )
    return groups


def _external_groups(
    storage: Any,
) -> dict[tuple[str | None, str | None], dict[str, Decimal]]:
    rows = storage.conn.execute(
        """
        SELECT token_id, side, size, payload_json
        FROM external_fills
        WHERE status NOT IN ('failed','cancelled','canceled')
        """
    ).fetchall()
    result: dict[tuple[str | None, str | None], dict[str, Decimal]] = {}
    for row in rows:
        condition_id = _condition_id(row["payload_json"])
        outcome = _outcome(row["payload_json"])
        token_id = str(row["token_id"])
        direction = Decimal("1") if str(row["side"]).upper() == "BUY" else Decimal("-1")
        by_token = result.setdefault((condition_id, outcome), {})
        by_token[token_id] = by_token.get(token_id, Decimal("0")) + (
            direction * Decimal(str(row["size"]))
        )
    return result


def _redemptions(
    storage: Any,
) -> dict[tuple[str | None, str | None], Decimal]:
    rows = storage.conn.execute(
        """
        SELECT condition_id, usdc_size, payload_json FROM account_activities
        WHERE activity_type = 'REDEEM'
        """
    ).fetchall()
    result: dict[tuple[str | None, str | None], Decimal] = {}
    for row in rows:
        condition_id = row["condition_id"]
        key = (condition_id, _outcome(row["payload_json"]))
        result[key] = result.get(key, Decimal("0")) + Decimal(
            str(row["usdc_size"])
        )
    return result


def _position_sizes(positions: object) -> dict[str, Decimal]:
    result: dict[str, Decimal] = {}
    if not isinstance(positions, list):
        return result
    for position in positions:
        if not isinstance(position, dict):
            continue
        token = position.get("asset") or position.get("token_id")
        if token is None:
            continue
        result[str(token)] = result.get(str(token), Decimal("0")) + Decimal(
            str(position.get("size") or "0")
        )
    return result


def _condition_id(payload_json: str) -> str | None:
    try:
        payload = json.loads(payload_json)
    except (TypeError, json.JSONDecodeError):
        return None
    value = payload.get("market") or payload.get("conditionId") or payload.get(
        "condition_id"
    )
    text = "" if value is None else str(value).strip()
    return text or None


def _outcome(payload_json: str) -> str | None:
    try:
        payload = json.loads(payload_json)
    except (TypeError, json.JSONDecodeError):
        return None
    value = payload.get("outcome")
    text = "" if value is None else str(value).strip().casefold()
    return text or None


def _status(
    *,
    condition_id: str | None,
    project_token_count: int,
    has_external_activity: bool,
    project_shares: Decimal,
    remote_shares: Decimal,
    expected_payout: Decimal | None,
    observed_redemption: Decimal,
    resolved_at: datetime | None,
    now: datetime,
) -> str:
    if condition_id is None:
        return "unavailable"
    if has_external_activity or project_token_count != 1:
        return "ambiguous"
    if expected_payout is None:
        return "pending"
    if observed_redemption == expected_payout:
        return "matched"
    if expected_payout > observed_redemption and remote_shares >= project_shares:
        return "pending"
    if resolved_at is not None and now - resolved_at <= REDEMPTION_GRACE:
        return "pending"
    return "mismatch"


def _parse_time(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return _utc(parsed)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(UTC)
