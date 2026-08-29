from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from trader.approvals import ApprovalService, ApprovalSnapshot
from trader.config import AppConfig
from trader.execution import ExecutionRejected, safe_rejection_reason
from trader.models import ExecutionMode
from trader.operations_models import DiagnosticSeverity
from trader.risk_v2 import (
    RiskCapsV2,
    check_order_circuit_breaker,
    evaluate_risk_v2,
)


class AutoDecisionStatus(StrEnum):
    ELIGIBLE = "eligible"
    DISABLED = "disabled"
    MANUAL_REVIEW = "manual_review"
    REJECTED = "rejected"
    HALTED = "halted"


@dataclass(frozen=True)
class AutoPolicyDecision:
    status: AutoDecisionStatus
    reasons: tuple[str, ...]
    max_loss: Decimal
    max_loss_fraction: Decimal
    automatic_limit: Decimal
    hard_limit: Decimal
    daily_used: Decimal
    daily_limit: Decimal
    unresolved_used: Decimal
    unresolved_limit: Decimal
    orders_today: int

    @property
    def eligible(self) -> bool:
        return self.status is AutoDecisionStatus.ELIGIBLE


@dataclass(frozen=True)
class AutoExecutionResult:
    decision: AutoPolicyDecision
    snapshot: ApprovalSnapshot
    remote_order_id: str | None = None
    remote_status: str | None = None


class AutoExecutionService:
    def __init__(
        self,
        config: AppConfig,
        storage: Any,
        operations: Any,
        approval: ApprovalService,
    ):
        self.config = config
        self.storage = storage
        self.operations = operations
        self.approval = approval

    def execute(
        self,
        workflow_id: str,
        strategy_id: str,
        *,
        preflight_at: datetime,
        now: datetime,
    ) -> AutoExecutionResult:
        snapshot = self.approval.prepare_snapshot(
            workflow_id,
            strategy_id,
            now,
            preflight_at=preflight_at,
        )
        decision = evaluate_auto_policy(
            self.config,
            snapshot,
            self.storage,
            self.operations,
            now,
        )
        if not decision.eligible:
            self._audit(
                "auto_execution_skipped",
                workflow_id,
                strategy_id,
                decision,
                now,
            )
            return AutoExecutionResult(decision=decision, snapshot=snapshot)
        try:
            remote = self.approval.execute_automatic(
                workflow_id,
                strategy_id,
                snapshot.fingerprint,
                now,
            )
        except ExecutionRejected as exc:
            # Deterministic pre-submit rejection (issue #94 / Class A).
            #
            # Invariant: every production-path `raise ExecutionRejected` in
            # trader/approvals.py and trader/execution.py occurs strictly
            # BEFORE ExecutionService.execute() reaches reserve_submission()
            # (i.e. before any order row is created or a remote/paper order
            # is submitted). See the raise-site audit in issue #94. Such
            # rejections carry no unresolved order/risk obligation, so they
            # are recorded as a workflow/strategy-scoped failure and must NOT
            # open or reopen the system-wide `auto_execution_halted`
            # diagnostic. Guarded by tests:
            # test_execution_rejected_is_presubmit_and_does_not_halt_globally
            # and the pre-submit invariant regression suite.
            self._audit(
                "auto_execution_failed",
                workflow_id,
                strategy_id,
                decision,
                now,
                error_type=type(exc).__name__,
                reason=_safe_rejection_reason(exc),
            )
            raise
        except Exception as exc:
            self.operations.upsert_diagnostic(
                code="auto_execution_halted",
                severity=DiagnosticSeverity.CRITICAL,
                scope_type="system",
                scope_id="auto-trading",
                approval_required=True,
                evidence={
                    "workflow_id": workflow_id,
                    "strategy_id": strategy_id,
                    "error_type": type(exc).__name__,
                },
                recommendation=(
                    "Inspect the failed or unknown order state and explicitly "
                    "resolve the halt before another automatic attempt."
                ),
                now=now,
            )
            self._audit(
                "auto_execution_failed",
                workflow_id,
                strategy_id,
                decision,
                now,
                error_type=type(exc).__name__,
            )
            raise
        self._audit(
            "auto_execution_submitted",
            workflow_id,
            strategy_id,
            decision,
            now,
            remote_order_id=str(remote.order_id),
        )
        return AutoExecutionResult(
            decision=decision,
            snapshot=snapshot,
            remote_order_id=str(remote.order_id),
            remote_status=str(remote.status),
        )

    def _audit(
        self,
        event_type: str,
        workflow_id: str,
        strategy_id: str,
        decision: AutoPolicyDecision,
        now: datetime,
        **extra: str,
    ) -> None:
        self.storage.record_audit(
            event_type,
            {
                "workflow_id": workflow_id,
                "strategy_id": strategy_id,
                "policy_status": decision.status.value,
                "reasons": decision.reasons,
                "max_loss": decision.max_loss,
                "max_loss_fraction": decision.max_loss_fraction,
                "daily_used": decision.daily_used,
                "daily_limit": decision.daily_limit,
                "unresolved_used": decision.unresolved_used,
                "unresolved_limit": decision.unresolved_limit,
                "orders_today": decision.orders_today,
                **extra,
            },
            now,
        )


def _safe_rejection_reason(exc: Exception) -> str:
    """Sanitized rejection reason for durable audit records (issue #94).

    Delegates to trader.execution.safe_rejection_reason: the message is
    persisted only when every component is from the fixed safe vocabulary
    (bounded stable mapping). Any dynamic/provider content collapses to the
    sanitized generic form — no secrets or raw exchange errors can enter
    durable logs.
    """
    reason = safe_rejection_reason(exc)
    if reason is not None:
        return reason
    return f"{type(exc).__name__}: operation failed"


def evaluate_auto_policy(
    config: AppConfig,
    snapshot: ApprovalSnapshot,
    storage: Any,
    operations: Any,
    now: datetime,
) -> AutoPolicyDecision:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(UTC)
    policy = config.auto_trading
    equity = snapshot.equity
    max_loss = snapshot.max_loss
    fraction = max_loss / equity if equity > 0 else Decimal("1")
    automatic_limit = min(
        equity * policy.max_trade_fraction,
        policy.max_trade_cap_usd,
    )
    hard_limit = min(
        equity * policy.hard_trade_fraction,
        policy.hard_trade_cap_usd,
    )
    daily_limit = min(equity * policy.daily_fraction, policy.daily_cap_usd)
    unresolved_limit = min(
        equity * policy.unresolved_fraction,
        policy.unresolved_cap_usd,
    )
    daily_used, unresolved_used = storage.risk_totals(now.date())
    orders_today = storage.auto_order_count(now.date())

    common = {
        "max_loss": max_loss,
        "max_loss_fraction": fraction,
        "automatic_limit": automatic_limit,
        "hard_limit": hard_limit,
        "daily_used": daily_used,
        "daily_limit": daily_limit,
        "unresolved_used": unresolved_used,
        "unresolved_limit": unresolved_limit,
        "orders_today": orders_today,
    }
    if not policy.enabled or config.trading.mode is not ExecutionMode.AUTO:
        return AutoPolicyDecision(
            AutoDecisionStatus.DISABLED,
            ("automatic trading is disabled",),
            **common,
        )
    if _auto_halt_is_open(operations):
        return AutoPolicyDecision(
            AutoDecisionStatus.HALTED,
            ("automatic trading is halted by an open diagnostic",),
            **common,
        )

    rejected: list[str] = []
    if equity <= 0:
        rejected.append("account equity is unavailable")
    if max_loss > hard_limit:
        rejected.append("trade exceeds the automatic hard loss limit")
    if snapshot.strategy_key != config.trading.active_strategy_key:
        rejected.append("strategy key is not the configured active strategy")
    if snapshot.execution_mode != ExecutionMode.AUTO.value:
        rejected.append("strategy preflight is not in automatic mode")
    if snapshot.side != "BUY" or len(snapshot.covered_outcomes) != 1:
        rejected.append("automatic policy only supports one-outcome BUY orders")
    if now - snapshot.preflight_at > timedelta(
        seconds=policy.max_preflight_age_seconds
    ):
        rejected.append("automatic preflight is stale")
    if now >= snapshot.expires_at:
        rejected.append("automatic order has expired")
    # Issue #110 Phase D + R1 (PR #118 P0-1): the order-count gate is
    # RESTORED as a normal eligibility gate (conservative
    # ``max_orders_per_day``). The relaxed "fix risk semantics first,
    # then relax counts" sequencing was shipped in the wrong order:
    # counts may only be relaxed AFTER the cumulative
    # daily-originated-risk authority is the real pre-submit gate and
    # has proven itself. Until then: fail-closed on the count gate too.
    if orders_today >= policy.max_orders_per_day:
        rejected.append("automatic daily order count is exhausted")
    # Operational runaway circuit breaker (tightened thresholds):
    # tripping it means a scheduler/duplicate-submit/strategy
    # explosion anomaly — open a durable diagnostic and fail-closed.
    breaker_mode = "paper" if config.trading.paper_trading else "live"
    breaker_ok, breaker_reason = check_order_circuit_breaker(
        breaker_mode, orders_today=orders_today
    )
    if not breaker_ok:
        rejected.append(
            f"operational order circuit breaker: {breaker_reason}"
        )
        operations.upsert_diagnostic(
            code="order_circuit_breaker",
            severity=DiagnosticSeverity.CRITICAL,
            scope_type="system",
            scope_id="auto-trading",
            approval_required=True,
            evidence={
                "orders_today": orders_today,
                "mode": breaker_mode,
                "reason": breaker_reason,
            },
            recommendation=(
                "Investigate the runaway order source (scheduler "
                "duplicate runs / duplicate submissions / strategy "
                "explosion) before re-enabling automatic trading."
            ),
            now=now,
        )
    # R1 (PR #118 P0-1) + R2 (PR #118 P0-1): the v2 risk authority
    # (cumulative daily-originated risk that settlement never
    # releases, per-market aggregate max loss, unresolved portfolio
    # cap) is a HARD fail-closed pre-submit gate on the SAME
    # pre-submit path as the legacy limits — but ONLY when the v2
    # strategy generation is explicitly ENABLED. With
    # ``strategy_v2.enabled=False`` (the default) the v1.1.1 path is
    # exact-compatible: evaluate_risk_v2 is not even invoked, so no
    # v2 reason can appear in any v1 decision.
    if config.strategy_v2.enabled:
        try:
            risk_caps = RiskCapsV2(
                per_market_cap_usd=config.strategy_v2.per_market_cap_usd,
                daily_originated_cap_usd=config.strategy_v2.daily_originated_cap_usd,
                unresolved_cap_usd=config.strategy_v2.unresolved_cap_usd,
            )
            risk_decision = evaluate_risk_v2(
                storage,
                market_id=snapshot.market_id,
                proposed_max_loss=max_loss,
                day=now.date(),
                caps=risk_caps,
            )
        except Exception as exc:  # noqa: BLE001 — authority unavailable
            rejected.append(
                f"risk v2 pre-submit authority unavailable: fail-closed "
                f"({type(exc).__name__})"
            )
        else:
            rejected.extend(risk_decision.reasons)
    if rejected:
        return AutoPolicyDecision(
            AutoDecisionStatus.REJECTED,
            tuple(rejected),
            **common,
        )

    review: list[str] = []
    if max_loss > automatic_limit:
        review.append("trade exceeds the unattended 1% loss limit")
    if daily_used + max_loss > daily_limit:
        review.append("automatic daily loss budget would be exceeded")
    if unresolved_used + max_loss > unresolved_limit:
        review.append("automatic unresolved-risk budget would be exceeded")
    if review:
        return AutoPolicyDecision(
            AutoDecisionStatus.MANUAL_REVIEW,
            tuple(review),
            **common,
        )
    return AutoPolicyDecision(
        AutoDecisionStatus.ELIGIBLE,
        (),
        **common,
    )


def _auto_halt_is_open(operations: Any) -> bool:
    row = operations.conn.execute(
        """
        SELECT 1 FROM diagnostics
        WHERE code = 'auto_execution_halted' AND status = 'open'
        LIMIT 1
        """
    ).fetchone()
    return row is not None
