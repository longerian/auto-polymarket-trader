import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from hashlib import sha256
from types import SimpleNamespace
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PaperTradeResult:
    """Returned by ExecutionService when paper_trading=True.

    Mimics the remote order response shape so upstream code
    (approvals, operations) can treat it like a real fill.
    """
    order_id: str
    token_id: str
    side: str
    price: Decimal
    size: Decimal
    status: str = "PAPER"
    created_at: datetime = None  # type: ignore[assignment]

    @property
    def taking_order_id(self) -> str:
        return self.order_id

from trader.diagnostics import REMOTE_DETAIL_CODE, DiagnosticService
from trader.fees import (
    FeeDescriptorError,
    fee_inclusive_cost,
    platform_fee_per_share,
)
from trader.models import ExecutionMode, OrderDraft
from trader.operations_models import DiagnosticSeverity
from trader.operations_storage import OperationsStorage
from trader.polymarket_live import PlatformFeeUnavailable
from trader.reconciliation import (
    ReconciliationError,
    attribute_trade,
    external_fill_from_trade,
    normalize_order_status,
    reconstruct_platform_fee,
)


class ExecutionRejected(RuntimeError):
    """Deterministic, pre-submit execution rejection.

    Issue #94 invariant: production code must only raise this BEFORE
    ExecutionService.execute() reaches reserve_submission() — i.e. before
    any order row is created or a remote/paper order is submitted. Messages
    are expected to come from the fixed vocabulary below; persistence of the
    raw message is gated by safe_rejection_reason().
    """


# Fixed, safe-by-construction rejection vocabulary (issue #94).
# Preflight blocker strings (trader/execution.py) ...
SAFE_REJECTION_BLOCKERS: frozenset[str] = frozenset(
    {
        "geographic restriction blocks trading",
        "collateral balance is unavailable or zero",
        "collateral allowance is unavailable or zero",
        "daily risk capacity is unavailable or exhausted",
        "open risk capacity is unavailable or exhausted",
        "strategy is not ready",
        "strategy definition is not live",
        "strategy is not the active trading strategy",
        "strategy expired",
        "90-minute rules not verified",
        "market is not open",
        "current ask is unavailable",
        "approved maximum price exceeded",
        "tick size is unavailable",
        "price does not align with tick size",
        "minimum order size is unavailable or invalid",
        "already submitted",
        "strategy risk budget multiplier is invalid",
        "authoritative platform fee is unavailable",
        "risk budget is unavailable or zero",
        "approved limit price is invalid",
        "risk-sized order is below market minimum",
    }
)
# ... and standalone raise-site literals (trader/approvals.py + execution.py).
SAFE_REJECTION_MESSAGES: frozenset[str] = frozenset(
    {
        "automatic execution mode is disabled",
        "approval snapshot changed",
        "approval preflight has no executable draft",
        "approval strategy token changed",
        "configured funder is unavailable",
        "configured signature type is unavailable",
        "approval order expiry is unavailable",
        "manual mode requires explicit approval",
        "approved token is not available",
        "strategy preflight is not ready",
    }
)


def safe_rejection_reason(exc: BaseException) -> str | None:
    """Return the rejection message if — and only if — every component is
    from the fixed safe vocabulary; otherwise None (caller must collapse).

    This is the bounded stable mapping required by issue #94 review: a
    blocker join is persisted only when all ';'-separated parts match
    SAFE_REJECTION_BLOCKERS; standalone messages must match
    SAFE_REJECTION_MESSAGES exactly. Any dynamic/provider content falls
    back to the sanitized generic form.
    """
    text = str(exc).strip()
    if not text or len(text) > 500:
        return None
    if text in SAFE_REJECTION_MESSAGES:
        return text
    parts = [part.strip() for part in text.split(";")]
    if parts and all(part in SAFE_REJECTION_BLOCKERS for part in parts):
        return text
    return None

class SafeOperatorError(ExecutionRejected):
    def __init__(self, code: str, public_message: str):
        self.code = code
        self.public_message = public_message
        super().__init__(public_message)


# ── Issue #127 P0: execution side-effect failure classification ──────────────
#
# Core invariant: ONLY failures that cannot be proven to have zero remote
# side effect may open the system-scope ``auto_execution_halted`` gate.
# The exception TYPE is not a reliable boundary — the authority is the
# execution phase / persisted state at the side-effect boundary
# (``post_prepared_gtd``). These classes are raised by the layer that owns
# the boundary (ExecutionService.execute / ApprovalService finalization);
# AutoExecutionService only consumes the semantics and must never guess
# them from a generic exception class whitelist.


class AutoHaltSideEffectFailure(RuntimeError):
    """Base class for the #127 side-effect-tiered execution failures."""

    failure_class = "side_effect_unclassified"


class PreSubmissionFailure(AutoHaltSideEffectFailure):
    """Non-deterministic failure PROVEN strictly before ``post_prepared_gtd``.

    Covers preflight data fetches, ``prepare_gtd`` (local signature
    preparation) and the local reserve/prepared persistence. The remote
    submission call was never attempted, so the remote side effect is zero
    by construction. Candidate/workflow scoped; must NOT open the global
    auto-execution halt; retries belong to the existing T-2 durable retry
    authority.
    """

    failure_class = "pre_submission"


class RemoteSubmissionUnknown(AutoHaltSideEffectFailure):
    """``post_prepared_gtd`` was attempted with no trusted remote result.

    The remote order outcome is unknown (transport ambiguity / timeout /
    provider error after the POST boundary). Live trading MUST open the
    system-scope halt (Account Trust Gate) and the order enters the
    unknown_remote reconciliation authority.
    """

    failure_class = "remote_submission_unknown"


class RemoteConfirmedLocalFailure(AutoHaltSideEffectFailure):
    """Remote submission confirmed but a local authority write failed.

    ``mark_order_submitted``, the approval consume/finalization or another
    local ledger write failed after the remote order was confirmed.
    Account-level unknown obligation: MUST open the system-scope halt and
    reconcile.
    """

    failure_class = "remote_confirmed_local_failure"


@dataclass(frozen=True)
class SyncSummary:
    open_orders: int
    trades: int
    positions: int
    cash: Decimal | None = None
    position_value: Decimal | None = None
    equity: Decimal | None = None
    collateral_allowance: Decimal | None = None
    account_config_matches: bool | None = None
    reconciled_orders: int = 0
    confirmed_fills: int = 0
    incomplete_orders: int = 0
    attribution_errors: int = 0
    external_fills: int = 0


@dataclass(frozen=True)
class LivePreflightReport:
    ready: bool
    execution_mode: str
    geo_blocked: bool
    geo_country: str
    geo_region: str
    cash: Decimal | None
    position_value: Decimal | None
    equity: Decimal | None
    collateral_allowance: Decimal | None
    account_config_matches: bool | None
    open_orders: int
    positions: int
    daily_remaining: Decimal | None
    open_remaining: Decimal | None
    next_trade_budget: Decimal | None
    blockers: tuple[str, ...]


@dataclass(frozen=True)
class StrategyPreflightReport:
    ready: bool
    strategy_id: str
    mode: str
    covered_outcomes: tuple[str, ...]
    execution_mode: str
    geo_blocked: bool
    account_config_matches: bool | None
    cash: Decimal | None
    equity: Decimal | None
    collateral_allowance: Decimal | None
    open_orders: int
    positions: int
    limit_price: Decimal
    current_ask: Decimal | None
    tick_size: Decimal | None
    min_order_size: Decimal | None
    minimum_required_cost: Decimal | None
    risk_budget: Decimal | None
    target_size: Decimal | None
    principal: Decimal | None
    worst_case_fee: Decimal | None
    maximum_cost: Decimal | None
    fee_rate: Decimal | None
    fee_exponent: int | None
    fee_source: str | None
    share_shortfall: Decimal | None
    budget_shortfall: Decimal | None
    max_loss: Decimal | None
    profit_if_hit: Decimal | None
    blockers: tuple[str, ...]
    draft: OrderDraft | None
    max_loss_fraction: Decimal | None = None
    reference_capital: Decimal | None = None
    cash_reserve: Decimal | None = None


@dataclass(frozen=True)
class CancelSummary:
    canceled: tuple[str, ...]
    not_canceled: tuple[str, ...]
    sync: SyncSummary


def idempotency_key(draft: OrderDraft) -> str:
    expires = draft.expires_at.isoformat() if draft.expires_at else ""
    value = (
        f"{draft.strategy_id}|{draft.token_id}|{draft.side}|"
        f"{draft.price}|{draft.size}|{expires}"
    )
    return sha256(value.encode("utf-8")).hexdigest()


PAPER_ORDER_ID_PREFIX = "paper-"


def is_paper_order(tracked: dict[str, Any]) -> bool:
    """Canonical paper-order identity (issue #92).

    The discriminator is the ``paper-`` remote-order-id prefix — NOT the
    current ``[trading].paper_trading`` config, because historical paper
    orders must remain identifiable after a future switch to live mode.
    """
    return str(tracked.get("remote_order_id") or "").startswith(
        PAPER_ORDER_ID_PREFIX
    )


def paper_payload_flag(tracked: dict[str, Any]) -> bool | None:
    """Read ``paper_trading`` from the tracked order's payload, if present.

    Returns True/False when the flag exists, None when payload is missing
    or unparseable (no consistency signal available).
    """
    raw = tracked.get("payload_json")
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    flag = payload.get("paper_trading")
    if isinstance(flag, bool):
        return flag
    return None


def reject_ab_rollout_cash_execution(storage: Any, strategy_id: str) -> None:
    """Issue #110 terminal hardening C1/C2 — fail-closed guard.

    The A/B rollout generations (v1.1.1 dual-paper baseline and the
    EDGE_SIZED_V2 challenger) are PAPER-ONLY by construction. Any
    attempt to push them through the cash/remote execution path is
    rejected here, BEFORE preflight, BEFORE the paper-intercept, and
    BEFORE any remote client is touched — regardless of the global
    ``trading.paper_trading`` flag.

    Discriminators (payload SSOT, no id-prefix magic for v1):
    - strategy payload ``generation`` == the REGISTERED EDGE_SIZED_V2
      generation (v2 challenger commitments), or
    - the strategy already carries a canonical A/B paper order
      (``ab_rollout`` marker / ``paper-`` remote id) — the v1.1.1
      baseline books.
    """
    from trader.strategy_versions import ImplementationGeneration

    conn = getattr(storage, "conn", None)
    if conn is None:
        # storage without a DB surface (test fakes) cannot carry an
        # A/B paper book — nothing to reject here.
        return
    strategy_row = conn.execute(
        "SELECT payload_json FROM strategies WHERE id = ?",
        (strategy_id,),
    ).fetchone()
    if strategy_row is not None and strategy_row["payload_json"]:
        try:
            payload = json.loads(strategy_row["payload_json"])
        except (TypeError, ValueError):
            payload = None
        if (
            isinstance(payload, dict)
            and payload.get("generation")
            == ImplementationGeneration.EDGE_SIZED_V2.value
        ):
            raise ExecutionRejected(
                f"strategy {strategy_id} belongs to the EDGE_SIZED_V2 "
                "paper-only A/B rollout: cash/remote execution is "
                "structurally rejected (issue #110 hardening)"
            )
    order_row = conn.execute(
        """
        SELECT 1 FROM orders
        WHERE strategy_id = ?
          AND (json_extract(payload_json, '$.ab_rollout') IS NOT NULL
               OR json_extract(payload_json, '$.generation') IS NOT NULL)
        LIMIT 1
        """,
        (strategy_id,),
    ).fetchone()
    if order_row is not None:
        raise ExecutionRejected(
            f"strategy {strategy_id} already carries a canonical "
            "paper order from the A/B rollout: cash/remote execution "
            "is structurally rejected (issue #110 hardening)"
        )


#: R9 (PR #118, P0-1): sentinel for "the frozen reference equity was
#: not bound" — the paper baseline preflight REQUIRES the checkpoint
#: binding; the finalize always provides it.
_EQUITY_NOT_BOUND = object()


class ExecutionService:
    def __init__(self, config: Any, storage: Any, public: Any, live: Any):
        self.config = config
        self.storage = storage
        self.public = public
        self.live = live

    def execute(
        self,
        strategy_id: str,
        approved: bool,
        now: datetime,
        *,
        preflight_guard: Callable[[StrategyPreflightReport], None] | None = None,
    ):
        # Issue #110 hardening C1/C2: the A/B rollout generations are
        # paper-only by construction — fail closed before ANY branch
        # (manual/paper/remote) can touch them.
        reject_ab_rollout_cash_execution(self.storage, strategy_id)
        if self._manual_mode and not approved:
            raise ExecutionRejected("manual mode requires explicit approval")
        # ── Issue #127 P0: pre-submission phase ───────────────────────────
        # Preflight (including remote market/fee reads) happens strictly
        # before the POST boundary. Deterministic business rejections stay
        # ExecutionRejected (#94 invariant); any other non-deterministic
        # failure here is classified PreSubmissionFailure because the remote
        # submission call was never attempted (remote side effect = 0).
        try:
            preflight = self.preflight_strategy(strategy_id, now)
            if not preflight.ready or preflight.draft is None:
                raise ExecutionRejected("; ".join(preflight.blockers))
            draft = preflight.draft
            if preflight_guard is not None:
                preflight_guard(preflight)
        except ExecutionRejected:
            raise
        except Exception as exc:
            raise PreSubmissionFailure(
                "pre-submission failure: post_prepared_gtd was not attempted"
            ) from exc

        # ── paper-trading intercept ──────────────────────────────
        paper_cfg = getattr(getattr(self, 'config', None), 'trading', None)
        if paper_cfg is not None and getattr(paper_cfg, 'paper_trading', False):
            logger.info(
                "PAPER MODE — skipping real order for strategy %s "
                "(token=%s side=%s price=%s size=%s)",
                strategy_id, draft.token_id, draft.side, draft.price, draft.size,
            )
            paper_order_id = f"paper-{strategy_id}-{int(now.timestamp())}"
            paper_raw = {
                "paper_trading": True,
                "token_id": draft.token_id,
                "side": str(draft.side),
                "price": str(draft.price),
                "size": str(draft.size),
                "strategy_id": strategy_id,
                "created_at": now.isoformat(),
            }
            # Write to DB so the full chain (settle/reconcile/review) works
            local_id = self.storage.reserve_submission(
                idempotency_key(draft) + "|paper", strategy_id, now.isoformat()
            )
            self.storage.mark_order_prepared(
                local_id, paper_order_id, draft, now.isoformat()
            )
            self.storage.mark_order_submitted(
                local_id,
                SimpleNamespace(
                    order_id=paper_order_id,
                    status="PAPER",
                    raw=paper_raw,
                ),
                now.isoformat(),
            )
            logger.info("PAPER MODE — recorded order %s in DB (local_id=%s)", paper_order_id, local_id)
            return SimpleNamespace(
                order_id=paper_order_id,
                status="PAPER",
                raw=paper_raw,
            )
        # ── end paper-trading intercept ───────────────────────────

        # ── Issue #127 P0: prepare + local persistence, still strictly
        # pre-POST. ``prepare_gtd`` only builds the signed payload locally;
        # reserve/prepared persistence failures also happen before any
        # remote side effect can exist.
        try:
            prepared = self.live.prepare_gtd(draft)
            # Issue #127 P0-2: reserve + prepared persistence is ONE atomic
            # local transaction on real Storage — a prepared-write failure
            # rolls the pending_submit row back too, so no durable half-
            # reserved row survives to deadlock the next T-2 retry
            # (has_active_submission / idempotency-key uniqueness).
            # Legacy two-step storages (paper path / test fakes without
            # the atomic surface) keep the previous behavior.
            reserve_and_prepare = getattr(
                self.storage, "reserve_and_prepare_submission", None
            )
            if reserve_and_prepare is not None:
                local_id = reserve_and_prepare(
                    idempotency_key(draft),
                    strategy_id,
                    prepared.order_id,
                    draft,
                    now.isoformat(),
                )
            else:
                local_id = self.storage.reserve_submission(
                    idempotency_key(draft), strategy_id, now.isoformat()
                )
                self.storage.mark_order_prepared(
                    local_id,
                    prepared.order_id,
                    draft,
                    now.isoformat(),
                )
        except ExecutionRejected:
            raise
        except Exception as exc:
            raise PreSubmissionFailure(
                "pre-submission failure: post_prepared_gtd was not attempted"
            ) from exc
        # ── POST side-effect boundary (#127): from here on the remote
        # outcome can no longer be assumed zero; the phase boundary (not
        # the provider exception type) decides the failure class.
        try:
            remote = self.live.post_prepared_gtd(prepared)
        except Exception as exc:
            diagnostics = self._diagnostic_service()
            if diagnostics is not None:
                diagnostics.mark_remote_unknown(
                    local_order_id=local_id,
                    remote_order_id=prepared.order_id,
                    error=self._sanitize(exc),
                    now=now,
                )
            else:
                self.storage.mark_order_unknown_remote(
                    local_id,
                    prepared.order_id,
                    self._sanitize(exc),
                    now.isoformat(),
                )
            raise RemoteSubmissionUnknown(
                "remote submission outcome is unknown: "
                "post_prepared_gtd was attempted without a trusted result"
            ) from exc
        # ── Issue #127 P0: remote submission CONFIRMED; a failure of the
        # local submitted-ledger write is an account-level unknown
        # obligation (remote-confirmed-local-incomplete), never a
        # retryable pre-submit condition.
        try:
            self.storage.mark_order_submitted(local_id, remote, now.isoformat())
        except Exception as exc:
            raise RemoteConfirmedLocalFailure(
                "remote submission confirmed but the local submitted-order "
                "ledger update failed"
            ) from exc
        return remote

    def sync(self, now: datetime) -> SyncSummary:
        open_orders = self.live.open_orders()
        trades = self.live.trades()
        (
            reconciled_orders,
            confirmed_fills,
            incomplete_orders,
            attribution_errors,
        ) = self._reconcile_project_orders(trades, now)
        external_fills = self._ingest_external_fills(trades, now)
        account = self._account_state(now)
        positions = account.get("positions") if account else self.live.positions()
        if hasattr(self.storage, "sync_remote_state"):
            self.storage.sync_remote_state(
                open_orders, trades, positions, now, account=account
            )
        summary = SyncSummary(
            len(open_orders),
            len(trades),
            len(positions),
            _decimal_mapping_value(account, "cash") if account else None,
            _decimal_mapping_value(account, "position_value") if account else None,
            _decimal_mapping_value(account, "equity") if account else None,
            _decimal_mapping_value(account, "collateral_allowance")
            if account
            else None,
            _bool_mapping_value(account, "balance_matches_configured_order")
            if account
            else None,
            reconciled_orders,
            confirmed_fills,
            incomplete_orders,
            attribution_errors,
            external_fills,
        )
        # ── Issue #127 P1: Account Trust Gate auto-unhalt ─────────────────
        # sync() is the bounded reconciliation pass: it proved the remote
        # open orders / trades / account state for every tracked order in
        # this pass (no incomplete lookups, no fill attribution errors).
        # Only then may the system-scope auto_execution_halted gate be
        # auto-resolved, and only if every account-level unknown obligation
        # is zero (see DiagnosticService.try_auto_unhalt). Any exception
        # above already failed closed with the halt untouched.
        if summary.incomplete_orders == 0 and summary.attribution_errors == 0:
            diagnostics = self._diagnostic_service()
            if diagnostics is not None:
                diagnostics.try_auto_unhalt(now=now, source="sync")
        return summary

    def _reconcile_project_orders(
        self, trades: list[dict[str, Any]], now: datetime
    ) -> tuple[int, int, int, int]:
        tracked_orders = getattr(self.storage, "tracked_orders", None)
        if tracked_orders is None:
            return 0, 0, 0, 0
        reconciled_orders = 0
        confirmed_fills = 0
        incomplete_orders = 0
        attribution_errors = 0
        fee_descriptors: dict[str, Any] = {}
        for tracked in tracked_orders():
            local_id = int(tracked["id"])
            remote_order_id = str(tracked["remote_order_id"])
            # ── issue #92 paper/live reconciliation boundary ─────────────
            # Paper orders never enter remote order reconciliation: their
            # lifecycle is owned by the local paper settlement path
            # (scripts/paper_settle.py). The consumer boundary owns the
            # filter: tracked_orders() deliberately returns paper rows too
            # (with payload_json) so prefix/payload disagreements reach this
            # audit instead of being silently dropped.
            if is_paper_order(tracked):
                payload_flag = paper_payload_flag(tracked)
                if payload_flag is False:
                    # prefix says paper, payload says live → identity
                    # disagreement; fail conservatively via audit instead of
                    # silently treating it as live.
                    self._audit_reconciliation(
                        "paper_order_identity_mismatch",
                        local_id,
                        remote_order_id,
                        ReconciliationError(
                            "paper-prefixed order lacks paper_trading payload "
                            "evidence"
                        ),
                        now,
                        evidence={"payload_paper_trading": payload_flag},
                    )
                continue
            # ── end paper/live boundary ──────────────────────────────────
            try:
                remote = dict(self.live.order(remote_order_id))
                status = normalize_order_status(remote.get("status"))
                if not status:
                    raise ReconciliationError("remote order status is missing")
            except Exception as exc:
                incomplete_orders += 1
                diagnostics = self._diagnostic_service()
                if diagnostics is not None:
                    diagnostics.mark_remote_unknown(
                        local_order_id=local_id,
                        remote_order_id=remote_order_id,
                        error=self._sanitize(exc),
                        now=now,
                    )
                self._audit_reconciliation(
                    "order_lookup_incomplete",
                    local_id,
                    remote_order_id,
                    exc,
                    now,
                )
            else:
                self.storage.update_order(
                    local_id,
                    status=status,
                    remote_order_id=remote_order_id,
                    payload_json=json.dumps(remote, default=str),
                    updated_at=now,
                )
                diagnostics = self._diagnostic_service()
                if diagnostics is not None:
                    diagnostics.resolve(
                        code=REMOTE_DETAIL_CODE,
                        scope_type="order",
                        scope_id=str(local_id),
                        evidence={
                            "remote_order_id": remote_order_id,
                            "authoritative_status": status,
                        },
                        now=now,
                    )
                    partial_resolution = _partial_fill_resolution_evidence(
                        remote, status=status
                    )
                    partial_evidence = _partial_fill_evidence(remote)
                    if partial_resolution is not None:
                        diagnostics.resolve(
                            code="partial_fill",
                            scope_type="order",
                            scope_id=str(local_id),
                            evidence={
                                "remote_order_id": remote_order_id,
                                "authoritative_status": status,
                                **partial_resolution,
                            },
                            now=now,
                        )
                    elif partial_evidence is not None:
                        diagnostics.open(
                            code="partial_fill",
                            severity=DiagnosticSeverity.WARNING,
                            scope_type="order",
                            scope_id=str(local_id),
                            approval_required=True,
                            evidence={
                                "remote_order_id": remote_order_id,
                                **partial_evidence,
                            },
                            recommendation=(
                                "Keep the partial position and remaining order under "
                                "review; do not top up automatically."
                            ),
                            now=now,
                        )
                    stale_evidence = _stale_open_order_evidence(
                        remote, status=status, now=now
                    )
                    if stale_evidence is not None:
                        diagnostics.open(
                            code="stale_open_order",
                            severity=DiagnosticSeverity.BLOCKER,
                            scope_type="order",
                            scope_id=str(local_id),
                            approval_required=True,
                            evidence={
                                "remote_order_id": remote_order_id,
                                **stale_evidence,
                            },
                            recommendation=(
                                "Synchronize again and request approval before any "
                                "remote cancellation or replacement."
                            ),
                            now=now,
                        )
                    else:
                        stale_resolution = _stale_order_resolution_evidence(
                            remote, status=status, now=now
                        )
                        if stale_resolution is not None:
                            diagnostics.resolve(
                                code="stale_open_order",
                                scope_type="order",
                                scope_id=str(local_id),
                                evidence={
                                    "remote_order_id": remote_order_id,
                                    "authoritative_status": status,
                                    **stale_resolution,
                                },
                                now=now,
                            )
                reconciled_orders += 1

            for trade in trades:
                try:
                    fill = attribute_trade(trade, remote_order_id)
                except ReconciliationError as exc:
                    attribution_errors += 1
                    trade_id = _remote_trade_id(trade)
                    self._audit_reconciliation(
                        "fill_attribution_error",
                        local_id,
                        remote_order_id,
                        exc,
                        now,
                        evidence=(
                            {"remote_trade_id": trade_id} if trade_id else None
                        ),
                    )
                    continue
                if fill is None:
                    continue
                if fill.fee_amount is None or fill.fee_amount == 0:
                    try:
                        descriptor = fee_descriptors.get(fill.token_id)
                        if descriptor is None:
                            descriptor = self.live.platform_fee_descriptor(
                                fill.token_id
                            )
                            fee_descriptors[fill.token_id] = descriptor
                        fill = reconstruct_platform_fee(fill, descriptor)
                    except (
                        PlatformFeeUnavailable,
                        FeeDescriptorError,
                        AttributeError,
                    ) as exc:
                        fill = replace(fill, fee_amount=None)
                        self._audit_reconciliation(
                            "fill_fee_reconstruction_incomplete",
                            local_id,
                            remote_order_id,
                            exc,
                            now,
                            evidence={
                                "remote_trade_id": fill.remote_trade_id
                            },
                        )
                self.storage.upsert_order_fill(
                    local_id, fill.as_storage_dict(), now
                )
                if fill.status == "confirmed":
                    confirmed_fills += 1
        return (
            reconciled_orders,
            confirmed_fills,
            incomplete_orders,
            attribution_errors,
        )

    def _ingest_external_fills(
        self, trades: list[dict[str, Any]], now: datetime
    ) -> int:
        """Record platform trades this system never submitted.

        A trade is external when none of its order ids (taker plus maker)
        match any order this system has ever submitted (settled, cancelled,
        or failed); those are recorded into ``external_fills`` with the same
        normalized shape as attributed fills but no strategy/order link.
        Idempotent by remote_trade_id.
        """
        local_ids_fn = getattr(self.storage, "local_order_remote_ids", None)
        upsert = getattr(self.storage, "upsert_external_fill_in_transaction", None)
        if local_ids_fn is None or upsert is None:
            return 0
        tracked_ids = local_ids_fn()
        if not tracked_ids and not trades:
            return 0
        ingested = 0
        with self.storage.transaction() as conn:
            for trade in trades:
                if _trade_belongs_to_tracked_order(trade, tracked_ids):
                    continue
                fill = external_fill_from_trade(trade)
                if fill is None:
                    continue
                upsert(conn, fill.as_storage_dict(), now)
                ingested += 1
        return ingested

    def _audit_reconciliation(
        self,
        kind: str,
        local_id: int,
        remote_order_id: str,
        exc: Exception,
        now: datetime,
        *,
        evidence: dict[str, object] | None = None,
    ) -> None:
        diagnostic_rules = {
            "fill_attribution_error": (
                DiagnosticSeverity.BLOCKER,
                True,
                "Synchronize authoritative trade detail before relying on the fill.",
            ),
            "fill_fee_reconstruction_incomplete": (
                DiagnosticSeverity.WARNING,
                False,
                "Synchronize authoritative fee detail before final accounting.",
            ),
        }
        rule = diagnostic_rules.get(kind)
        diagnostics = self._diagnostic_service()
        if rule is not None and diagnostics is not None:
            severity, approval_required, recommendation = rule
            diagnostic_evidence = {
                "remote_order_id": remote_order_id,
                "error": self._sanitize(exc),
            }
            if evidence:
                diagnostic_evidence.update(evidence)
            diagnostics.open(
                code=kind,
                severity=severity,
                scope_type="order",
                scope_id=str(local_id),
                approval_required=approval_required,
                evidence=diagnostic_evidence,
                recommendation=recommendation,
                now=now,
            )
        record_audit = getattr(self.storage, "record_audit", None)
        if record_audit is None:
            return
        audit_evidence = {
            "local_order_id": local_id,
            "remote_order_id": remote_order_id,
            "error": self._sanitize(exc),
        }
        if evidence:
            audit_evidence.update(evidence)
        record_audit(
            kind,
            audit_evidence,
            now,
        )

    def _diagnostic_service(self) -> DiagnosticService | None:
        if not hasattr(self.storage, "conn"):
            return None
        return DiagnosticService(OperationsStorage(self.storage))

    def preflight_live(self, now: datetime) -> LivePreflightReport:
        geo = self.public.check_geoblock()
        sync = self.sync(now)
        daily_remaining, open_remaining = self._risk_remaining(now)
        blockers: list[str] = []
        if bool(getattr(geo, "blocked", True)):
            blockers.append("geographic restriction blocks trading")
        if sync.cash is None or sync.cash <= 0:
            blockers.append("collateral balance is unavailable or zero")
        if sync.collateral_allowance is None or sync.collateral_allowance <= 0:
            blockers.append("collateral allowance is unavailable or zero")
        if sync.account_config_matches is not True:
            blockers.append(
                "configured funder or signature type does not match funded account"
            )
        if daily_remaining is None or daily_remaining <= 0:
            blockers.append("daily risk capacity is unavailable or exhausted")
        if open_remaining is None or open_remaining <= 0:
            blockers.append("open risk capacity is unavailable or exhausted")

        next_trade_budget = self._next_trade_budget(
            sync, daily_remaining, open_remaining
        )

        report = LivePreflightReport(
            ready=not blockers,
            execution_mode=self.config.trading.mode.value,
            geo_blocked=bool(getattr(geo, "blocked", True)),
            geo_country=str(getattr(geo, "country", "")),
            geo_region=str(getattr(geo, "region", "")),
            cash=sync.cash,
            position_value=sync.position_value,
            equity=sync.equity,
            collateral_allowance=sync.collateral_allowance,
            account_config_matches=sync.account_config_matches,
            open_orders=sync.open_orders,
            positions=sync.positions,
            daily_remaining=daily_remaining,
            open_remaining=open_remaining,
            next_trade_budget=next_trade_budget,
            blockers=tuple(blockers),
        )
        self._record_preflight_observation(report, now)
        return report

    def _record_preflight_observation(
        self, report: LivePreflightReport, now: datetime
    ) -> None:
        """Persist a sanitized preflight snapshot so the read-only dashboard
        can surface account/geo health even when no workflow health_checked
        stage attempt exists (i.e. the operator runs `preflight-live` rather
        than `daily-run`). Mirrors the reconciliation audit's defensive
        storage lookup so fake storages without record_audit are unaffected.
        """
        record_audit = getattr(self.storage, "record_audit", None)
        if record_audit is None:
            return
        record_audit(
            "preflight_live_observed",
            {
                "ready": report.ready,
                "execution_mode": report.execution_mode,
                "geo_blocked": report.geo_blocked,
                "geo_country": report.geo_country,
                "account_config_matches": report.account_config_matches,
                "open_orders": report.open_orders,
                "positions": report.positions,
            },
            now,
        )

    def preflight_strategy(
        self, strategy_id: str, now: datetime, *, market: Any = None
    ) -> StrategyPreflightReport:
        """Issue #110 hardening C3: when a FROZEN market snapshot is
        supplied (the A/B eligibility binding from the daily finalize),
        it is used verbatim — no live ``public.refresh_market`` read can
        influence the eligibility judgment.

        R8 (PR #118 P0-2): this is the REAL live preflight path —
        unchanged. The paper-only A/B baseline context lives in
        ``paper_baseline_preflight_strategy``."""
        account = self.preflight_live(now)

        def _live_fee(token_id: str):
            try:
                descriptor = self.live.platform_fee_descriptor(token_id)
            except (PlatformFeeUnavailable, FeeDescriptorError, AttributeError):
                return None
            return descriptor, getattr(descriptor, "source", None)

        def _live_market(strategy):
            return self.public.refresh_market(
                strategy.market_id,
                event_id=strategy.event_id,
                league=strategy.league,
            )

        return self._preflight_core(
            strategy_id,
            now,
            market=market,
            account_blockers=tuple(account.blockers),
            base_budget=account.next_trade_budget,
            fee_factory=_live_fee,
            resolve_market=_live_market,
            account=account,
        )

    def paper_baseline_preflight_strategy(
        self,
        strategy_id: str,
        now: datetime,
        *,
        market: Any = None,
        frozen_equity: Any = _EQUITY_NOT_BOUND,
    ) -> StrategyPreflightReport:
        """R8 (PR #118 P0-2) + R9 (PR #118 P0-1): the PAPER-ONLY
        eligibility/sizing context of the v1.1.1 A/B baseline.

        Reuses the v1.1.1 strategy rules (same strategy/market blockers,
        same sizing math — see ``_preflight_core``) but evaluates them
        against the paper context ONLY: market = the FROZEN snapshot
        bound by the dual-paper finalize, capital = the persisted paper
        reference capital, fee = the SAME shared paper fee model as the
        v2 challenger, risk = the V1_PAPER_BASELINE paper book (the
        finalize-level ``evaluate_risk_v2`` generation gate). Geo /
        remote account state / collateral allowance / live risk
        capacity / live gateway fee descriptor can NEVER decide whether
        the baseline Paper is produced — the real live preflight path
        (``preflight_strategy``) is unchanged.

        R9 (P0-1): the reference capital is EXPLICITLY the frozen
        checkpoint equity bound by the dual-paper finalize — never a
        retry-time ``latest_account_snapshot()`` read — so a crash/retry
        of a partially-written v1 pass re-sizes byte-identically.
        """
        if market is None:
            raise ValueError(
                "paper baseline preflight requires the frozen market "
                "snapshot binding (R8 P0-2)"
            )
        if frozen_equity is _EQUITY_NOT_BOUND:
            raise ValueError(
                "paper baseline preflight requires the frozen reference "
                "equity binding of the decision context checkpoint "
                "(R9 P0-1)"
            )
        from trader.paper_execution import paper_fee_descriptor

        equity = (
            None
            if frozen_equity is None
            else Decimal(str(frozen_equity))
        )
        risk_config = getattr(self.config, "risk", None)
        base_budget = None
        if equity is not None and risk_config is not None:
            # the v1.1.1 capital rule in the paper context: the paper
            # reference capital bounds the stake — no live cash /
            # allowance / live risk capacity term
            base_budget = min(
                equity * risk_config.per_match_fraction,
                risk_config.per_match_cap_usd,
            )

        def _paper_fee(token_id: str):
            descriptor = paper_fee_descriptor(self.config)
            return descriptor, "paper_fee_model"

        paper_account = SimpleNamespace(
            execution_mode=self.config.trading.mode.value,
            geo_blocked=False,
            account_config_matches=True,
            cash=None,
            equity=equity,
            collateral_allowance=None,
            open_orders=0,
            positions=0,
        )
        return self._preflight_core(
            strategy_id,
            now,
            market=market,
            account_blockers=(),
            base_budget=base_budget,
            fee_factory=_paper_fee,
            resolve_market=None,
            account=paper_account,
        )

    def _preflight_core(
        self,
        strategy_id: str,
        now: datetime,
        *,
        market: Any,
        account_blockers: tuple[str, ...],
        base_budget: Decimal | None,
        fee_factory: Callable[[str], tuple[Any, str | None] | None],
        resolve_market: Callable[[Any], Any] | None,
        account: Any,
    ) -> StrategyPreflightReport:
        """The shared v1.1.1 eligibility/sizing core (strategy rules +
        market/quote checks + fee-aware sizing). Parameterized by the
        execution context: live blockers/budget/fee descriptor
        (``preflight_strategy``) or the paper-only A/B baseline context
        (``paper_baseline_preflight_strategy``)."""
        strategy, base_draft = self.storage.load_executable_strategy(strategy_id)
        blockers = list(account_blockers)

        if strategy.status != "ready":
            blockers.append("strategy is not ready")
        if (
            getattr(strategy, "definition_lifecycle", None) != "live"
            or getattr(strategy, "current_definition_lifecycle", None) != "live"
        ):
            blockers.append("strategy definition is not live")
        active_strategy_key = getattr(
            self.config.trading, "active_strategy_key", None
        )
        if (
            active_strategy_key is not None
            and getattr(strategy, "strategy_key", None) != active_strategy_key
        ):
            blockers.append("strategy is not the active trading strategy")
        if strategy.valid_until <= now:
            blockers.append("strategy expired")
        if not strategy.rules_verified:
            blockers.append("90-minute rules not verified")

        if market is None and resolve_market is not None:
            market = resolve_market(strategy)
        if market is None:
            blockers.append("market is unavailable")
        elif getattr(market, "closed", False):
            blockers.append("market is not open")

        quote = None
        try:
            quote = _quote_for_token(market, base_draft.token_id)
        except ExecutionRejected as exc:
            blockers.append(str(exc))

        current_ask = quote.best_ask if quote is not None else None
        tick_size = quote.tick_size if quote is not None else None
        min_order_size = quote.min_order_size if quote is not None else None
        if current_ask is None:
            blockers.append("current ask is unavailable")
        elif current_ask > base_draft.price:
            blockers.append("approved maximum price exceeded")
        if tick_size is None or tick_size <= 0:
            blockers.append("tick size is unavailable")
        else:
            tick_units = base_draft.price / tick_size
            if tick_units != tick_units.to_integral_value():
                blockers.append("price does not align with tick size")
        valid_minimum = min_order_size is not None and min_order_size > 0
        if not valid_minimum:
            blockers.append("minimum order size is unavailable or invalid")

        has_active_submission = getattr(self.storage, "has_active_submission", None)
        if has_active_submission is not None and has_active_submission(strategy_id):
            blockers.append("already submitted")

        risk_budget_multiplier = Decimal(
            str(getattr(strategy, "risk_budget_multiplier", Decimal("1")))
        )
        if not Decimal("0") < risk_budget_multiplier <= Decimal("1"):
            blockers.append("strategy risk budget multiplier is invalid")
        risk_budget = (
            base_budget * risk_budget_multiplier
            if base_budget is not None
            else None
        )
        fee_pair = fee_factory(base_draft.token_id)
        fee_descriptor = fee_pair[0] if fee_pair is not None else None
        fee_source = fee_pair[1] if fee_pair is not None else None
        if fee_descriptor is None:
            blockers.append("authoritative platform fee is unavailable")

        target_size = None
        minimum_required_cost = None
        principal = None
        worst_case_fee = None
        maximum_cost = None
        fee_rate = fee_descriptor.rate if fee_descriptor is not None else None
        fee_exponent = (
            fee_descriptor.exponent if fee_descriptor is not None else None
        )
        share_shortfall = None
        budget_shortfall = None
        max_loss = None
        profit_if_hit = None
        if (
            fee_descriptor is not None
            and valid_minimum
            and min_order_size is not None
            and base_draft.price > 0
        ):
            minimum_required_cost = fee_inclusive_cost(
                fee_descriptor,
                price=base_draft.price,
                shares=min_order_size,
            ).maximum_cost
            if risk_budget is not None:
                budget_shortfall = max(
                    Decimal("0"), minimum_required_cost - risk_budget
                )
        if risk_budget is None or risk_budget <= 0:
            blockers.append("risk budget is unavailable or zero")
        elif base_draft.price <= 0:
            blockers.append("approved limit price is invalid")
        elif fee_descriptor is not None:
            unit_cost = base_draft.price + platform_fee_per_share(
                fee_descriptor,
                price=base_draft.price,
                liquidity_role="taker",
            )
            target_size = (risk_budget / unit_cost).quantize(
                Decimal("0.01"), rounding=ROUND_DOWN
            )
            cost = fee_inclusive_cost(
                fee_descriptor,
                price=base_draft.price,
                shares=target_size,
            )
            while target_size > 0 and cost.maximum_cost > risk_budget:
                target_size -= Decimal("0.01")
                cost = fee_inclusive_cost(
                    fee_descriptor,
                    price=base_draft.price,
                    shares=target_size,
                )
            principal = cost.principal
            worst_case_fee = cost.fee
            maximum_cost = cost.maximum_cost
            max_loss = maximum_cost
            profit_if_hit = target_size - maximum_cost
            if valid_minimum and min_order_size is not None:
                share_shortfall = max(
                    Decimal("0"), min_order_size - target_size
                )
                if target_size < min_order_size:
                    blockers.append("risk-sized order is below market minimum")

        unique_blockers = tuple(dict.fromkeys(blockers))
        draft = None
        if not unique_blockers and target_size is not None and max_loss is not None:
            draft = base_draft.model_copy(
                update={
                    "size": target_size,
                    "max_loss": max_loss,
                    "execution_mode": self.config.trading.mode,
                }
            )

        max_loss_fraction = Decimal(
            str(getattr(strategy, "max_loss_fraction", Decimal("1")))
        )
        reference_capital = None
        cash_reserve = None
        if maximum_cost is not None and max_loss_fraction > 0:
            reference_capital = maximum_cost / max_loss_fraction
            cash_reserve = reference_capital - maximum_cost

        report = StrategyPreflightReport(
            ready=not unique_blockers,
            strategy_id=strategy_id,
            mode=str(getattr(strategy, "mode", "")),
            covered_outcomes=tuple(
                getattr(outcome, "value", str(outcome))
                for outcome in getattr(strategy, "covered_outcomes", ())
            ),
            execution_mode=account.execution_mode,
            geo_blocked=account.geo_blocked,
            account_config_matches=account.account_config_matches,
            cash=account.cash,
            equity=account.equity,
            collateral_allowance=account.collateral_allowance,
            open_orders=account.open_orders,
            positions=account.positions,
            limit_price=base_draft.price,
            current_ask=current_ask,
            tick_size=tick_size,
            min_order_size=min_order_size,
            minimum_required_cost=minimum_required_cost,
            risk_budget=risk_budget,
            target_size=target_size,
            principal=principal,
            worst_case_fee=worst_case_fee,
            maximum_cost=maximum_cost,
            fee_rate=fee_rate,
            fee_exponent=fee_exponent,
            fee_source=fee_source,
            share_shortfall=share_shortfall,
            budget_shortfall=budget_shortfall,
            max_loss=max_loss,
            profit_if_hit=profit_if_hit,
            blockers=unique_blockers,
            draft=draft,
            max_loss_fraction=max_loss_fraction,
            reference_capital=reference_capital,
            cash_reserve=cash_reserve,
        )
        self._record_strategy_preflight_observation(
            report,
            now,
            active_strategy=(
                getattr(strategy, "definition_lifecycle", None) == "live"
                and getattr(strategy, "current_definition_lifecycle", None) == "live"
                and (
                    active_strategy_key is None
                    or getattr(strategy, "strategy_key", None)
                    == active_strategy_key
                )
            ),
        )
        return report

    def _record_strategy_preflight_observation(
        self,
        report: StrategyPreflightReport,
        now: datetime,
        *,
        active_strategy: bool,
    ) -> None:
        """Persist an append-only, sanitized, read-only strategy preview.

        The dashboard never performs authenticated reads or recomputes order
        sizing.  It projects this observation exactly as produced by the
        guarded preflight path.  Fake storages used by unit tests may omit the
        audit interface, so persistence remains capability-based.
        """
        record_audit = getattr(self.storage, "record_audit", None)
        if record_audit is None:
            return
        record_audit(
            "strategy_preflight_observed",
            {
                "strategy_id": report.strategy_id,
                "ready": report.ready,
                "active_strategy": active_strategy,
                "mode": report.mode,
                "covered_outcomes": report.covered_outcomes,
                "limit_price": report.limit_price,
                "current_ask": report.current_ask,
                "min_order_size": report.min_order_size,
                "minimum_required_cost": report.minimum_required_cost,
                "risk_budget": report.risk_budget,
                "target_size": report.target_size,
                "principal": report.principal,
                "worst_case_fee": report.worst_case_fee,
                "maximum_cost": report.maximum_cost,
                "max_loss": report.max_loss,
                "profit_if_hit": report.profit_if_hit,
                "max_loss_fraction": report.max_loss_fraction,
                "blockers": report.blockers,
                "remote_writes_allowed": False,
            },
            now,
        )

    def cancel_all(self, now: datetime) -> CancelSummary:
        result = self.live.cancel_all()
        sync = self.sync(now)
        return CancelSummary(
            canceled=tuple(result.get("canceled", ())),
            not_canceled=tuple(result.get("not_canceled", ())),
            sync=sync,
        )

    @property
    def _manual_mode(self) -> bool:
        return self.config.trading.mode is ExecutionMode.MANUAL

    def _next_trade_budget(
        self,
        sync: SyncSummary,
        daily_remaining: Decimal | None,
        open_remaining: Decimal | None,
    ) -> Decimal | None:
        risk_config = getattr(self.config, "risk", None)
        if risk_config is None or sync.equity is None:
            return None
        values = [
            sync.equity * risk_config.per_match_fraction,
            risk_config.per_match_cap_usd,
            daily_remaining,
            open_remaining,
            sync.cash,
            sync.collateral_allowance,
        ]
        if any(value is None for value in values):
            return None
        return max(Decimal("0"), min(values))

    def _risk_remaining(self, now: datetime) -> tuple[Any, Any]:
        daily_remaining = _decimal_attr(self.storage, "daily_remaining")
        open_remaining = _decimal_attr(self.storage, "open_remaining")
        if daily_remaining is not None and open_remaining is not None:
            return daily_remaining, open_remaining

        risk_totals = getattr(self.storage, "risk_totals", None)
        latest_account_snapshot = getattr(self.storage, "latest_account_snapshot", None)
        risk_config = getattr(self.config, "risk", None)
        if (
            risk_totals is None
            or latest_account_snapshot is None
            or risk_config is None
        ):
            return daily_remaining, open_remaining

        snapshot = latest_account_snapshot()
        if snapshot is None:
            return daily_remaining, open_remaining
        equity = _decimal_mapping_value(snapshot, "equity")
        if equity is None:
            return daily_remaining, open_remaining

        daily_used, open_used = risk_totals(now.date())
        daily_limit = min(
            equity * risk_config.daily_fraction,
            risk_config.daily_cap_usd,
        )
        open_limit = min(
            equity * risk_config.unresolved_fraction,
            risk_config.unresolved_cap_usd,
        )
        return (
            max(Decimal("0"), daily_limit - daily_used),
            max(Decimal("0"), open_limit - open_used),
        )

    def _sanitize(self, exc: Exception) -> str:
        message = str(exc)
        for value in _sensitive_env_values():
            message = message.replace(value, "<redacted>")
        message = message.replace("private-key-value", "<redacted>")
        return f"{type(exc).__name__}: {message}"

    def _account_state(self, now: datetime) -> dict[str, Any] | None:
        account_state = getattr(self.live, "account_state", None)
        if account_state is None:
            return None
        account = dict(account_state())
        if hasattr(self.storage, "risk_totals"):
            account["open_risk"] = self.storage.risk_totals(now.date())[1]
        return account


def _quote_for_token(market: Any, token_id: str):
    for quote in market.quotes:
        if quote.token_id == token_id:
            return SimpleNamespace(
                token_id=quote.token_id,
                best_ask=quote.best_ask,
                tick_size=quote.tick_size,
                min_order_size=getattr(quote, "min_order_size", None),
            )
        if getattr(quote, "no_token_id", None) == token_id:
            return SimpleNamespace(
                token_id=quote.no_token_id,
                best_ask=quote.no_ask,
                tick_size=quote.tick_size,
                min_order_size=getattr(quote, "min_order_size", None),
            )
    raise ExecutionRejected("approved token is not available")


def _sensitive_env_values() -> tuple[str, ...]:
    markers = ("KEY", "SECRET", "PASSPHRASE", "TOKEN", "PRIVATE")
    values = []
    for name, value in os.environ.items():
        if len(value) >= 4 and any(marker in name.upper() for marker in markers):
            values.append(value)
    return tuple(values)


def _decimal_attr(target: Any, name: str) -> Any:
    value = getattr(target, name, None)
    return None if value is None else _to_decimal(value)


def _decimal_mapping_value(target: Any, name: str) -> Any:
    try:
        value = target[name]
    except (IndexError, KeyError, TypeError):
        return None
    return None if value is None else _to_decimal(value)


def _partial_fill_evidence(remote: dict[str, Any]) -> dict[str, str] | None:
    sizes = _remote_order_sizes(remote)
    if sizes is None:
        return None
    original_size, matched_size = sizes
    if original_size <= 0 or matched_size <= 0 or matched_size >= original_size:
        return None
    return {
        "original_size": str(original_size),
        "matched_size": str(matched_size),
        "remaining_size": str(original_size - matched_size),
    }


def _partial_fill_resolution_evidence(
    remote: dict[str, Any], *, status: str
) -> dict[str, str] | None:
    sizes = _remote_order_sizes(remote)
    if status in {
        "matched",
        "filled",
        "cancelled",
        "expired",
        "settled",
        "rejected",
    }:
        evidence = {"condition": "terminal_order_status"}
        if sizes is not None:
            evidence.update(
                {
                    "original_size": str(sizes[0]),
                    "matched_size": str(sizes[1]),
                }
            )
        return evidence
    if sizes is not None and sizes[0] > 0 and sizes[1] >= sizes[0]:
        return {
            "condition": "fully_matched",
            "original_size": str(sizes[0]),
            "matched_size": str(sizes[1]),
        }
    return None


def _remote_order_sizes(
    remote: dict[str, Any],
) -> tuple[Decimal, Decimal] | None:
    try:
        original_size = Decimal(str(remote["original_size"]))
        matched_size = Decimal(str(remote["size_matched"]))
    except (InvalidOperation, KeyError, ValueError, TypeError):
        return None
    if original_size < 0 or matched_size < 0:
        return None
    return original_size, matched_size


def _stale_open_order_evidence(
    remote: dict[str, Any], *, status: str, now: datetime
) -> dict[str, str] | None:
    if status not in {"live", "delayed"}:
        return None
    expiration = _remote_order_expiration(remote)
    if expiration is None:
        return None
    if expiration > now.astimezone(UTC):
        return None
    return {"expiration": expiration.isoformat().replace("+00:00", "Z")}


def _stale_order_resolution_evidence(
    remote: dict[str, Any], *, status: str, now: datetime
) -> dict[str, str] | None:
    if status in {
        "matched",
        "filled",
        "cancelled",
        "expired",
        "settled",
        "rejected",
    }:
        return {"condition": "terminal_order_status"}
    expiration = _remote_order_expiration(remote)
    if (
        status in {"live", "delayed"}
        and expiration is not None
        and expiration > now.astimezone(UTC)
    ):
        return {
            "condition": "expiration_is_current",
            "expiration": expiration.isoformat().replace("+00:00", "Z"),
        }
    return None


def _remote_order_expiration(remote: dict[str, Any]) -> datetime | None:
    raw_expiration = remote.get("expiration")
    if raw_expiration is None:
        return None
    try:
        text = str(raw_expiration).strip()
        expiration = (
            datetime.fromtimestamp(int(text), UTC)
            if text.isdigit()
            else datetime.fromisoformat(text.replace("Z", "+00:00"))
        )
    except (OverflowError, ValueError):
        return None
    if expiration.tzinfo is None or expiration.utcoffset() is None:
        return None
    return expiration.astimezone(UTC)


def _remote_trade_id(trade: dict[str, Any]) -> str | None:
    for name in ("id", "trade_id", "tradeID"):
        value = trade.get(name)
        if value is not None and str(value).strip():
            return str(value)
    return None


def _trade_belongs_to_tracked_order(
    trade: dict[str, Any], tracked_ids: set[str]
) -> bool:
    """True if the trade's taker or any maker order id is locally tracked."""
    if not tracked_ids:
        return False
    taker = trade.get("taker_order_id")
    if taker is not None and str(taker) in tracked_ids:
        return True
    for item in trade.get("maker_orders") or []:
        if not isinstance(item, dict):
            continue
        order_id = item.get("order_id") or item.get("orderID")
        if order_id is not None and str(order_id) in tracked_ids:
            return True
    return False


def _bool_mapping_value(target: Any, name: str) -> bool | None:
    try:
        value = target[name]
    except (IndexError, KeyError, TypeError):
        return None
    return value if isinstance(value, bool) else None


def _to_decimal(value: Any) -> Any:
    return value if hasattr(value, "as_tuple") else Decimal(str(value))
