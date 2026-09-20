"""Issue #296 regressions: T-24 catch-up duplicate paper orders.

Root cause: the T-24 catch-up path re-finalizes the whole plan under
a NEW input fingerprint, which renames the candidate strategy_id
(``-t24-<hash>`` infix) and therefore the derived paper idempotency
key — the per-strategy idempotency lookup missed the ALREADY-LANDED
order and a second T-24 paper commitment for the same market landed.

Fixed behavior asserted here:

  a) repro: same market already has an existing (older-fingerprint)
     T-24 paper order; the re-finalize under a new strategy_id is
     gated — exactly ONE T-24 paper order remains, the decision is
     no_trade with the duplicate blocker, and an audit row records
     the gate hit;
  b) a normal FIRST T-24 finalize is unaffected (one order, one
     fill, decision recommend);
  c) the T-2 channel is EXEMPT: one paper order per channel per
     market is the designed dual-channel shape — a T-2 run on the
     same market still lands its own order after the T-24 order;
  d) same-strategy_id crash-recovery semantics are unchanged: the
     deterministic idempotency hit still short-circuits (recovery,
     not the duplicate gate) and a no-op re-finalize adds nothing.
"""

from __future__ import annotations

import json
from datetime import timedelta

from test_issue110_r7_crashcloseout import (
    NOW,
    RESEARCH_V2,
    _config,
    _finalize,
    _initialized_storage,
    _market,
    _prepare_run,
)


def _paper_orders(storage, *, market_id: str, decision_phase: str) -> list:
    """v1.1.1 baseline-book paper orders (ab_rollout lineage) for a
    (market, phase) — the EDGE_SIZED_V2 challenger book is excluded:
    one order per book per market is the designed A/B shape."""
    return storage.conn.execute(
        "SELECT o.id, o.strategy_id, o.remote_order_id FROM orders o"
        " JOIN strategies s ON s.id = o.strategy_id"
        " WHERE s.market_id = ? AND s.decision_phase = ?"
        " AND o.status = 'PAPER'"
        " AND o.remote_order_id LIKE 'paper-%'"
        " AND json_extract(o.payload_json, '$.generation')"
        " IS NOT 'edge_sized_v2'"
        " ORDER BY o.id",
        (market_id, decision_phase),
    ).fetchall()


def _v1_paper_total(storage) -> int:
    return storage.conn.execute(
        "SELECT COUNT(*) FROM orders"
        " WHERE status = 'PAPER' AND remote_order_id LIKE 'paper-%'"
        " AND json_extract(payload_json, '$.generation')"
        " IS NOT 'edge_sized_v2'"
    ).fetchone()[0]


# ---------------------------------------------------------------------------
# b) normal first finalize: exactly one T-24 paper commitment
# ---------------------------------------------------------------------------


def test_first_t24_finalize_lands_exactly_one_paper_order(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    result, _ = _finalize(tmp_path, storage, prepared, monkeypatch)

    orders = _paper_orders(storage, market_id="m1", decision_phase="T24")
    assert len(orders) == 1
    assert _v1_paper_total(storage) == 1
    assert result.plan.candidates[0].decision == "recommend"


# ---------------------------------------------------------------------------
# a) repro: research back-fill -> new fingerprint -> new strategy_id ->
#    the duplicate T-24 paper commitment is gated
# ---------------------------------------------------------------------------


def test_t24_catchup_infix_drift_does_not_duplicate_paper_order(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    _first, _ = _finalize(tmp_path, storage, prepared, monkeypatch)
    first_orders = _paper_orders(
        storage, market_id="m1", decision_phase="T24"
    )
    assert len(first_orders) == 1
    first_strategy_id = first_orders[0]["strategy_id"]
    # the FIRST finalize has no fingerprint infix (fresh plan); the
    # duplicate arrives later under a `-t24-<hash>` renamed lineage
    assert "-t24-" not in first_strategy_id

    # The research artifact is back-filled/rewritten: the plan input
    # fingerprint changes, the whole T-24 plan re-finalizes under a
    # NEW strategy_id (-t24-<newhash> infix) — the historical
    # recurrence that produced duplicate paper commitments.
    drifted = dict(RESEARCH_V2)
    drifted["summary"] = "home favorite (rewritten research)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(drifted), encoding="utf-8"
    )

    second, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=NOW + timedelta(hours=1)
    )

    orders = _paper_orders(storage, market_id="m1", decision_phase="T24")
    assert len(orders) == 1, (
        "idempotency infix drift must not land a second T-24 paper "
        "order for the same market"
    )
    assert orders[0]["strategy_id"] == first_strategy_id
    assert _v1_paper_total(storage) == 1

    decision = second.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert any(
        "duplicate paper commitment" in blocker
        for blocker in decision.blockers
    ), decision.blockers

    # the gate hit is audited (audit_events table, kind column)
    rows = storage.conn.execute(
        "SELECT payload_json FROM audit_events"
        " WHERE kind = 'paper_duplicate_commitment_gate'"
    ).fetchall()
    assert rows, "duplicate gate hit must leave an audit trail"
    payload = json.loads(rows[0]["payload_json"])
    assert payload["market_id"] == "m1"
    assert payload["decision_phase"] == "T24"


# ---------------------------------------------------------------------------
# a2) P2 regression: a NULL-generation T-24 order must NOT be
#     silently dropped by the exclude_generation filter — the gate
#     still hits for (market, T24) even when the existing order's
#     payload carries no `generation` key.
# ---------------------------------------------------------------------------


def test_null_generation_t24_order_is_not_silently_dropped(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _first, _ = _finalize(tmp_path, storage, prepared, monkeypatch)

    # strip `generation` from the landed order's payload: the SQL
    # `json_extract(...) IS NOT ?` form evaluates to NULL for these
    # rows and silently EXCLUDED them from the duplicate gate
    # (fail-open). The COALESCE fix must count them instead.
    row = storage.conn.execute(
        "SELECT id, payload_json FROM orders"
        " WHERE status = 'PAPER' AND remote_order_id LIKE 'paper-%'"
    ).fetchone()
    payload = json.loads(row["payload_json"])
    assert "generation" in payload  # sanity: key exists pre-strip
    payload.pop("generation")
    storage.conn.execute(
        "UPDATE orders SET payload_json = ? WHERE id = ?",
        (json.dumps(payload), row["id"]),
    )
    storage.conn.commit()

    # direct unit check: the gate lookup still sees the NULL-
    # generation row (it is NOT excludable by exclude_generation)
    from trader.paper_execution import (
        existing_paper_orders_for_market_phase,
    )

    seen = existing_paper_orders_for_market_phase(
        storage,
        market_id="m1",
        decision_phase="T24",
        exclude_generation="edge_sized_v2",
    )
    assert len(seen) == 1, (
        "a NULL-generation paper order must count toward the "
        "duplicate gate, not be silently dropped"
    )

    # end-to-end: the drifted re-finalize is still gated — no second
    # T-24 paper commitment, duplicate blocker present
    drifted = dict(RESEARCH_V2)
    drifted["summary"] = "home favorite (rewritten research)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(drifted), encoding="utf-8"
    )
    second, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=NOW + timedelta(hours=1)
    )
    assert len(
        _paper_orders(storage, market_id="m1", decision_phase="T24")
    ) == 1
    decision = second.plan.candidates[0]
    assert decision.decision == "no_trade"
    assert any(
        "duplicate paper commitment" in blocker
        for blocker in decision.blockers
    ), decision.blockers


# ---------------------------------------------------------------------------
# c) the T-2 channel is exempt from the T-24 duplicate gate
# ---------------------------------------------------------------------------


def test_t2_finalize_is_not_gated_by_t24_duplicate_orders(
    tmp_path, monkeypatch
):
    from trader.daily import finalize_t2_run, prepare_t2_run

    storage = _initialized_storage(tmp_path / "trader.db")
    market = _market("m1", kickoff=NOW + timedelta(hours=3, minutes=30))
    prepared = _prepare_run(tmp_path, storage, market=market)
    _finalize(tmp_path, storage, prepared, monkeypatch)
    assert len(
        _paper_orders(storage, market_id="m1", decision_phase="T24")
    ) == 1

    # T-2 phase: the kickoff window now qualifies the market. The
    # T-2 finalize runs AFTER the market already holds a T-24 paper
    # order — it must NOT see the T-24 duplicate blocker (the T-2
    # channel's commitment shape is its own design, untouched here).
    t2 = prepare_t2_run(
        storage,
        _FakePublic([market]),
        tmp_path / "runs",
        prepared.run_id,
        2,
        NOW + timedelta(hours=1, minutes=30),
        candidate_key="m001",
    )
    t2_research = dict(RESEARCH_V2)
    t2_research["ranking"] = ["home", "draw", "away"]
    t2_research["market_consistency"] = "aligned"
    (t2.research_dir / "m001.json").write_text(
        json.dumps(t2_research), encoding="utf-8"
    )
    ledgers_path = tmp_path / "ledgers-t2.sqlite3"
    monkeypatch.setattr("trader.daily.DEFAULT_LEDGERS_PATH", ledgers_path)
    plan = finalize_t2_run(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_id=prepared.run_id,
        now=NOW + timedelta(hours=1, minutes=30),
        preflight_strategy=_t2_preflight,
        candidate_key="m001",
    )

    decision = plan.plan.candidates[0]
    assert decision.decision == "recommend"
    assert not any(
        "duplicate paper commitment" in blocker
        for blocker in decision.blockers
    ), decision.blockers
    # the existing T-24 commitment is untouched by the T-2 run
    assert len(
        _paper_orders(storage, market_id="m1", decision_phase="T24")
    ) == 1


# ---------------------------------------------------------------------------
# d) same-strategy_id recovery / no-op re-finalize adds nothing
# ---------------------------------------------------------------------------


def test_same_strategy_id_retry_is_recovery_not_gate(tmp_path, monkeypatch):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize(tmp_path, storage, prepared, monkeypatch)

    # unchanged inputs: the plan fingerprint matches, finalize is the
    # idempotent fast path — nothing new lands, no gate blocker
    result, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=NOW + timedelta(hours=1)
    )
    assert _v1_paper_total(storage) == 1
    assert result.plan.candidates[0].decision == "recommend"


# ---------------------------------------------------------------------------
# e) a DIFFERENT run re-deciding the same market is NOT gated
#    (cross-run commitments stay risk-cap governed, PR #118 R7)
# ---------------------------------------------------------------------------


def test_next_day_run_on_same_market_is_not_duplicate_gated(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize(tmp_path, storage, prepared, monkeypatch)

    now2 = NOW + timedelta(days=1)
    prepared2 = _prepare_run(
        tmp_path,
        storage,
        prepare_now=now2,
        market=_market(kickoff=now2 + timedelta(hours=5)),
    )
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, at=now2
    )

    decision = result2.plan.candidates[0]
    assert decision.decision == "recommend"
    assert not any(
        "duplicate paper commitment" in blocker
        for blocker in decision.blockers
    ), decision.blockers
    assert len(
        _paper_orders(storage, market_id="m1", decision_phase="T24")
    ) == 2


class _FakePublic:
    def __init__(self, markets):
        self.markets = list(markets)

    def scan(self, codes, *, starts_after, starts_before):
        return list(self.markets)

    def refresh_market(self, market_id, *, event_id, league):
        return next(m for m in self.markets if m.market_id == market_id)


def _t2_preflight(strategy_id, now):
    from decimal import Decimal
    from types import SimpleNamespace

    return SimpleNamespace(
        ready=True,
        blockers=(),
        limit_price=Decimal("0.52"),
        current_ask=Decimal("0.52"),
        min_order_size=Decimal("5"),
        minimum_required_cost=Decimal("2.60"),
        risk_budget=Decimal("5"),
        target_size=Decimal("9"),
        max_loss=Decimal("4.68"),
        profit_if_hit=Decimal("4.32"),
        max_loss_fraction=Decimal("0.20"),
        reference_capital=Decimal("500"),
        cash_reserve=Decimal("0"),
    )
