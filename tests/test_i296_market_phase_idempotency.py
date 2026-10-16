"""Issue #296 regressions: order-level idempotency keyed on
(market_id, decision_phase) — the T-24 catch-up duplicate-order fix.

Root cause under test: a research-file rewrite changes the whole-plan
input fingerprint, re-finalizes the plan under NEW strategy ids
(``-t24-<hash>`` suffix), and the lineage idempotency key
``paper-fill:{strategy_id}`` no longer matches the already-landed
order — the catch-up used to land a DUPLICATE paper order (three
recurrence waves: 9/5, 9/13, 9/19).

Required behavior:

  1) research rewrite -> fingerprint change -> re-finalize: the SAME
     (market, phase) lands exactly ONE v1 baseline paper order; the
     skip is journaled in ``audit_events``;
  2) T-2 stays an INDEPENDENT channel: after the T-24 order, a T-2
     finalize still lands its own order (phase-keyed, not blocked),
     and a T-2 research rewrite also does not duplicate;
  3) same-lineage crash-recovery retries are UNCHANGED (R10): the
     retry recovers, no duplicate, and does NOT hit the #296 gate;
  4) the (market, phase) query ignores the v2 experiment book.
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import pytest
from test_pipeline_recovery import (
    NOW,
    RESEARCH_V2,
    _FakePublic,
    _finalize,
    _initialized_storage,
    _market,
    _prepare_run,
)

pytestmark = pytest.mark.usefixtures("paper_v2_challenger")

RETRY_AT = NOW + timedelta(minutes=40)
T2_AT = NOW + timedelta(hours=3, minutes=30)


def _v1_paper_orders(storage):
    """All v1.1.1 baseline paper orders with their decision phase."""
    return storage.conn.execute(
        """
        SELECT o.id, o.strategy_id, s.decision_phase
        FROM orders o JOIN strategies s ON s.id = o.strategy_id
        WHERE o.status = 'PAPER'
          AND o.remote_order_id LIKE 'paper-%'
          AND (json_extract(o.payload_json, '$.generation') =
               'v1_1_1_paper_baseline'
               OR json_extract(o.payload_json, '$.ab_rollout')
                  IS NOT NULL)
        ORDER BY o.id
        """
    ).fetchall()


def _skip_events(storage):
    return storage.conn.execute(
        "SELECT payload_json FROM audit_events"
        " WHERE kind = 'paper_order_idempotency_skip'"
    ).fetchall()


# ---------------------------------------------------------------------------
# 1) the core #296 scenario: research rewrite -> fingerprint change ->
#    re-finalize -> catch-up must NOT land a second T-24 order
# ---------------------------------------------------------------------------


def test_t24_research_rewrite_refinalize_lands_exactly_one_order(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    result, _ = _finalize(tmp_path, storage, prepared, monkeypatch)
    assert result.plan.candidates[0].decision == "recommend"
    orders = _v1_paper_orders(storage)
    assert [row["decision_phase"] for row in orders] == ["T24"]
    first_order_id = orders[0]["id"]
    first_strategy_id = orders[0]["strategy_id"]

    # The #296 production pre-state: the quota-incident catch-up
    # REWRITES the research artifact (any content change alters the
    # whole-plan fingerprint), then finalize re-runs the plan under
    # new -t24-<hash> strategy ids.
    rewritten = dict(RESEARCH_V2)
    rewritten["summary"] = "home favorite (revised catch-up rewrite)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(rewritten), encoding="utf-8"
    )

    result2, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    # P1-1: a gate hit must NOT surface as a "recommend" without
    # a covering order — the re-finalized plan returns no_trade and
    # points the operator at the EXISTING commitment instead of the
    # unguarded new fingerprint strategy, while the v1 book still
    # holds exactly ONE T-24 order
    skipped = result2.plan.candidates[0]
    assert skipped.decision == "no_trade"
    assert skipped.recommended_strategy_id is None
    assert any(
        f"order {first_order_id}" in blocker
        for blocker in skipped.blockers
    ), skipped.blockers
    orders2 = _v1_paper_orders(storage)
    assert [row["decision_phase"] for row in orders2] == ["T24"]
    assert orders2[0]["id"] == first_order_id, "duplicate T-24 order landed"
    # and exactly one v1-baseline fill (no duplicated P&L; the v2
    # experiment book follows its own lineage semantics, out of scope)
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM order_fills WHERE order_id IN ("
        " SELECT id FROM orders WHERE"
        " json_extract(payload_json, '$.ab_rollout') IS NOT NULL)"
    ).fetchone()[0] == 1
    # the skip is journaled and auditable
    events = _skip_events(storage)
    assert len(events) == 1, "expected exactly one idempotency skip event"
    payload = json.loads(events[0]["payload_json"])
    assert payload["market_id"] == "m1"
    assert payload["decision_phase"] == "T24"
    assert payload["existing_strategy_id"] == first_strategy_id
    assert payload["skipped_strategy_id"] != first_strategy_id


# ---------------------------------------------------------------------------
# 2) T-2 is an independent channel: one order per market per PHASE
# ---------------------------------------------------------------------------


def test_t2_channel_is_independent_of_the_t24_gate(tmp_path, monkeypatch):
    """T-2 is a SEPARATE channel (design behavior, one order per
    market per phase): a T-2-phase paper order for the same market
    neither trips nor is disturbed by the T-24 (market, phase) gate,
    and a T-2 recheck finalize is unaffected."""
    from test_daily import _config as _t2_config
    from test_daily import _write_research

    from trader.daily import finalize_t2_run, prepare_t2_run

    storage = _initialized_storage(tmp_path / "trader.db")
    market = _market()
    prepared = _prepare_run(tmp_path, storage, market=market)
    result, _ = _finalize(tmp_path, storage, prepared, monkeypatch)
    assert result.plan.candidates[0].decision == "recommend"
    t24_orders = _v1_paper_orders(storage)
    assert [row["decision_phase"] for row in t24_orders] == ["T24"]

    # the T-2 recheck finalize (own research contract, own plan) is
    # NOT gated: it still produces its recommend decision for the
    # same market that already carries the T-24 commitment
    t2 = prepare_t2_run(
        storage,
        _FakePublic([market]),
        tmp_path / "runs",
        prepared.run_id,
        2,
        T2_AT,
        candidate_key="m001",
    )
    _write_research(t2.research_dir / "m001.json", "m1")
    monkeypatch.setattr(
        "trader.daily.DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )
    plan = finalize_t2_run(
        storage,
        _t2_config(),
        tmp_path / "runs",
        prepared.run_id,
        T2_AT,
        lambda sid, n: _t2_preflight(sid, n),
        candidate_key="m001",
    )
    assert plan.plan.candidates[0].decision == "recommend", (
        "the T-2 recheck decision must not be gated by the T-24 order"
    )

    # a T-2-phase paper order (the ExecutionService paper-intercept
    # shape, e.g. production order 100192 of issue #296) coexists:
    # the T-24 gate query still resolves to the T-24 order only
    conn = storage.conn
    conn.execute(
        """
        INSERT INTO research_runs(
            id, market_id, phase, created_at, assessment_json
        ) VALUES ('r-t2-exec', 'm1', 'T2', ?, '{}')
        """,
        (T2_AT.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, market_snapshot_id,
            decision_phase, created_at
        ) VALUES ('s-t2-exec', 'r-t2-exec', 'm1', 'conservative', 0,
                  'candidate', ?, '{}', NULL, 'T2', ?)
        """,
        (T2_AT.isoformat(), T2_AT.isoformat()),
    )
    conn.execute(
        """
        INSERT INTO orders(
            idempotency_key, strategy_id, status, remote_order_id,
            created_at, updated_at, payload_json
        ) VALUES ('t2-exec|paper', 's-t2-exec', 'PAPER',
                  'paper-t2-exec', ?, ?, ?)
        """,
        (
            T2_AT.isoformat(),
            T2_AT.isoformat(),
            json.dumps(
                {"paper_trading": True, "strategy_id": "s-t2-exec"}
            ),
        ),
    )
    conn.commit()

    from trader.paper_execution import (
        existing_v1_paper_order_for_market_phase,
    )

    hit = existing_v1_paper_order_for_market_phase(
        storage, market_id="m1", decision_phase="T24"
    )
    assert hit is not None and hit["strategy_id"] == t24_orders[0]["strategy_id"]

    # and the #296 T-24 rewrite scenario still lands exactly ONE
    # T-24 order while the T-2 order is untouched
    rewritten = dict(RESEARCH_V2)
    rewritten["summary"] = "home favorite (revised catch-up rewrite)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(rewritten), encoding="utf-8"
    )
    result2, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=NOW + timedelta(hours=1)
    )
    # P1-1: the gate hit is a no_trade, not an orderless recommend
    assert result2.plan.candidates[0].decision == "no_trade"
    assert result2.plan.candidates[0].recommended_strategy_id is None
    t24_orders2 = _v1_paper_orders(storage)
    assert [row["decision_phase"] for row in t24_orders2] == ["T24"]
    assert t24_orders2[0]["id"] == t24_orders[0]["id"]
    t2_rows = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE strategy_id = 's-t2-exec'"
    ).fetchone()[0]
    assert t2_rows == 1, "the T-2 channel order must be untouched"
    assert len(_skip_events(storage)) == 1


def _t2_preflight(strategy_id, now):
    """A ready preflight shaped like test_daily's report."""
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


# ---------------------------------------------------------------------------
# 3) same-lineage crash recovery is UNCHANGED (R10) — no gate hit
# ---------------------------------------------------------------------------


def test_same_lineage_crash_retry_recovers_without_gate(tmp_path, monkeypatch):
    import trader.paper_execution as paper_execution

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    real = paper_execution.record_paper_order_and_fill
    state = {"armed": True}

    def wrapper(*args, **kwargs):
        result = real(*args, **kwargs)
        if state["armed"]:
            state["armed"] = False
            raise SystemExit("hard crash after the v1 paper order landed")
        return result

    monkeypatch.setattr(
        paper_execution, "record_paper_order_and_fill", wrapper
    )
    import pytest

    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch)
    assert [row["decision_phase"] for row in _v1_paper_orders(storage)] == [
        "T24"
    ]

    # retry: the SAME lineage recovers via the R10 recovery path —
    # no #296 gate event, still exactly one order and one v1 fill
    state["armed"] = False
    result, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    assert result.plan.candidates[0].decision == "recommend"
    assert [row["decision_phase"] for row in _v1_paper_orders(storage)] == [
        "T24"
    ]
    assert not _skip_events(storage), (
        "a same-lineage recovery retry must not hit the #296 gate"
    )


# ---------------------------------------------------------------------------
# 4) the (market, phase) query ignores the v2 experiment book
# ---------------------------------------------------------------------------


def test_market_phase_query_ignores_v2_book_and_scopes_by_phase(
    tmp_path,
):
    from trader.paper_execution import (
        existing_v1_paper_order_for_market_phase,
    )

    storage = _initialized_storage(tmp_path / "trader.db")
    conn = storage.conn
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES ('mk', 'ev', 'epl', 't', ?, '', 1, 0, '{}')
        """,
        (NOW.isoformat(),),
    )
    conn.execute(
        """
        INSERT INTO research_runs(
            id, market_id, phase, created_at, assessment_json
        ) VALUES ('r1', 'mk', 'T24', ?, '{}')
        """,
        (NOW.isoformat(),),
    )

    def _strategy(sid: str, phase: str):
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, market_snapshot_id,
                decision_phase, created_at
            ) VALUES (?, 'r1', 'mk', 'conservative', 0, 'candidate',
                      ?, '{}', NULL, ?, ?)
            """,
            (sid, NOW.isoformat(), phase, NOW.isoformat()),
        )

    def _order(key: str, sid: str, generation: str | None):
        payload = {"paper_trading": True}
        if generation:
            payload["generation"] = generation
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, ?, 'PAPER', ?, ?, ?, ?)
            """,
            (
                key,
                sid,
                f"paper-{key}",
                NOW.isoformat(),
                NOW.isoformat(),
                json.dumps(payload, sort_keys=True),
            ),
        )

    # a v2 (EDGE_SIZED_V2) order on (mk, T24) must NOT gate the v1 book
    _strategy("s-v2", "T24")
    _order("k-v2", "s-v2", "edge_sized_v2")
    assert (
        existing_v1_paper_order_for_market_phase(
            storage, market_id="mk", decision_phase="T24"
        )
        is None
    )

    # a v1 baseline order gates (mk, T24) but NOT (mk, T2)
    _strategy("s-v1", "T24")
    _order("k-v1", "s-v1", "v1_1_1_paper_baseline")
    hit = existing_v1_paper_order_for_market_phase(
        storage, market_id="mk", decision_phase="T24"
    )
    assert hit is not None and hit["strategy_id"] == "s-v1"
    assert (
        existing_v1_paper_order_for_market_phase(
            storage, market_id="mk", decision_phase="T2"
        )
        is None
    )
    assert (
        existing_v1_paper_order_for_market_phase(
            storage, market_id="other", decision_phase="T24"
        )
        is None
    )
    # legacy v1 rows without a generation field still gate (ab_rollout)
    _strategy("s-legacy", "T2")
    conn.execute(
        """
        INSERT INTO orders(
            idempotency_key, strategy_id, status, remote_order_id,
            created_at, updated_at, payload_json
        ) VALUES ('k-legacy', 's-legacy', 'PAPER', 'paper-k-legacy',
                  ?, ?, ?)
        """,
        (
            NOW.isoformat(),
            NOW.isoformat(),
            json.dumps(
                {"paper_trading": True, "ab_rollout": "v1.1.1-baseline"}
            ),
        ),
    )
    hit_t2 = existing_v1_paper_order_for_market_phase(
        storage, market_id="mk", decision_phase="T2"
    )
    assert hit_t2 is not None and hit_t2["strategy_id"] == "s-legacy"


# ---------------------------------------------------------------------------
# 5) P1-1 regression: a skip is a no_trade — the plan markdown must
#    NOT carry manual-execution guidance for an orderless strategy,
#    and the #110 C1/C2 cash-execution guard is intact for every
#    strategy that DOES carry an A/B paper order
# ---------------------------------------------------------------------------


def test_skip_surfaces_no_execution_guidance_and_guard_stands(
    tmp_path, monkeypatch
):
    from trader.execution import (
        ExecutionRejected,
        reject_ab_rollout_cash_execution,
    )

    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    result, _ = _finalize(tmp_path, storage, prepared, monkeypatch)
    first_strategy_id = _v1_paper_orders(storage)[0]["strategy_id"]

    # sanity: the committed strategy is exactly what the #110 C1/C2
    # guard structurally rejects from the cash/remote path
    try:
        reject_ab_rollout_cash_execution(storage, first_strategy_id)
    except ExecutionRejected:
        pass
    else:  # pragma: no cover — guard regression
        raise AssertionError("guard must reject an A/B paper strategy")

    rewritten = dict(RESEARCH_V2)
    rewritten["summary"] = "home favorite (revised catch-up rewrite)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(rewritten), encoding="utf-8"
    )
    result2, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    candidate = result2.plan.candidates[0]
    assert candidate.decision == "no_trade"
    assert candidate.recommended_strategy_id is None

    # the re-finalized plan markdown carries NO manual-execution
    # guidance: an operator can never be pointed at the orderless
    # new fingerprint strategy with --strategy/--approve (P1-1)
    plan_md = result2.plan_markdown.read_text(encoding="utf-8")
    assert "--strategy" not in plan_md, plan_md
    assert "--approve" not in plan_md, plan_md
    assert "Manual execution after operator approval" not in plan_md


# ---------------------------------------------------------------------------
# 6) P3-2 regression: a skip-journal write failure is fail-closed —
#    no_trade with a DISTINCT blocker reason (not a silent skip)
# ---------------------------------------------------------------------------


def test_skip_journal_write_failure_downgrades_to_no_trade(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize(tmp_path, storage, prepared, monkeypatch)

    rewritten = dict(RESEARCH_V2)
    rewritten["summary"] = "home favorite (revised catch-up rewrite)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(rewritten), encoding="utf-8"
    )

    real = storage.record_audit

    def flaky(kind, payload, created_at):
        if kind == "paper_order_idempotency_skip":
            raise RuntimeError("journal down")
        return real(kind, payload, created_at)

    monkeypatch.setattr(storage, "record_audit", flaky)
    result2, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    candidate = result2.plan.candidates[0]
    assert candidate.decision == "no_trade"
    assert candidate.recommended_strategy_id is None
    assert any(
        "skip journal write failed" in blocker
        for blocker in candidate.blockers
    ), candidate.blockers
    # still exactly ONE T-24 order — the duplicate never landed
    assert len(_v1_paper_orders(storage)) == 1


# ---------------------------------------------------------------------------
# 7) P2-1 regression: the skip journal itself restores the
#    duplicate-submission detection property — a fingerprint-drift
#    loop tripping the skip breaker 50 times/day fails closed
# ---------------------------------------------------------------------------


def test_idempotency_skip_circuit_breaker_thresholds():
    from trader.risk_v2 import check_idempotency_skip_circuit_breaker

    ok, reason = check_idempotency_skip_circuit_breaker(49)
    assert ok and reason is None
    ok, reason = check_idempotency_skip_circuit_breaker(50)
    assert not ok and "idempotency skip circuit breaker tripped" in reason


def test_skip_breaker_trips_on_runaway_drift_loop(tmp_path, monkeypatch):
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)
    _finalize(tmp_path, storage, prepared, monkeypatch)

    # pre-seed the journal with 50 skip events TODAY for the v1
    # baseline book: the fingerprint-drift loop signature
    conn = storage.conn
    for i in range(50):
        conn.execute(
            "INSERT INTO audit_events(created_at, kind, payload_json)"
            " VALUES (?, 'paper_order_idempotency_skip', ?)",
            (
                NOW.isoformat(),
                json.dumps({"book": "v1_1_1_paper_baseline"}),
            ),
        )
    conn.commit()

    rewritten = dict(RESEARCH_V2)
    rewritten["summary"] = "home favorite (revised catch-up rewrite)"
    (prepared.research_dir / "m001.json").write_text(
        json.dumps(rewritten), encoding="utf-8"
    )
    result2, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    candidate = result2.plan.candidates[0]
    assert candidate.decision == "no_trade"
    assert any(
        "idempotency skip circuit breaker" in blocker
        for blocker in candidate.blockers
    ), candidate.blockers
    # the trip itself is journaled as a durable diagnostic
    tripped = conn.execute(
        "SELECT COUNT(*) FROM audit_events"
        " WHERE kind = 'idempotency_skip_circuit_breaker'"
    ).fetchone()[0]
    assert tripped == 1
    # and the skip journal is NOT extended past the trip (still 50)
    assert len(_skip_events(storage)) == 50
    # still exactly ONE T-24 order
    assert len(_v1_paper_orders(storage)) == 1
