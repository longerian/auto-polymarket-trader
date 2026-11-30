import json
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from trader.models import StrategyCandidate
from trader.strategy_versions import (
    ImplementationGeneration,
    decode_strategy_candidate,
)


@dataclass(frozen=True)
class SettlementSummary:
    markets_checked: int
    markets_resolved: int
    strategy_results: int


class SettlementService:
    def __init__(self, storage: Any, public: Any):
        self.storage = storage
        self.public = public

    def settle(
        self,
        now: datetime,
        market_id: str | None = None,
        strategy_v2_settlement: Any = None,
    ) -> SettlementSummary:
        """Settle resolved markets.

        R2 (PR #118 P0-2): when ``strategy_v2_settlement`` is passed
        (production passes ``StrategyV2SettlementHook`` only when
        ``config.strategy_v2.enabled``), the REAL resolution path also
        invokes the v2 settlement hook after the canonical resolution
        is saved. Default ``None`` keeps the v1.1.1 path unchanged.
        """
        markets = self.storage.unresolved_markets(market_id)
        # Issue #600: v1s prediction-only markets never enter the
        # strategies JOIN, so they were never auto-settled. Add every
        # unresolved market that carries a v1s sample row (same ledger
        # the gate2 evaluation reads); the resolution write path below
        # is unchanged.
        for extra in self.storage.unresolved_v1s_markets(market_id):
            if all(m["market_id"] != extra["market_id"] for m in markets):
                markets = markets + (extra,)
        resolved_count = 0
        result_count = 0
        for market in markets:
            resolution = self.public.resolve_market(
                market["market_id"],
                event_id=market["event_id"],
                league=market["league"],
            )
            if resolution is None:
                continue
            self.storage.save_market_resolution(resolution)
            resolved_count += 1
            for stored in self.storage.strategies_for_market(
                resolution.market_id
            ):
                # R4 (PR #118): EDGE_SIZED_V2 commitments are settled by
                # the strategy_v2 settlement hook (ledgers + canonical
                # generation results), never by the v1 result machinery
                # (their payload is not a v1 StrategyCandidate).
                try:
                    generation = json.loads(stored["payload_json"]).get(
                        "generation"
                    )
                except (TypeError, ValueError):
                    generation = None
                if (
                    generation
                    == ImplementationGeneration.EDGE_SIZED_V2.value
                ):
                    continue
                try:
                    candidate = decode_strategy_candidate(
                        stored["payload_json"],
                        int(stored["payload_schema_version"]),
                    )
                except (TypeError, ValueError) as exc:
                    self.storage.record_audit(
                        "strategy_payload_blocked",
                        {
                            "strategy_id": stored["id"],
                            "payload_schema_version": stored[
                                "payload_schema_version"
                            ],
                            "error": str(exc),
                        },
                        now,
                    )
                    continue
                fills = self.storage.confirmed_fills_for_strategy(
                    stored["id"]
                )
                # Issue #110 hardening C1: a strategy whose orders are
                # canonical PAPER orders (issue #92 ``paper-`` identity)
                # must settle into the PAPER scope — never an
                # 'executed'/'fee_incomplete' (real-cash) status that
                # would leak the A/B paper book into SCOPE_CASH.
                paper_only = self.storage.strategy_has_paper_order(
                    stored["id"]
                )
                result = _calculate_strategy_result(
                    strategy_id=stored["id"],
                    research_phase=stored["phase"],
                    candidate=candidate,
                    resolution=resolution,
                    fills=fills,
                    paper_only=paper_only,
                )
                self.storage.save_strategy_result(result)
                result_count += 1
            # R4: the v2 settlement hook runs AFTER the v1 paper results
            # exist so the regenerated head-to-head report sees BOTH
            # books over the same resolution.
            if strategy_v2_settlement is not None:
                strategy_v2_settlement.on_market_resolved(
                    resolution.market_id, resolution.winning_outcome.value
                )
        return SettlementSummary(
            markets_checked=len(markets),
            markets_resolved=resolved_count,
            strategy_results=result_count,
        )


def _calculate_strategy_result(
    *,
    strategy_id: str,
    research_phase: str,
    candidate: StrategyCandidate,
    resolution: Any,
    fills: tuple[dict[str, Any], ...],
    paper_only: bool = False,
) -> dict[str, Any]:
    hit = resolution.winning_outcome in candidate.covered_outcomes
    decision_return = (
        Decimal("1") - candidate.limit_price
        if hit
        else -candidate.limit_price
    )
    base = {
        "strategy_id": strategy_id,
        "market_id": candidate.market_id,
        "resolved_at": resolution.resolved_at,
        "winning_outcome": resolution.winning_outcome.value,
        "decision_hit": hit,
        "decision_return_per_share": decision_return,
        "payload": {
            "not_cash_pnl": True,
            "research_phase": research_phase,
            "covered_outcomes": [item.value for item in candidate.covered_outcomes],
            "target_limit_price": str(candidate.limit_price),
        },
    }
    if not fills:
        return {
            **base,
            "execution_status": "not_executed",
            "executed_shares": None,
            "executed_cost": None,
            "fee_amount": None,
            "payout": None,
            "realized_pnl": None,
        }

    buys = [row for row in fills if str(row["side"]).upper() == "BUY"]
    sells = [row for row in fills if str(row["side"]).upper() == "SELL"]
    buy_shares = sum((Decimal(row["size"]) for row in buys), Decimal(0))
    sell_shares = sum((Decimal(row["size"]) for row in sells), Decimal(0))
    buy_cost = sum(
        (Decimal(row["price"]) * Decimal(row["size"]) for row in buys),
        Decimal(0),
    )
    sell_proceeds = sum(
        (Decimal(row["price"]) * Decimal(row["size"]) for row in sells),
        Decimal(0),
    )
    remaining = buy_shares - sell_shares
    exact_fees = all(row["fee_amount"] is not None for row in fills)
    if remaining < 0:
        return {
            **base,
            "execution_status": (
                "paper_settled" if paper_only else "fee_incomplete"
            ),
            "executed_shares": None,
            "executed_cost": None,
            "fee_amount": None,
            "payout": None,
            "realized_pnl": None,
            "payload": {
                **base["payload"],
                "actual_result_blocker": "sell exceeds buy",
                "buy_shares": str(buy_shares),
                "sell_shares": str(sell_shares),
            },
        }
    if not exact_fees:
        return {
            **base,
            "execution_status": (
                "paper_settled" if paper_only else "fee_incomplete"
            ),
            "executed_shares": remaining,
            "executed_cost": buy_cost,
            "fee_amount": None,
            "payout": remaining if hit else Decimal("0"),
            "realized_pnl": None,
            "payload": {
                **base["payload"],
                "actual_result_blocker": "fee amount unavailable",
                "buy_shares": str(buy_shares),
                "sell_shares": str(sell_shares),
            },
        }

    fee_amount = sum(
        (Decimal(row["fee_amount"]) for row in fills), Decimal(0)
    )
    settlement_payout = remaining if hit else Decimal("0")
    return {
        **base,
        "execution_status": (
            "paper_settled" if paper_only else "executed"
        ),
        "executed_shares": remaining,
        "executed_cost": buy_cost,
        "fee_amount": fee_amount,
        "payout": settlement_payout,
        "realized_pnl": sell_proceeds + settlement_payout - buy_cost - fee_amount,
        "payload": {
            **base["payload"],
            "buy_shares": str(buy_shares),
            "sell_shares": str(sell_shares),
            "sell_proceeds": str(sell_proceeds),
        },
    }
