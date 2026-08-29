"""R1 review (PR #118) regression: Market Join look-ahead leakage.

P0-3: the join used to accept a snapshot NEWER than the decision time
(as long as it was within the freshness window) and then overwrote
``MarketJoin.snapshot_ts`` with ``decision_ts``, destroying the real
capture timestamp. Both are hindsight-enabling defects.

Fixed contract (fail-closed):
- ``snapshot_ts`` is REQUIRED provenance — omitting it cannot bypass
  the check.
- any ``snapshot_ts > decision_ts`` is rejected outright (freshness is
  only a lower bound: too OLD is unusable; the future is never usable).
- the persisted ``snapshot_ts`` is the REAL capture timestamp; the
  decision timestamp is carried separately.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trader.edge_engine import (
    EdgeConfig,
    MarketJoinError,
    join_market_snapshot,
)
from trader.models import FootballMarket, Outcome, OutcomeQuote

from test_issue110_phase_b_edge import _market, _research

DECISION_TS = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


def test_join_without_snapshot_ts_fails_closed() -> None:
    # Provenance cannot be bypassed by omitting the capture timestamp.
    with pytest.raises(MarketJoinError, match="snapshot_ts is required"):
        join_market_snapshot(
            _research(), _market(), decision_ts=DECISION_TS
        )


def test_snapshot_newer_than_decision_rejected_even_one_second() -> None:
    # Previously a snapshot +60s passed when limit=300s: look-ahead.
    future = DECISION_TS + timedelta(seconds=1)
    with pytest.raises(MarketJoinError, match="future"):
        join_market_snapshot(
            _research(),
            _market(),
            decision_ts=DECISION_TS,
            snapshot_ts=future,
        )


def test_snapshot_equal_to_decision_is_accepted() -> None:
    join = join_market_snapshot(
        _research(),
        _market(),
        decision_ts=DECISION_TS,
        snapshot_ts=DECISION_TS,
    )
    assert join.snapshot_ts == DECISION_TS


def test_join_preserves_real_snapshot_ts_not_decision_ts() -> None:
    real = DECISION_TS - timedelta(seconds=120)
    join = join_market_snapshot(
        _research(),
        _market(),
        decision_ts=DECISION_TS,
        snapshot_ts=real,
    )
    assert join.snapshot_ts == real
    assert join.snapshot_ts != DECISION_TS
    assert join.decision_ts == DECISION_TS


def test_stale_snapshot_still_rejected() -> None:
    stale = DECISION_TS - timedelta(seconds=3601)
    with pytest.raises(MarketJoinError, match="freshness"):
        join_market_snapshot(
            _research(),
            _market(),
            decision_ts=DECISION_TS,
            snapshot_ts=stale,
            config=EdgeConfig(max_snapshot_age_seconds=3600),
        )


def test_edge_records_carry_both_timestamps() -> None:
    from trader.edge_engine import compute_edge_records

    real = DECISION_TS - timedelta(seconds=30)
    join = join_market_snapshot(
        _research(),
        _market(),
        decision_ts=DECISION_TS,
        snapshot_ts=real,
    )
    p = {"home": Decimal("0.5"), "draw": Decimal("0.3"), "away": Decimal("0.2")}
    records = compute_edge_records(
        research=_research(),
        join=join,
        p_raw=p,
        p_trade=p,
    )
    for record in records:
        assert record.decision_ts == DECISION_TS
        assert record.snapshot_ts == real


_ = (FootballMarket, Outcome, OutcomeQuote)
