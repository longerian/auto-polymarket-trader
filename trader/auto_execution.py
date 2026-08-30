from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from trader.approvals import ApprovalService, ApprovalSnapshot
from trader.config import AppConfig
from trader.diag_log import log_operation_failure
from trader.execution import (
    ExecutionRejected,
    PreSubmissionFailure,
    RemoteConfirmedLocalFailure,
    RemoteSubmissionUnknown,
    safe_rejection_reason,
)
from trader.models import ExecutionMode
from trader.operations_models import DiagnosticSeverity
from trader.risk_v2 import check_order_circuit_breaker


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
    # R5 (PR #118 P0-3): per-market aggregate authority (#110 §8.3-1)
    market_used: Decimal = Decimal("0")
    per_market_limit: Decimal = Decimal("0")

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
        except PreSubmissionFailure as exc:
            # Issue #127 P0: the failure is PROVEN pre-POST by the
            # side-effect boundary owner (ExecutionService) — the remote
            # submission call was never attempted, so the remote side
            # effect is zero. Candidate/workflow scoped only: do NOT open
            # the system-wide auto_execution_halted gate; the existing T-2
            # candidate/workflow durable retry authority owns the retry.
            # Guarded by the #127 side-effect tiering suite.
            self._audit(
                "auto_execution_failed",
                workflow_id,
                strategy_id,
                decision,
                now,
                error_type=type(exc).__name__,
                failure_class=exc.failure_class,
            )
            raise
        except (
            RemoteSubmissionUnknown,
            RemoteConfirmedLocalFailure,
        ) as exc:
            # Issue #127 P0: failures at/after the POST side-effect boundary
            # carry an unprovable-zero remote/account obligation and MUST
            # open the system-wide Account Trust Gate (auto_execution_halted).
            # P1 (review P1-1): these are exactly the #127 failure classes
            # whose unknown obligations a completed bounded reconciliation
            # pass can prove to zero — the durable ``auto_reconcilable``
            # marker is the ONLY signal try_auto_unhalt() trusts.
            # Generic/unclassified halts never carry it and stay manual
            # fail-closed (#112/#114 posture unchanged).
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
                    "failure_class": exc.failure_class,
                    "auto_reconcilable": True,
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
                failure_class=exc.failure_class,
            )
            raise
        except Exception as exc:
            # Issue #127 P0: fail-closed default for anything the boundary
            # owner did not classify — the remote side effect cannot be
            # proven zero, so the gate opens (unchanged #112/#114 posture).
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
    log_operation_failure(exc)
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
    per_market_limit = min(
        equity * policy.per_market_fraction, policy.per_market_cap_usd
    )
    # R5 (PR #118 P0-3): the v1/auto daily authority is the CUMULATIVE
    # daily-ORIGINATED book (#110 §8.2): a settled same-day match no
    # longer releases capacity — with the order-count gate demoted,
    # the unresolved-only ``risk_totals`` reading would re-open the
    # same-day recycling hole. The v2 experimental PAPER book is
    # excluded (real portfolio/global safety stays enforced via the
    # unresolved authority below).
    from trader.risk_v2 import (
        daily_originated_risk,
        per_market_originated_risk,
    )
    from trader.strategy_versions import ImplementationGeneration

    daily_used = daily_originated_risk(
        storage, now.date(),
        exclude_generation=ImplementationGeneration.EDGE_SIZED_V2.value,
    )
    market_used = per_market_originated_risk(
        storage, snapshot.market_id,
        exclude_generation=ImplementationGeneration.EDGE_SIZED_V2.value,
    )
    _, unresolved_used = storage.risk_totals(now.date())
    orders_today = storage.auto_order_count(now.date())

    common = {
        "max_loss": max_loss,
        "max_loss_fraction": fraction,
        "automatic_limit": automatic_limit,
        "hard_limit": hard_limit,
        "daily_used": daily_used,
        "daily_limit": daily_limit,
        "market_used": market_used,
        "per_market_limit": per_market_limit,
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
    # R4 (#110 acceptance 7, PR #118): the order-count gate is DEMOTED
    # — the amount-based budgets (hard limit, daily fraction,
    # unresolved fraction) plus the cumulative daily-originated /
    # per-market / unresolved risk authorities are the economic
    # eligibility gate. Order counts far above them can only mean an
    # operational anomaly, handled by the circuit breaker below (high
    # runaway thresholds: counterfactual unlimited, paper 200/day,
    # live 50/day). A tripped breaker opens a durable diagnostic and
    # fails closed.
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
    # R4 (PR #118, R3 P0-2): the v1 live auto path is NOT coupled to
    # the v2 paper risk book. The A/B experiment keeps one isolated
    # simulated book per implementation generation (see risk_v2): v2
    # paper commitments never consume the v1 budget and never add
    # v2-scoped rejection reasons to a v1 decision. The v2 paper
    # pipeline applies its own generation-scoped authority
    # (evaluate_risk_v2 with generation=EDGE_SIZED_V2).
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
    if market_used + max_loss > per_market_limit:
        review.append(
            "per-market aggregate max loss budget would be exceeded"
        )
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
    """The Account Trust Gate read for auto-policy eligibility.

    Issue #127 review P1-2: fail closed on BOTH authorities —
    1. an open system-scope ``auto_execution_halted`` diagnostic; or
    2. durable account-unknown residue: any non-paper order still in
       ``unknown_remote``, any open order-scope
       ``remote_order_detail_unavailable`` diagnostic, or any non-paper
       ``pending_submit`` order whose prepared remote order id is known
       (review P1-3: the remote side effect may already be confirmed).

    (2) is the underlying safety authority: ``mark_remote_unknown``
    persists the unknown obligation BEFORE the exception propagates up
    to the AutoExecutionService system-halt upsert, so a crash in that
    window leaves residue without the system diagnostic — this read
    still blocks new submissions (fail closed regardless of write
    ordering).
    """
    conn = operations.conn
    halt_row = conn.execute(
        """
        SELECT 1 FROM diagnostics
        WHERE code = 'auto_execution_halted' AND status = 'open'
        LIMIT 1
        """
    ).fetchone()
    if halt_row is not None:
        return True
    unknown_residue_row = conn.execute(
        """
        SELECT 1 FROM orders
        WHERE status = 'unknown_remote'
          AND (remote_order_id IS NULL
               OR remote_order_id NOT LIKE 'paper-%')
        LIMIT 1
        """
    ).fetchone()
    if unknown_residue_row is not None:
        return True
    # Issue #127 review P1-3: a durable non-paper pending_submit row with
    # a known prepared remote order id closes the gate as well — the
    # crash window between a remote-CONFIRMED POST and the local
    # submitted-ledger write leaves exactly this residue (with or without
    # the system halt upsert having landed). It clears once sync/reconcile
    # moves the order to an authoritative terminal/live state.
    pending_submit_row = conn.execute(
        """
        SELECT 1 FROM orders
        WHERE status = 'pending_submit'
          AND remote_order_id IS NOT NULL
          AND remote_order_id NOT LIKE 'paper-%'
        LIMIT 1
        """
    ).fetchone()
    if pending_submit_row is not None:
        return True
    open_remote_detail_row = conn.execute(
        """
        SELECT 1 FROM diagnostics
        WHERE code = 'remote_order_detail_unavailable'
          AND scope_type = 'order' AND status = 'open'
        LIMIT 1
        """
    ).fetchone()
    return open_remote_detail_row is not None
