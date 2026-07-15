import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from typing import Any

from trader.models import ExecutionMode, OrderDraft


class ExecutionRejected(RuntimeError):
    pass


@dataclass(frozen=True)
class SyncSummary:
    open_orders: int
    trades: int
    positions: int
    cash: Decimal | None = None
    position_value: Decimal | None = None
    equity: Decimal | None = None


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


class ExecutionService:
    def __init__(self, config: Any, storage: Any, public: Any, live: Any):
        self.config = config
        self.storage = storage
        self.public = public
        self.live = live

    def execute(self, strategy_id: str, approved: bool, now: datetime):
        strategy, draft = self.storage.load_executable_strategy(strategy_id)
        if self._manual_mode and not approved:
            raise ExecutionRejected("manual mode requires explicit approval")
        if strategy.status != "ready":
            raise ExecutionRejected("strategy is not ready")
        if strategy.valid_until <= now:
            raise ExecutionRejected("strategy expired")
        if not strategy.rules_verified:
            raise ExecutionRejected("90-minute rules not verified")
        if self.public.check_geoblock().blocked:
            raise ExecutionRejected("geographic restriction blocks trading")

        refreshed = self.public.refresh_market(strategy.market_id)
        self._check_market_open(refreshed)
        self._check_snapshot_age(strategy.market_id, now)
        self._check_price_and_tick(refreshed, draft)
        self._check_balance_allowance_and_risk(draft, now)
        has_active_submission = getattr(self.storage, "has_active_submission", None)
        if has_active_submission is not None and has_active_submission(strategy_id):
            raise ExecutionRejected("already submitted")

        local_id = self.storage.reserve_submission(
            idempotency_key(draft), strategy_id, now.isoformat()
        )
        try:
            remote = self.live.post_gtd(draft)
        except Exception as exc:
            self.storage.mark_order_failed(
                local_id, self._sanitize(exc), now.isoformat()
            )
            raise
        self.storage.mark_order_submitted(local_id, remote, now.isoformat())
        return remote

    def sync(self, now: datetime) -> SyncSummary:
        open_orders = self.live.open_orders()
        trades = self.live.trades()
        account = self._account_state(now)
        positions = account.get("positions") if account else self.live.positions()
        if hasattr(self.storage, "sync_remote_state"):
            self.storage.sync_remote_state(
                open_orders, trades, positions, now, account=account
            )
        return SyncSummary(
            len(open_orders),
            len(trades),
            len(positions),
            _decimal_mapping_value(account, "cash") if account else None,
            _decimal_mapping_value(account, "position_value") if account else None,
            _decimal_mapping_value(account, "equity") if account else None,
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

    def _check_market_open(self, market: Any) -> None:
        if getattr(market, "closed", False):
            raise ExecutionRejected("market is not open")

    def _check_snapshot_age(self, market_id: str, now: datetime) -> None:
        captured_at = self.storage.latest_snapshot_at(market_id)
        if (now - captured_at).total_seconds() > 30:
            raise ExecutionRejected("stale market data")

    def _check_price_and_tick(self, market: Any, draft: OrderDraft) -> None:
        quote = _quote_for_token(market, draft.token_id)
        if quote.best_ask is None:
            raise ExecutionRejected("approved maximum price unavailable")
        if quote.best_ask > draft.price:
            raise ExecutionRejected("approved maximum price exceeded")
        tick_size = quote.tick_size
        tick_units = draft.price / tick_size if tick_size is not None else None
        if tick_units is None or tick_units != tick_units.to_integral_value():
            raise ExecutionRejected("price does not align with tick size")

    def _check_balance_allowance_and_risk(
        self, draft: OrderDraft, now: datetime
    ) -> None:
        max_loss = draft.max_loss or draft.price * draft.size
        balance = self._available_balance()
        if balance is None:
            raise ExecutionRejected("balance status unavailable")
        if balance < max_loss:
            raise ExecutionRejected("balance is insufficient")

        allowance = _decimal_attr(self.storage, "allowance")
        if allowance is None:
            raise ExecutionRejected("allowance status unavailable")
        if allowance < max_loss:
            raise ExecutionRejected("allowance is insufficient")

        daily_remaining, open_remaining = self._risk_remaining(now)
        if daily_remaining is None:
            raise ExecutionRejected("daily risk status unavailable")
        if open_remaining is None:
            raise ExecutionRejected("open risk status unavailable")
        if daily_remaining < max_loss:
            raise ExecutionRejected("daily risk limit exhausted")
        if open_remaining < max_loss:
            raise ExecutionRejected("open risk limit exhausted")

    def _available_balance(self) -> Any:
        balance = _decimal_attr(self.storage, "balance")
        if balance is not None:
            return balance
        latest_account_snapshot = getattr(self.storage, "latest_account_snapshot", None)
        if latest_account_snapshot is None:
            return None
        snapshot = latest_account_snapshot()
        if snapshot is None:
            return None
        return _decimal_mapping_value(snapshot, "cash")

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
        if account.get("open_risk") is None and hasattr(self.storage, "risk_totals"):
            account["open_risk"] = self.storage.risk_totals(now.date())[1]
        return account


def _quote_for_token(market: Any, token_id: str):
    for quote in market.quotes:
        if quote.token_id == token_id:
            return SimpleNamespace(
                token_id=quote.token_id,
                best_ask=quote.best_ask,
                tick_size=quote.tick_size,
            )
        if getattr(quote, "no_token_id", None) == token_id:
            return SimpleNamespace(
                token_id=quote.no_token_id,
                best_ask=quote.no_ask,
                tick_size=quote.tick_size,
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


def _to_decimal(value: Any) -> Any:
    return value if hasattr(value, "as_tuple") else Decimal(str(value))
