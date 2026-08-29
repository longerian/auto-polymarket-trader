"""Issue #110 Phase B: Market Join + H/D/A edge engine + three ledgers.

Acceptance (issue #110 §四/§五/§六):

- Market joins AFTER research freeze, same decision timestamp; joins
  record q_mid (normalized midpoint), best_bid/best_ask, spread,
  fee/slippage buffer, freshness.
- Two edges: forecast_edge = p_calibrated - q_mid (research skill) and
  net_edge = p_trade - entry_cost (executable), where entry_cost =
  executable best ask + fee/slippage buffer. Trading decisions use
  net_edge only, never the midpoint.
- Edge engine prices ALL of H/D/A and picks the risk-adjusted maximal
  positive net edge — not ranking[0].
- Three ledgers: Forecast (every valid research), Shadow (every
  priceable candidate, counterfactual), Executed (real gated trades
  with fill/slippage/fee/P&L/edge realization). No exploration orders
  are forced to "buy data".
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trader.edge_engine import (
    EdgeConfig,
    MarketJoinError,
    compute_edge_records,
    join_market_snapshot,
    select_outcome,
)
from trader.models import FootballMarket, Outcome, OutcomeQuote
from trader.research_v2 import ResearchAssessmentV2

# --- fixtures ---------------------------------------------------------------


def _research(**overrides) -> ResearchAssessmentV2:
    payload = {
        "market_id": "m-001",
        "researched_at": "2026-08-29T00:00:00+00:00",
        "forecast_probabilities": {
            "home": "0.5",
            "draw": "0.3",
            "away": "0.2",
        },
        "confidence": "medium",
        "evidence": [
            {
                "claim": "home side has full squad",
                "source_url": "https://example.com/news",
                "source_name": "Example",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away counterattack risk",
        "summary": "home favorite",
    }
    payload.update(overrides)
    return ResearchAssessmentV2.model_validate(payload)


def _market(
    home_bid="0.48", home_ask="0.52",
    draw_bid="0.27", draw_ask="0.31",
    away_bid="0.16", away_ask="0.20",
) -> FootballMarket:
    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"tok-{outcome.value}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
        )

    return FootballMarket(
        market_id="m-001",
        event_id="e-001",
        question="Who wins?",
        competition="epl",
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff_at=datetime(2026, 8, 30, 15, 0, tzinfo=UTC),
        rules="90 minutes",
        rules_verified=True,
        quotes=(
            quote(Outcome.HOME, home_bid, home_ask),
            quote(Outcome.DRAW, draw_bid, draw_ask),
            quote(Outcome.AWAY, away_bid, away_ask),
        ),
    )


DECISION_TS = datetime(2026, 8, 29, 14, 0, tzinfo=UTC)


# --- Market Join -------------------------------------------------------------


def test_join_normalizes_midpoints_and_records_book_details() -> None:
    # R1 (PR #118 P0-3): snapshot_ts provenance is required and the
    # real capture timestamp is preserved (separate from decision_ts).
    join = join_market_snapshot(
        _research(), _market(),
        decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
    )
    # raw mids: 0.50, 0.29, 0.18 -> total 0.97 -> normalized q_mid sums to 1
    assert sum(join.q_mid.values(), Decimal(0)) == pytest.approx(
        Decimal(1), abs=Decimal("0.000001")
    )
    assert join.q_mid[Outcome.HOME] == pytest.approx(
        Decimal("0.5") / Decimal("0.97"), abs=Decimal("0.0001")
    )
    assert join.best_ask[Outcome.HOME] == Decimal("0.52")
    assert join.spread[Outcome.DRAW] == Decimal("0.04")
    assert join.snapshot_ts == DECISION_TS


def test_join_freshness_fail_closed_on_stale_snapshot() -> None:
    config = EdgeConfig(max_snapshot_age_seconds=300)
    stale = DECISION_TS - timedelta(seconds=301)
    with pytest.raises(MarketJoinError, match="freshness"):
        join_market_snapshot(
            _research(), _market(), decision_ts=DECISION_TS, snapshot_ts=stale,
            config=config,
        )
    fresh = DECISION_TS - timedelta(seconds=299)
    join_market_snapshot(
        _research(), _market(), decision_ts=DECISION_TS, snapshot_ts=fresh,
        config=config,
    )
    # R1 (PR #118 P0-3): ANY future snapshot is rejected, even one
    # second ahead — no freshness-window exemption for look-ahead.
    future = DECISION_TS + timedelta(seconds=1)
    with pytest.raises(MarketJoinError, match="future"):
        join_market_snapshot(
            _research(), _market(), decision_ts=DECISION_TS, snapshot_ts=future,
            config=config,
        )


def test_join_fail_closed_on_missing_or_crossed_quotes() -> None:
    missing = _market().model_copy(
        update={
            "quotes": (
                OutcomeQuote(
                    outcome=Outcome.HOME,
                    token_id="tok-home",
                    best_bid=Decimal("0.48"),
                    best_ask=Decimal("0.52"),
                ),
                OutcomeQuote(
                    outcome=Outcome.DRAW,
                    token_id="tok-draw",
                    best_bid=Decimal("0.27"),
                    best_ask=Decimal("0.31"),
                ),
                OutcomeQuote(outcome=Outcome.AWAY, token_id="tok-away"),
            )
        }
    )
    with pytest.raises(MarketJoinError):
        join_market_snapshot(
            _research(), missing,
            decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
        )
    crossed = _market(
        home_bid="0.55", home_ask="0.52"
    )
    with pytest.raises(MarketJoinError):
        join_market_snapshot(
            _research(), crossed,
            decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
        )


def test_join_market_identity_must_match_research() -> None:
    other = _market().model_copy(update={"market_id": "m-other"})
    with pytest.raises(MarketJoinError, match="identity"):
        join_market_snapshot(
            _research(), other,
            decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
        )


# --- Edge records: two edges, all three outcomes -----------------------------


def test_edge_records_cover_all_outcomes_with_both_edges() -> None:
    join = join_market_snapshot(
        _research(), _market(),
        decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
    )
    records = compute_edge_records(
        research=_research(),
        join=join,
        p_raw={o: Decimal(x) for o, x in zip(
            (Outcome.HOME, Outcome.DRAW, Outcome.AWAY), ("0.5", "0.3", "0.2")
        )},
        p_trade={o: Decimal(x) for o, x in zip(
            (Outcome.HOME, Outcome.DRAW, Outcome.AWAY), ("0.5", "0.3", "0.2")
        )},
        calibration_version="identity-v0",
    )
    assert {r.outcome for r in records} == set(Outcome)
    for record in records:
        assert record.forecast_edge == pytest.approx(
            record.p_calibrated - record.q_mid, abs=Decimal("0.000001")
        )
        expected_entry = (
            record.best_ask * (1 + EdgeConfig().fee_slippage_buffer)
        ).quantize(Decimal("0.0001"))
        assert record.entry_cost == expected_entry
        assert record.net_edge == pytest.approx(
            record.p_trade - record.entry_cost, abs=Decimal("0.000001")
        )


def test_select_outcome_picks_max_positive_net_edge_not_ranking_top() -> None:
    # home is most likely but fully priced (ask 0.52); away is cheap
    # (ask 0.20) and underpriced relative to p=0.2 blended upward
    join = join_market_snapshot(
        _research(),
        _market(home_bid="0.48", home_ask="0.52", away_bid="0.16", away_ask="0.18"),
        decision_ts=DECISION_TS,
        snapshot_ts=DECISION_TS,
    )
    p = {o: Decimal(x) for o, x in zip(
        (Outcome.HOME, Outcome.DRAW, Outcome.AWAY), ("0.5", "0.3", "0.2")
    )}
    records = compute_edge_records(
        research=_research(),
        join=join,
        p_raw=p,
        p_trade=p,
        calibration_version="identity-v0",
    )
    best = select_outcome(records, min_net_edge=Decimal("0.01"))
    assert best is not None
    assert best.outcome is not Outcome.HOME  # ranking[0] is home
    assert best.net_edge == max(r.net_edge for r in records)
    assert best.net_edge >= Decimal("0.01")


def test_select_outcome_returns_none_when_no_positive_edge() -> None:
    join = join_market_snapshot(
        _research(), _market(),
        decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
    )
    p = {o: Decimal(x) for o, x in zip(
        (Outcome.HOME, Outcome.DRAW, Outcome.AWAY), ("0.1", "0.1", "0.1")
    )}
    # deliberately sub-zero edges for every outcome
    records = compute_edge_records(
        research=_research(),
        join=join,
        p_raw=p,
        p_trade=p,
        calibration_version="identity-v0",
    )
    assert select_outcome(records, min_net_edge=Decimal("0.02")) is None


def test_edge_record_is_pydantic_serializable() -> None:
    join = join_market_snapshot(
        _research(), _market(),
        decision_ts=DECISION_TS, snapshot_ts=DECISION_TS,
    )
    p = {o: Decimal("0.5") for o in Outcome}
    records = compute_edge_records(
        research=_research(), join=join, p_raw=p, p_trade=p,
        calibration_version="identity-v0",
    )
    for record in records:
        data = record.model_dump(mode="json")
        assert data["outcome"] in ("home", "draw", "away")
        assert isinstance(data["net_edge"], str)
