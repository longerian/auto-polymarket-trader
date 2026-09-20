"""R9 correctness/closeout regressions (PR #118, R8 blocking review).

P0-1  the finalize checkpoint (frozen-snapshots.json) persists the
      COMPLETE immutable decision context — decision_ts + frozen
      snapshot ids + reference equity + strategy_v2 config revision.
      Recovery of a PARTIALLY-written v2 pass re-runs with the
      ORIGINAL decision_ts/equity (never retry-now / re-latest), so a
      delayed retry is exactly-once even past the freshness window,
      and a config revision drift fails closed instead of silently
      recomputing a different A/B decision.

Failure-injection matrix (all must converge to the clean-run cohort
with byte-identical decision_ts/size/order/fill):
  - crash right AFTER the Forecast ledger row commits
  - crash in the MIDDLE of the 3 Counterfactual rows
  - crash right AFTER the canonical v2 paper order/commitment
  - crash right BEFORE the Executed ledger projection
  - crash right AFTER the Executed ledger projection
"""

from __future__ import annotations

import inspect
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from types import SimpleNamespace

from trader.models import Outcome

from test_issue110_r7_crashcloseout import (
    NOW,
    _config,
    _finalize,
    _initialized_storage,
    _prepare_run, _FakePublic,
)

RETRY_AT = NOW + timedelta(minutes=40)  # far past the 120s freshness window


def _fresh_config(**overrides):
    # tiny freshness window: a retry-now join would be judged stale —
    # only the ORIGINALLY frozen decision_ts keeps the snapshot legal
    return _config(max_market_snapshot_age_seconds=120, **overrides)


def _crash_point(
    monkeypatch,
    *,
    module_cls,
    name,
    when,
    count=1,
):
    """Arm a SystemExit crash at an exact ledger/commitment write."""
    real = getattr(module_cls, name)
    state = {"armed": True, "calls": 0}

    def wrapper(self, *args, **kwargs):
        state["calls"] += 1
        hit = state["calls"] == count and state["armed"]
        if hit and when == "before":
            raise SystemExit(f"hard crash before {name} #{count}")
        result = real(self, *args, **kwargs)
        if hit and when == "after":
            raise SystemExit(f"hard crash after {name} #{count}")
        return result

    wrapper.state = state
    monkeypatch.setattr(module_cls, name, wrapper)
    return state


def _durable_state(storage, ledgers_path: Path) -> dict:
    from trader.ledgers import LedgerStore

    ledgers = LedgerStore(ledgers_path)
    forecasts = [
        {
            "market_id": row["market_id"],
            "decision_ts": row["decision_ts"],
            "snapshot_id": row["snapshot_id"],
            "selected_outcome": row["selected_outcome"],
        }
        for row in ledgers.forecast_records(market_id="m1")
    ]
    counterfactuals = sorted(
        (
            row["decision_ts"],
            row["outcome"],
            str(row["counterfactual_size"]),
            str(row["net_edge"]),
        )
        for row in ledgers.counterfactual_records(market_id="m1")
    )
    executed = sorted(
        (
            row["decision_ts"],
            row["outcome"],
            str(row["size"]),
            str(row["fill_price"]),
            str(row["fee"]),
        )
        for row in ledgers.executed_records(market_id="m1")
    )
    orders = sorted(
        row["payload_json"]
        for row in storage.conn.execute("SELECT payload_json FROM orders")
    )
    fills = sorted(
        (
            str(row["price"]),
            str(row["size"]),
            str(row["fee_amount"] or "0"),
        )
        for row in storage.conn.execute(
            "SELECT price, size, fee_amount FROM order_fills"
        )
    )
    return {
        "forecast": forecasts,
        "counterfactual": counterfactuals,
        "executed": executed,
        "orders": orders,
        "fills": fills,
    }


CRASH_POINTS = {
    "after_forecast": dict(
        module="trader.ledgers.LedgerStore",
        name="record_forecast",
        when="after",
    ),
    "mid_counterfactual": dict(
        module="trader.ledgers.LedgerStore",
        name="record_counterfactual",
        when="after",
        count=2,
    ),
    "after_canonical_order": dict(
        module="trader.storage.Storage",
        name="record_v2_paper_commitment",
        when="after",
    ),
    "before_executed": dict(
        module="trader.ledgers.LedgerStore",
        name="record_executed",
        when="before",
    ),
    "after_executed": dict(
        module="trader.ledgers.LedgerStore",
        name="record_executed",
        when="after",
    ),
}


@pytest.mark.parametrize("point", sorted(CRASH_POINTS))
def test_partial_v2_crash_retry_is_exactly_once_and_frozen_in_time(
    tmp_path, monkeypatch, point
):
    spec = CRASH_POINTS[point]
    module_name, _, class_name = spec["module"].rpartition(".")
    import importlib

    cls = getattr(importlib.import_module(module_name), class_name)

    # ---- clean reference run (original decision context: NOW, eq 500)
    clean = tmp_path / "clean"
    clean_storage = _initialized_storage(clean / "trader.db")
    clean_prepared = _prepare_run(clean, clean_storage)
    result_clean, clean_ledgers = _finalize(
        clean, clean_storage, clean_prepared, monkeypatch, config=_fresh_config()
    )
    clean_state = _durable_state(clean_storage, clean_ledgers)
    assert len(clean_state["forecast"]) == 1
    assert len(clean_state["counterfactual"]) == 3
    assert len(clean_state["executed"]) == 1
    assert len(clean_state["orders"]) == 2  # v1 paper + v2 paper
    assert len(clean_state["fills"]) == 2
    v2_clean = json.loads(
        (result_clean.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_clean[0]["status"] == "paper_order"

    # ---- crash run: identical context, hard crash mid-v2-pass
    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage)
    state = _crash_point(
        monkeypatch,
        module_cls=cls,
        name=spec["name"],
        when=spec["when"],
        count=spec.get("count", 1),
    )
    with pytest.raises(SystemExit):
        _finalize(crash, storage, prepared, monkeypatch, config=_fresh_config())
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # the checkpoint carries the COMPLETE immutable decision context
    checkpoint = json.loads(
        (crash / "runs" / prepared.run_id / "frozen-snapshots.json").read_text(
            encoding="utf-8"
        )
    )
    assert checkpoint["decision_ts"] == NOW.isoformat()
    assert Decimal(checkpoint["equity"]) == Decimal("500")
    assert checkpoint["config_revision"], "config revision must be frozen"
    from trader.config import ab_decision_config_revision

    # R9 (PR #118 P0-1): the frozen revision covers ALL decision-
    # affecting config — strategy_v2 AND config.risk AND the active v1
    # definition/parameters
    assert (
        checkpoint["config_revision"]
        == ab_decision_config_revision(_fresh_config())
    )

    # ---- delayed retry: account equity CHANGED and the retry time is
    # far past the 120s freshness window. The ORIGINAL frozen decision
    # context (decision_ts + equity) must drive the recovery.
    storage.sync_remote_state(
        [], [], [], RETRY_AT,
        account={"cash": "9999", "position_value": "0", "equity": "9999"},
    )
    state["armed"] = False
    result, ledgers_path = _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT, config=_fresh_config()
    )
    assert (result.run_dir / "v2-decisions.json").is_file()

    # exactly-once: full cohort, byte-identical to the clean run
    assert _durable_state(storage, ledgers_path) == clean_state
    v2_retry = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_retry[0]["status"] == "paper_order"
    assert v2_retry[0]["size"] == v2_clean[0]["size"]

    # a THIRD full retry adds nothing (idempotent completion)
    _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT + timedelta(minutes=1),
        config=_fresh_config(),
    )
    assert _durable_state(storage, ledgers_path) == clean_state


def test_config_revision_drift_fails_closed(tmp_path, monkeypatch):
    from trader.storage import Storage

    crash = tmp_path / "crash"
    storage = _initialized_storage(crash / "trader.db")
    prepared = _prepare_run(crash, storage)
    state = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(crash, storage, prepared, monkeypatch, config=_fresh_config())
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # retry under a DRIFTED strategy_v2 config: fail closed, no silent
    # recomputation of a different A/B decision, artifact not landed
    drifted = _fresh_config(per_market_cap_usd="15")
    state["armed"] = False
    with pytest.raises(ValueError, match="config revision drifted"):
        _finalize(
            crash, storage, prepared, monkeypatch, at=RETRY_AT, config=drifted
        )
    assert not (crash / "runs" / prepared.run_id / "v2-decisions.json").is_file()

    # the SAME config recovers normally
    result, ledgers_path = _finalize(
        crash, storage, prepared, monkeypatch, at=RETRY_AT, config=_fresh_config()
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert len(_durable_state(storage, ledgers_path)["orders"]) == 2


# ---------------------------------------------------------------------------
# P0-2: paper-only eligibility/sizing context for the v1 A/B baseline
# ---------------------------------------------------------------------------


class _GeoBlockedPublic(_FakePublic):
    def check_geoblock(self):
        return SimpleNamespace(blocked=True, country="XX", region="XX")


class _HostileLiveGateway:
    """A live execution environment that is unavailable on EVERY axis:
    geo blocked, zero cash / collateral allowance, account config
    mismatch, live risk exhausted, live fee endpoint down."""

    def account_state(self):
        return {
            "cash": Decimal("0"),
            "position_value": Decimal("0"),
            "equity": Decimal("500"),
            "open_risk": Decimal("0"),
            "collateral_allowance": Decimal("0"),
            "balance_matches_configured_order": False,
            "positions": [],
        }

    def open_orders(self):
        return []

    def trades(self):
        return []

    def positions(self):
        return []

    def platform_fee_descriptor(self, token_id):
        from trader.polymarket_live import PlatformFeeUnavailable

        raise PlatformFeeUnavailable("live fee endpoint down")


def _market_with_min(market_id: str = "m1"):
    from trader.models import OutcomeQuote

    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"tok-{outcome.value}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
            min_order_size=Decimal("5"),
            tick_size=Decimal("0.01"),
        )

    from trader.models import FootballMarket

    return FootballMarket(
        market_id=market_id,
        event_id=f"event-{market_id}",
        question="Who wins?",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(hours=5),
        rules="90 minutes",
        rules_verified=True,
        quotes=(
            quote(Outcome.HOME, "0.48", "0.52"),
            quote(Outcome.DRAW, "0.26", "0.30"),
            quote(Outcome.AWAY, "0.16", "0.20"),
        ),
    )


def test_p0_2_v1_baseline_paper_context_immune_to_live_environment(
    tmp_path, monkeypatch
):
    from trader.execution import ExecutionService

    storage = _initialized_storage(tmp_path / "trader.db")
    market = _market_with_min()
    prepared = _prepare_run(tmp_path, storage, market=market)
    frozen = storage.latest_market_snapshot("m1")
    # paper reference capital: min(1000*1%, 8) = 8 -> budget 8*0.5 = 4
    storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "1000", "position_value": "0", "equity": "1000"},
    )

    service = ExecutionService(
        _config(), storage, _GeoBlockedPublic([market]), _HostileLiveGateway()
    )
    # live risk capacity fully exhausted
    monkeypatch.setattr(
        storage, "daily_remaining", Decimal("0"), raising=False
    )
    monkeypatch.setattr(
        storage, "open_remaining", Decimal("0"), raising=False
    )

    # the production dual-paper wiring: paper-only baseline context
    result, ledgers_path = _finalize(
        tmp_path,
        storage,
        prepared,
        monkeypatch,
        preflight=service.paper_baseline_preflight_strategy,
    )
    decision = result.plan.candidates[0]
    assert decision.decision == "recommend", list(decision.blockers)

    conn = storage.conn
    v1_paper = conn.execute(
        "SELECT payload_json FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchall()
    v2_paper = conn.execute(
        "SELECT payload_json FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchall()
    assert len(v1_paper) == 1 and len(v2_paper) == 1, (
        "the hostile LIVE environment must not stop either paper book"
    )

    # the v1 paper sizing came from the PAPER context: paper reference
    # capital (equity 500) + the shared paper fee model
    v1_payload = json.loads(v1_paper[0]["payload_json"])
    assert Decimal(v1_payload["fee"]) >= 0
    assert Decimal(v1_payload["size"]) > 0

    # the paper-only report itself: ready, paper fee source, paper
    # capital budget (min(1000*1%, 8) = 8 -> budget 8*0.5 = 4)
    paper_report = service.paper_baseline_preflight_strategy(
        decision.recommended_strategy_id,
        NOW,
        market=frozen[2],
        # R9 (PR #118 P0-1): the paper reference capital is the frozen
        # checkpoint equity binding, never a latest_account_snapshot()
        frozen_equity=Decimal("1000"),
    )
    assert paper_report.ready, list(paper_report.blockers)
    assert paper_report.fee_source == "paper_fee_model"
    assert paper_report.risk_budget == Decimal("4")
    assert paper_report.geo_blocked is False

    # counterfactual: the REAL live preflight under the same hostile
    # environment IS blocked (geo / collateral / live risk / live fee)
    # — the environment difference is real but must not leak into the
    # A/B paper judgment (the live sync below overwrites the persisted
    # account with the hostile gateway state, so the paper checks run
    # FIRST)
    live_report = service.preflight_strategy(
        decision.recommended_strategy_id, NOW, market=frozen[2]
    )
    assert not live_report.ready
    blockers = " | ".join(live_report.blockers)
    for fragment in (
        "geographic restriction",
        "collateral",
        "daily risk capacity",
        "platform fee is unavailable",
    ):
        assert fragment in blockers, blockers


# ---------------------------------------------------------------------------
# P1-1: head-to-head pairing key includes research_lineage_id
# ---------------------------------------------------------------------------


def test_p1_1_head_to_head_pairs_only_same_research_lineage(
    tmp_path, monkeypatch
):
    """Same (market_id, market_snapshot_id) but a DIFFERENT frozen
    research artifact hash must NOT be mis-paired; lineage-less dirty
    rows stay unpaired diagnostics only."""
    from test_issue110_r5_review import _settled_pair
    from trader.ledgers import LedgerStore as _LedgerStore
    from trader.promotion_metrics_v2 import head_to_head_report

    storage, ledgers_path = _settled_pair(tmp_path, monkeypatch)
    conn = storage.conn

    # the REAL v1 baseline strategy/order of the settled pair
    real_v1 = conn.execute(
        """
        SELECT s.id AS sid, s.payload_json AS spayload, s.research_id,
               s.market_id, s.mode, s.valid_until,
               s.strategy_definition_id, s.market_snapshot_id,
               s.decision_phase,
               (SELECT payload_json FROM orders
                 WHERE strategy_id = s.id ORDER BY id LIMIT 1)
                   AS opayload
        FROM strategies s
        WHERE json_extract(s.payload_json, '$.generation') IS NULL
          AND EXISTS(SELECT 1 FROM strategy_results sr
                     WHERE sr.strategy_id = s.id)
        """
    ).fetchone()
    assert real_v1 is not None and real_v1["opayload"] is not None

    # an IMPOSTOR v1.1.1 row: SAME market + SAME snapshot id, but a
    # DIFFERENT research lineage (a re-finalize with edited research)
    impostor_order = json.loads(real_v1["opayload"])
    impostor_order["research_lineage_id"] = "deadbeefdeadbeef"
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, strategy_definition_id,
            market_snapshot_id, decision_phase, created_at
        ) VALUES ('impostor-s', ?, 'm1', 'conservative', 0, 'candidate',
                  ?, ?, ?, ?, 'T24', ?)
        """,
        (
            real_v1["research_id"],
            real_v1["valid_until"],
            real_v1["spayload"],
            real_v1["strategy_definition_id"],
            real_v1["market_snapshot_id"],
            NOW.isoformat(),
        ),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES ('impostor-s','m1',?,'home',1,'0.5','executed','10','5',
                  '0','10','5','{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO orders(
            idempotency_key, strategy_id, status, remote_order_id,
            created_at, updated_at, payload_json
        ) VALUES ('paper-impostor', 'impostor-s', 'PAPER',
                  'paper-impostor-r', ?, ?, ?)
        """,
        (
            NOW.isoformat(),
            NOW.isoformat(),
            json.dumps(impostor_order, sort_keys=True, separators=(",", ":")),
        ),
    )
    # a LINEAGE-LESS dirty row (pre-R7 history): same market+snapshot
    dirty_order = dict(impostor_order)
    dirty_order.pop("research_lineage_id")
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, strategy_definition_id,
            market_snapshot_id, decision_phase, created_at
        ) VALUES ('dirty-s', ?, 'm1', 'conservative', 0, 'candidate',
                  ?, ?, ?, ?, 'T24', ?)
        """,
        (
            real_v1["research_id"],
            real_v1["valid_until"],
            real_v1["spayload"],
            real_v1["strategy_definition_id"],
            real_v1["market_snapshot_id"],
            NOW.isoformat(),
        ),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES ('dirty-s','m1',?,'home',1,'0.5','executed','10','5',
                  '0','10','5','{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO orders(
            idempotency_key, strategy_id, status, remote_order_id,
            created_at, updated_at, payload_json
        ) VALUES ('paper-dirty', 'dirty-s', 'PAPER',
                  'paper-dirty-r', ?, ?, ?)
        """,
        (
            NOW.isoformat(),
            NOW.isoformat(),
            json.dumps(dirty_order, sort_keys=True, separators=(",", ":")),
        ),
    )
    conn.commit()

    report = head_to_head_report(storage, _LedgerStore(ledgers_path))
    # exactly ONE paired cohort: the TRUE lineage triple; the impostor
    # (different research hash, same snapshot) and the lineage-less
    # dirty row are unpaired diagnostics, never mis-paired metrics
    assert report["pairing"]["key"] == [
        "market_id",
        "market_snapshot_id",
        "research_lineage_id",
    ]
    assert report["pairing"]["paired_cohorts"] == 1
    assert report["v1_paper"]["n"] == 1
    assert report["v2_paper"]["n"] == 1
    assert report["pairing"]["baseline_unpaired"] == 2


# ---------------------------------------------------------------------------
# P1-2: V1_PAPER_BASELINE paper 200/day operational circuit breaker
# ---------------------------------------------------------------------------


def test_p1_2_v1_paper_baseline_circuit_breaker_fails_closed(
    tmp_path, monkeypatch
):
    """The v1.1.1 paper book has the SAME generation-scoped 200/day\n    operational runaway breaker as the v2 book: at the high-water mark\n    the baseline Paper fails closed (durable diagnostic + no order),\n    while the v2 book (independent count) is unaffected."""
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    # seed the V1_PAPER_BASELINE book at the 200/day high-water mark
    # (issue #296: the seed lives on its OWN market — a (market,
    # phase) seed on the finalize market would now be treated as an
    # already-committed duplicate — idempotency skip — instead of
    # walking the breaker this test exercises)
    conn = storage.conn
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES ('seed-market', 'seed-event', 'epl', 'seed', ?, '',
                  1, 0, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO research_runs(
            id, market_id, phase, created_at, assessment_json
        ) VALUES ('seed-r', 'seed-market', 'T24', ?, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, market_snapshot_id,
            decision_phase, created_at
        ) VALUES ('seed-s', 'seed-r', 'seed-market', 'conservative', 0,
                  'candidate', ?, '{}', NULL, 'T24', ?)
        """,
        (NOW.isoformat(), NOW.isoformat()),
    )
    payload = json.dumps(
        {"paper_trading": True, "generation": "v1_1_1_paper_baseline"},
        sort_keys=True,
        separators=(",", ":"),
    )
    for i in range(200):
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, 'seed-s', 'PAPER', ?, ?, ?, ?)
            """,
            (
                f"seed-{i}",
                f"paper-seed-{i}",
                NOW.date().isoformat() + "T00:00:00+00:00",
                NOW.date().isoformat() + "T00:00:00+00:00",
                payload,
            ),
        )
    conn.commit()

    result, ledgers_path = _finalize(tmp_path, storage, prepared, monkeypatch)
    decision = result.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert any(
        "circuit breaker" in blocker for blocker in decision.blockers
    ), list(decision.blockers)

    # the blocked baseline landed NO new v1 paper order
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL"
    ).fetchone()[0] == 0
    # a durable operational diagnostic was recorded
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE kind = 'order_circuit_breaker'"
    ).fetchone()[0] >= 1
    # the v2 challenger book (independent generation count) still runs
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order"
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchone()[0] == 1
