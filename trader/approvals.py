import hmac
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from trader.diag_log import log_operation_failure
from trader.execution import (
    ExecutionRejected,
    PreSubmissionFailure,
    RemoteConfirmedLocalFailure,
    SafeOperatorError,
    StrategyPreflightReport,
    safe_rejection_reason,
)
from trader.models import ExecutionMode

EXACT_APPROVAL_PHRASES = frozenset({"批准当前策略", "approve the current strategy"})
AUTO_POLICY_PHRASE = "auto-policy:pilot-v1"


class ApprovalSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    workflow_id: str
    strategy_id: str
    strategy_key: str
    strategy_version: str
    mode: str
    market_id: str
    event_id: str
    token_id: str
    covered_outcomes: tuple[str, ...]
    target_size: Decimal
    limit_price: Decimal
    current_ask: Decimal
    maximum_cost: Decimal
    max_loss: Decimal
    worst_case_fee: Decimal
    fee_rate: Decimal
    fee_exponent: int
    fee_source: str
    cash: Decimal
    equity: Decimal
    collateral_allowance: Decimal
    open_orders: int
    positions: int
    risk_budget: Decimal
    side: str
    expires_at: datetime
    research_id: str
    market_snapshot_id: int
    preflight_at: datetime
    funder_address: str
    signature_type: int
    execution_mode: str
    max_loss_fraction: Decimal = Decimal("1")
    reference_capital: Decimal | None = None
    cash_reserve: Decimal | None = None

    @field_validator("preflight_at")
    @classmethod
    def _aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            raise ValueError("preflight_at must be an aware UTC timestamp")
        return value

    @field_validator("expires_at")
    @classmethod
    def _normalize_aware_expiry(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must be timezone-aware")
        return value.astimezone(UTC)

    @field_validator("side")
    @classmethod
    def _normalize_side(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("order side is required")
        return normalized

    @field_validator("fee_source")
    @classmethod
    def _normalize_fee_source(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("fee source is required")
        return normalized

    @field_validator("funder_address")
    @classmethod
    def _normalize_funder(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("funder address is required")
        return normalized

    @property
    def fingerprint(self) -> str:
        return approval_fingerprint(self)


def approval_fingerprint(snapshot: ApprovalSnapshot) -> str:
    payload = snapshot.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return sha256(encoded.encode("utf-8")).hexdigest()


class ApprovalService:
    def __init__(self, execution: Any, operations: Any):
        self.execution = execution
        self.operations = operations
        self._prepared: dict[tuple[str, str], ApprovalSnapshot] = {}

    def prepare_snapshot(
        self,
        workflow_id: str,
        strategy_id: str,
        now: datetime,
        *,
        preflight_at: datetime | None = None,
    ) -> ApprovalSnapshot:
        snapshot = self._build_snapshot(
            workflow_id,
            strategy_id,
            now,
            now if preflight_at is None else preflight_at,
        )
        self._prepared[(workflow_id, strategy_id)] = snapshot
        return snapshot

    def approve_and_execute(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
        now: datetime,
    ):
        if phrase not in EXACT_APPROVAL_PHRASES:
            raise ExecutionRejected(
                "execution requires an exact approval phrase: "
                "批准当前策略 or approve the current strategy"
            )

        return self._execute_prepared(
            workflow_id,
            strategy_id,
            fingerprint,
            phrase,
            now,
            approved=True,
        )

    def execute_automatic(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        now: datetime,
    ):
        trading = getattr(getattr(self.execution, "config", None), "trading", None)
        if trading is None or trading.mode is not ExecutionMode.AUTO:
            raise ExecutionRejected("automatic execution mode is disabled")
        return self._execute_prepared(
            workflow_id,
            strategy_id,
            fingerprint,
            AUTO_POLICY_PHRASE,
            now,
            approved=False,
        )

    def _execute_prepared(
        self,
        workflow_id: str,
        strategy_id: str,
        fingerprint: str,
        phrase: str,
        now: datetime,
        *,
        approved: bool,
    ):

        key = (workflow_id, strategy_id)
        shown = self._prepared.get(key)
        if shown is None or not hmac.compare_digest(fingerprint, shown.fingerprint):
            raise ExecutionRejected("approval snapshot changed")

        try:
            approval_id = self.operations.claim_approval(
                workflow_id, strategy_id, fingerprint, phrase, now
            )
        except ExecutionRejected:
            self._prepared.pop(key, None)
            raise
        except Exception as exc:
            # Issue #127 P0-1: the claim happens strictly BEFORE
            # ExecutionService.execute() — before any order row is
            # created and before post_prepared_gtd can be attempted —
            # so a DB/network failure here is PROVEN pre-submit (remote
            # side effect = 0 by construction). The boundary owner
            # (ApprovalService) classifies it PreSubmissionFailure so
            # AutoExecutionService never mistakes it for a remote
            # side-effect failure and opens the system auto halt.
            self._prepared.pop(key, None)
            raise PreSubmissionFailure(
                "pre-submission failure: approval claim failed before "
                "any execution attempt"
            ) from exc

        def guard(preflight: StrategyPreflightReport) -> None:
            current = self._snapshot_from_preflight(
                workflow_id,
                strategy_id,
                preflight,
                shown.preflight_at,
            )
            if not hmac.compare_digest(fingerprint, current.fingerprint):
                raise ExecutionRejected("approval snapshot changed")

        try:
            remote = self.execution.execute(
                strategy_id,
                approved=approved,
                now=now,
                preflight_guard=guard,
            )
        except Exception as exc:
            self._prepared.pop(key, None)
            reason = _safe_failure_reason(exc)
            self.operations.invalidate_approval(approval_id, reason, now)
            raise

        self._prepared.pop(key, None)
        # ── Issue #127 P0: remote submission is CONFIRMED at this point;
        # a failure of the approval consume / local-order finalization is
        # an account-level unknown obligation (remote-confirmed-local-
        # incomplete), never a retryable pre-submit condition.
        try:
            local_order_id = self.execution.storage.local_order_id_for_remote_order(
                str(remote.order_id)
            )
            self.operations.consume_approval(approval_id, local_order_id)
        except Exception as exc:
            reason = (
                "remote submission finalization failed: "
                f"{_safe_failure_reason(exc)}"
            )
            self.operations.invalidate_approval(approval_id, reason, now)
            raise RemoteConfirmedLocalFailure(
                "remote submission confirmed but approval finalization failed"
            ) from exc
        return remote

    def _build_snapshot(
        self,
        workflow_id: str,
        strategy_id: str,
        now: datetime,
        preflight_at: datetime,
    ) -> ApprovalSnapshot:
        preflight = self.execution.preflight_strategy(strategy_id, now)
        return self._snapshot_from_preflight(
            workflow_id,
            strategy_id,
            preflight,
            preflight_at,
        )

    def _snapshot_from_preflight(
        self,
        workflow_id: str,
        strategy_id: str,
        preflight: StrategyPreflightReport,
        preflight_at: datetime,
    ) -> ApprovalSnapshot:
        self._require_ready(preflight)
        strategy, _ = self.execution.storage.load_executable_strategy(strategy_id)
        draft = preflight.draft
        if draft is None:
            raise ExecutionRejected("approval preflight has no executable draft")

        token_id = str(getattr(strategy, "instrument_token_id", ""))
        if not token_id or token_id != draft.token_id:
            raise ExecutionRejected("approval strategy token changed")

        funder = getattr(self.execution.live, "configured_funder", None)
        signature_type = getattr(self.execution.live, "configured_signature_type", None)
        if not isinstance(funder, str) or not funder.strip():
            raise ExecutionRejected("configured funder is unavailable")
        if not isinstance(signature_type, int) or isinstance(signature_type, bool):
            raise ExecutionRejected("configured signature type is unavailable")

        maximum_cost = _required_decimal(preflight.maximum_cost, "maximum cost")
        loss_fraction = preflight.max_loss_fraction or Decimal("1")
        reference_capital = preflight.reference_capital or (
            maximum_cost / loss_fraction
        )
        cash_reserve = (
            preflight.cash_reserve
            if preflight.cash_reserve is not None
            else reference_capital - maximum_cost
        )

        return ApprovalSnapshot(
            workflow_id=workflow_id,
            strategy_id=strategy_id,
            strategy_key=str(getattr(strategy, "strategy_key", "")),
            strategy_version=str(getattr(strategy, "strategy_version", "")),
            mode=preflight.mode,
            market_id=str(getattr(strategy, "market_id", "")),
            event_id=str(getattr(strategy, "event_id", "")),
            token_id=token_id,
            covered_outcomes=preflight.covered_outcomes,
            target_size=_required_decimal(preflight.target_size, "target size"),
            limit_price=preflight.limit_price,
            current_ask=_required_decimal(preflight.current_ask, "current ask"),
            maximum_cost=maximum_cost,
            max_loss=_required_decimal(preflight.max_loss, "maximum loss"),
            worst_case_fee=_required_decimal(
                preflight.worst_case_fee,
                "worst-case fee",
            ),
            fee_rate=_required_decimal(preflight.fee_rate, "fee rate"),
            fee_exponent=_required_int(preflight.fee_exponent, "fee exponent"),
            fee_source=_required_text(preflight.fee_source, "fee source"),
            cash=_required_decimal(preflight.cash, "cash"),
            equity=_required_decimal(preflight.equity, "equity"),
            collateral_allowance=_required_decimal(
                preflight.collateral_allowance,
                "collateral allowance",
            ),
            open_orders=preflight.open_orders,
            positions=preflight.positions,
            risk_budget=_required_decimal(preflight.risk_budget, "risk budget"),
            side=draft.side,
            expires_at=_required_expiry(draft.expires_at),
            research_id=str(getattr(strategy, "research_id", "")),
            market_snapshot_id=int(getattr(strategy, "market_snapshot_id", 0)),
            preflight_at=preflight_at,
            funder_address=funder,
            signature_type=signature_type,
            execution_mode=preflight.execution_mode,
            max_loss_fraction=loss_fraction,
            reference_capital=reference_capital,
            cash_reserve=cash_reserve,
        )

    @staticmethod
    def _require_ready(preflight: StrategyPreflightReport) -> None:
        if preflight.ready is True:
            return
        reason = "; ".join(preflight.blockers) or "strategy preflight is not ready"
        raise ExecutionRejected(reason)


def _required_decimal(value: Decimal | None, name: str) -> Decimal:
    if value is None:
        raise ExecutionRejected(f"approval preflight {name} is unavailable")
    return value


def _required_expiry(value: datetime | None) -> datetime:
    if value is None:
        raise ExecutionRejected("approval order expiry is unavailable")
    return value


def _required_int(value: int | None, name: str) -> int:
    if value is None:
        raise ExecutionRejected(f"approval preflight {name} is unavailable")
    return value


def _required_text(value: str | None, name: str) -> str:
    if value is None or not value.strip():
        raise ExecutionRejected(f"approval preflight {name} is unavailable")
    return value


def _safe_failure_reason(exc: Exception) -> str:
    if isinstance(exc, SafeOperatorError):
        return f"{exc.code}: {exc.public_message}"
    if isinstance(exc, ExecutionRejected):
        # Issue #94 observability: persist the rejection message only when
        # every component is from the fixed safe vocabulary (bounded stable
        # mapping, see trader.execution.safe_rejection_reason); otherwise
        # collapse to the sanitized generic form.
        reason = safe_rejection_reason(exc)
        if reason is not None:
            return f"ExecutionRejected: {reason}"
    log_operation_failure(exc)
    return f"{type(exc).__name__}: operation failed"
