"""Issue #110 Phase B: Market Join + H/D/A edge engine.

Design (issue #110 §四/§五):

- Market data joins AFTER the research artifact is frozen, at the same
  decision timestamp; the join records normalized midpoint ``q_mid``
  (market forecast benchmark), executable ``best_bid``/``best_ask``,
  ``spread``, a fee/slippage buffer, and snapshot freshness
  (fail-closed on stale or unusable quotes).
- Two distinct edges per outcome:
  ``forecast_edge = p_calibrated - q_mid`` (research skill vs market)
  and ``net_edge = p_trade - entry_cost`` where
  ``entry_cost = executable best ask + fee/slippage buffer``. Trading
  decisions use net_edge only — the midpoint is never a substitute
  for executable cost.
- The engine prices ALL of H/D/A and selects the risk-adjusted
  maximal positive net edge (issue: "最可能发生的结果"与"当前价格最值得
  买的结果"不是同一问题) — ranking[0] has no special authority.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from trader.models import FootballMarket, Outcome, OutcomeQuote
from trader.research_v2 import ResearchAssessmentV2

ZERO = Decimal("0")
ONE = Decimal("1")
OUTCOMES: tuple[Outcome, ...] = (Outcome.HOME, Outcome.DRAW, Outcome.AWAY)


class MarketJoinError(Exception):
    """Fail-closed Market Join violation (identity/freshness/quotes)."""


class EdgeConfig(BaseModel):
    """Deterministic, config-driven edge parameters (never model-set)."""

    model_config = ConfigDict(extra="forbid")

    fee_slippage_buffer: Decimal = Field(
        default=Decimal("0.01"), ge=0, le=1
    )
    max_snapshot_age_seconds: int = Field(default=3600, gt=0)


@dataclass(frozen=True)
class MarketJoin:
    """Frozen decision-time market snapshot joined to a research market.

    R1 (PR #118 P0-3): ``snapshot_ts`` is the REAL quote capture
    timestamp (never rewritten to ``decision_ts``) and is guaranteed
    ``<= decision_ts`` — fail-closed against look-ahead.
    """

    market_id: str
    decision_ts: datetime
    snapshot_ts: datetime
    q_mid: dict[Outcome, Decimal]
    best_bid: dict[Outcome, Decimal]
    best_ask: dict[Outcome, Decimal]
    spread: dict[Outcome, Decimal]

    def market_ranking(self) -> tuple[Outcome, Outcome, Outcome]:
        ordered = sorted(OUTCOMES, key=lambda o: self.q_mid[o], reverse=True)
        return (ordered[0], ordered[1], ordered[2])  # type: ignore[return-value]


def join_market_snapshot(
    research: ResearchAssessmentV2,
    market: FootballMarket,
    *,
    decision_ts: datetime,
    snapshot_ts: datetime | None = None,
    config: EdgeConfig | None = None,
) -> MarketJoin:
    """Join research (frozen) with the decision-time market snapshot.

    R1 (PR #118 P0-3) fail-closed provenance contract:

    - ``snapshot_ts`` (the quote capture time) is REQUIRED — the
      production path may not bypass the look-ahead check by omitting
      it.
    - ANY ``snapshot_ts > decision_ts`` is rejected, no freshness
      exemption: the freshness window is only a lower bound (a
      snapshot older than ``max_snapshot_age_seconds`` is unusable;
      a snapshot from the future is NEVER usable).
    - The join keeps the REAL ``snapshot_ts`` value; it is never
      rewritten to ``decision_ts``.
    """
    config = config or EdgeConfig()
    if research.market_id != market.market_id:
        raise MarketJoinError(
            f"market identity mismatch: research={research.market_id} "
            f"market={market.market_id}"
        )
    if snapshot_ts is None:
        raise MarketJoinError(
            "snapshot_ts is required provenance: a join without the "
            "real quote capture timestamp is fail-closed"
        )
    limit = timedelta(seconds=config.max_snapshot_age_seconds)
    age = decision_ts - snapshot_ts
    if snapshot_ts > decision_ts:
        raise MarketJoinError(
            f"market snapshot is from the future relative to the "
            f"decision timestamp (look-ahead): snapshot_ts={snapshot_ts} "
            f"> decision_ts={decision_ts}"
        )
    if age > limit:
        raise MarketJoinError(
            f"market snapshot fails freshness gate: age={age} > {limit}"
        )

    quotes: dict[Outcome, OutcomeQuote] = {q.outcome: q for q in market.quotes}
    mids: dict[Outcome, Decimal] = {}
    bids: dict[Outcome, Decimal] = {}
    asks: dict[Outcome, Decimal] = {}
    spreads: dict[Outcome, Decimal] = {}
    for outcome in OUTCOMES:
        quote = quotes.get(outcome)
        if quote is None or quote.best_bid is None or quote.best_ask is None:
            raise MarketJoinError(
                f"quote unavailable for {outcome.value}: fail-closed "
                "(issue #110 §5.1 quote 不可用或过期)"
            )
        bid, ask = quote.best_bid, quote.best_ask
        if bid > ask or bid <= ZERO or ask >= ONE:
            raise MarketJoinError(
                f"crossed/invalid quote for {outcome.value}: "
                f"bid={bid} ask={ask}"
            )
        bids[outcome] = bid
        asks[outcome] = ask
        mids[outcome] = (bid + ask) / Decimal(2)
        spreads[outcome] = ask - bid

    total = sum(mids.values(), ZERO)
    if total <= ZERO:
        raise MarketJoinError("market midpoints do not sum to a positive total")
    q_mid = {outcome: mids[outcome] / total for outcome in OUTCOMES}
    return MarketJoin(
        market_id=market.market_id,
        decision_ts=decision_ts,
        snapshot_ts=snapshot_ts,
        q_mid=q_mid,
        best_bid=bids,
        best_ask=asks,
        spread=spreads,
    )


class EdgeRecord(BaseModel):
    """Per-outcome edge pricing (forecast vs executable)."""

    model_config = ConfigDict(extra="forbid")

    market_id: str
    decision_ts: datetime
    snapshot_ts: datetime
    outcome: Outcome
    p_raw: Decimal
    p_calibrated: Decimal
    p_trade: Decimal
    q_mid: Decimal
    best_bid: Decimal
    best_ask: Decimal
    spread: Decimal
    entry_cost: Decimal
    forecast_edge: Decimal
    net_edge: Decimal
    calibration_version: str


def compute_edge_records(
    *,
    research: ResearchAssessmentV2,
    join: MarketJoin,
    p_raw: Mapping[Outcome, Decimal],
    p_trade: Mapping[Outcome, Decimal],
    p_calibrated: Mapping[Outcome, Decimal] | None = None,
    calibration_version: str = "identity-v0",
    config: EdgeConfig | None = None,
) -> tuple[EdgeRecord, ...]:
    """Price all three outcomes with both edges."""
    config = config or EdgeConfig()
    if p_calibrated is None:
        p_calibrated = p_raw
    records = []
    for outcome in OUTCOMES:
        ask = join.best_ask[outcome]
        entry_cost = (ask * (ONE + config.fee_slippage_buffer)).quantize(
            Decimal("0.0001")
        )
        p_cal = p_calibrated[outcome]
        records.append(
            EdgeRecord(
                market_id=join.market_id,
                decision_ts=join.decision_ts,
                snapshot_ts=join.snapshot_ts,
                outcome=outcome,
                p_raw=p_raw[outcome],
                p_calibrated=p_cal,
                p_trade=p_trade[outcome],
                q_mid=join.q_mid[outcome].quantize(Decimal("0.0001")),
                best_bid=join.best_bid[outcome],
                best_ask=ask,
                spread=join.spread[outcome],
                entry_cost=entry_cost,
                forecast_edge=(p_cal - join.q_mid[outcome]).quantize(
                    Decimal("0.0001")
                ),
                net_edge=(p_trade[outcome] - entry_cost).quantize(
                    Decimal("0.0001")
                ),
                calibration_version=calibration_version,
            )
        )
    return tuple(records)


def select_outcome(
    records: tuple[EdgeRecord, ...],
    *,
    min_net_edge: Decimal,
) -> EdgeRecord | None:
    """Risk-adjusted best positive net edge among H/D/A, else None.

    Positive net edge is the only selection signal: no ranking[0]
    preference, no forced exploration orders (counterfactual ledger already
    buys the data).
    """
    eligible = [r for r in records if r.net_edge > ZERO and r.net_edge >= min_net_edge]
    if not eligible:
        return None
    return max(eligible, key=lambda r: r.net_edge)


_ = math
