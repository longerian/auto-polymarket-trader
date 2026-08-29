"""R10 final review blocker regressions (PR #118).

Recovery-first idempotent retry of a deterministic paper commitment:

  the v1 (risk check -> 200/day breaker -> record) and v2 (breaker +
  evaluate_risk_v2 -> record) orderings BOTH re-ran the risk/count
  gates on a retry of an ALREADY-COMMITTED lineage — the retry saw
  its own committed max_loss / order count and counted itself AGAIN:
  near an amount cap the recovery was wrongly blocked, and a first
  write that landed as exactly the day's 200th paper order tripped
  the operational breaker before the idempotent write could heal it.

Required behavior (R10 final review):
  1) v1: 199 existing -> the 200th write lands -> crash before the
     plan -> retry COMPLETES and the book still has exactly 200
     orders; only the 201st DISTINCT decision is breaker-blocked.
  2) v2: the 200th canonical commitment lands -> crash before the
     Executed projection -> retry COMPLETES (projection backfilled);
     only the 201st DISTINCT decision is breaker-blocked.
  3) amount cap: the FIRST commitment is legal
     (existing + same proposed > cap at retry time); a same-lineage
     retry after a crash succeeds and the risk is counted ONCE; a
     DISTINCT lineage is what the cap actually blocks.

Content drift on a same-lineage retry still fails closed (verified
in paper_execution / storage conflict contracts, asserted here at
the v1 recovery boundary).
"""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal

import pytest

from test_issue110_r7_crashcloseout import (
    NOW,
    RESEARCH_V2,
    _config,
    _finalize,
    _initialized_storage,
    _market,
    _prepare_run,
)
from test_issue110_r9_closeout import _crash_point

RETRY_AT = NOW + timedelta(minutes=40)
SECOND_AT = NOW + timedelta(minutes=11)


def _seed_generation_orders(storage, *, generation: str, count: int) -> None:
    """Seed *count* canonical-looking paper orders in ONE generation's
    book (joined strategy, PAPER status, paper- remote ids, no
    max_loss so no economic budget is consumed)."""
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
        {"paper_trading": True, "generation": generation},
        sort_keys=True,
        separators=(",", ":"),
    )
    day_ts = NOW.date().isoformat() + "T00:00:00+00:00"
    for i in range(count):
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, status, remote_order_id,
                created_at, updated_at, payload_json
            ) VALUES (?, 'seed-s', 'PAPER', ?, ?, ?, ?)
            """,
            (
                f"seed-{generation}-{i}",
                f"paper-seed-{generation}-{i}",
                day_ts,
                day_ts,
                payload,
            ),
        )
    conn.commit()


def _book_counts(storage) -> tuple[int, int]:
    conn = storage.conn
    v1 = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') ="
        " 'v1_1_1_paper_baseline'"
    ).fetchone()[0]
    v2 = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE"
        " json_extract(payload_json, '$.generation') = 'edge_sized_v2'"
    ).fetchone()[0]
    return v1, v2


def _book_risk(storage, generation: str) -> Decimal:
    from trader.risk_v2 import daily_originated_risk

    return daily_originated_risk(
        storage, NOW.date(), generation=generation
    )


def _crash_after_first_v1_paper_order(monkeypatch):
    import trader.paper_execution as paper_execution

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
    return state


def _prepare_second_market_run(tmp_path, storage, *, prepare_now=NOW + timedelta(minutes=10)):
    """A DISTINCT decision lineage: a second run on market m2."""
    research = dict(RESEARCH_V2)
    research["market_id"] = "m2"
    return _prepare_run(
        tmp_path, storage, market=_market("m2"), research=research,
        prepare_now=prepare_now,
    )


# ---------------------------------------------------------------------------
# 1) v1: the 200th paper order lands, crash, retry completes at 200
# ---------------------------------------------------------------------------


def test_v1_200th_order_crash_retry_recovers_and_201st_is_blocked(
    tmp_path, monkeypatch
):
    storage = _initialized_storage(tmp_path / "trader.db")
    _seed_generation_orders(
        storage,
        generation="v1_1_1_paper_baseline",
        count=199,
    )
    prepared = _prepare_run(tmp_path, storage)

    # the 200th write lands, then a hard crash before the plan
    crash = _crash_after_first_v1_paper_order(monkeypatch)
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch)
    assert _book_counts(storage) == (200, 0)
    assert not (
        tmp_path / "runs" / prepared.run_id / "strategy-plan.json"
    ).is_file()

    # retry: recovery-first — the SAME lineage must NOT re-run the
    # 200/day breaker against itself; the run COMPLETES
    crash["armed"] = False
    result, ledgers_path = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    assert result.plan.candidates[0].decision == "recommend"
    assert (result.run_dir / "strategy-plan.json").is_file()
    v1_orders, v2_orders = _book_counts(storage)
    assert v1_orders == 200, "the retry must not add a 201st order"
    assert v2_orders == 1
    # exactly one fill for the recovered v1 order
    v1_fills = storage.conn.execute(
        """
        SELECT COUNT(*) FROM order_fills WHERE order_id IN (
            SELECT id FROM orders WHERE
            json_extract(payload_json, '$.ab_rollout') IS NOT NULL
        )
        """
    ).fetchone()[0]
    assert v1_fills == 1

    # the 201st DISTINCT decision IS breaker-blocked (fail closed)
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, at=SECOND_AT
    )
    decision2 = result2.plan.candidates[0]
    assert decision2.decision == "no_trade"
    assert any(
        "circuit breaker" in blocker for blocker in decision2.blockers
    ), list(decision2.blockers)
    assert _book_counts(storage) == (200, 2)
    assert storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events WHERE"
        " kind = 'order_circuit_breaker'"
    ).fetchone()[0] >= 1


# ---------------------------------------------------------------------------
# 2) v2: the 200th canonical commitment lands, crash before the
#    Executed projection, retry completes the projection
# ---------------------------------------------------------------------------


def test_v2_200th_commitment_crash_retry_recovers_and_201st_is_blocked(
    tmp_path, monkeypatch
):
    from trader.storage import Storage

    storage = _initialized_storage(tmp_path / "trader.db")
    _seed_generation_orders(
        storage,
        generation="edge_sized_v2",
        count=199,
    )
    prepared = _prepare_run(tmp_path, storage)

    # the 200th canonical v2 commitment lands, then a hard crash
    # BEFORE the Executed projection
    crash = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch)
    assert _book_counts(storage) == (1, 200)
    assert not (
        tmp_path / "runs" / prepared.run_id / "v2-decisions.json"
    ).is_file()

    # retry: recovery-first — the SAME lineage must NOT re-run the
    # breaker/risk gates against itself; the projection backfills
    crash["armed"] = False
    result, ledgers_path = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order", v2[0]
    v1_orders, v2_orders = _book_counts(storage)
    assert v2_orders == 200, "the retry must not add a 201st commitment"
    assert v1_orders == 1

    from trader.ledgers import LedgerStore

    executed = LedgerStore(ledgers_path).executed_records(market_id="m1")
    assert len(executed) == 1, "the crashed projection is backfilled once"

    # the 201st DISTINCT decision IS breaker-blocked (fail closed)
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, at=SECOND_AT
    )
    v2_second = json.loads(
        (result2.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_second[0]["status"] == "pipeline_error"
    assert "circuit breaker" in v2_second[0]["reason"]
    assert _book_counts(storage) == (2, 200)


# ---------------------------------------------------------------------------
# 3) amount cap: existing + same proposed > cap at retry time
# ---------------------------------------------------------------------------


def test_v1_amount_cap_same_lineage_retry_counts_risk_once(
    tmp_path, monkeypatch
):
    # caps sit exactly at the boundary: the FIRST 4.68 commitment is
    # legal, but after it lands, existing(4.68) + same proposed(4.68)
    # exceeds the cap — a gate re-run on retry would block recovery
    capped = _config(
        per_market_cap_usd="6",
        daily_originated_cap_usd="6",
    )
    storage = _initialized_storage(tmp_path / "trader.db")
    prepared = _prepare_run(tmp_path, storage)

    crash = _crash_after_first_v1_paper_order(monkeypatch)
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch, config=capped)
    assert _book_counts(storage) == (1, 0)

    # retry the SAME lineage: succeeds, risk counted ONCE
    crash["armed"] = False
    result, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT, config=capped
    )
    assert result.plan.candidates[0].decision == "recommend"
    assert _book_counts(storage) == (1, 1)
    from trader.strategy_versions import ImplementationGeneration

    assert _book_risk(
        storage, ImplementationGeneration.V1_PAPER_BASELINE.value
    ) == Decimal("4.68")

    # a DISTINCT lineage is what the cap actually blocks
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, config=capped,
        at=SECOND_AT,
    )
    decision2 = result2.plan.candidates[0]
    assert decision2.decision == "no_trade"
    assert any(
        "v1 paper risk book blocked" in blocker
        for blocker in decision2.blockers
    ), list(decision2.blockers)
    # the v1 book is unchanged: one order, risk counted ONCE (the
    # distinct lineage never landed)
    assert _book_counts(storage)[0] == 1
    assert _book_risk(
        storage, ImplementationGeneration.V1_PAPER_BASELINE.value
    ) == Decimal("4.68")


def test_v2_amount_cap_same_lineage_retry_counts_risk_once(
    tmp_path, monkeypatch
):
    from trader.storage import Storage

    storage = _initialized_storage(tmp_path / "trader.db")

    # learn the deterministic v2 max_loss with a probe run
    probe = tmp_path / "probe"
    probe_storage = _initialized_storage(probe / "trader.db")
    probe_prepared = _prepare_run(probe, probe_storage)
    probe_result, _ = _finalize(
        probe, probe_storage, probe_prepared, monkeypatch
    )
    v2_probe = json.loads(
        (probe_result.run_dir / "v2-decisions.json").read_text(
            encoding="utf-8"
        )
    )[0]
    max_loss = Decimal(v2_probe["max_loss"])
    assert max_loss > 0
    cap = max_loss * Decimal("1.5")  # M legal, M + M > cap
    capped = _config(daily_originated_cap_usd=str(cap))

    prepared = _prepare_run(tmp_path, storage)
    crash = _crash_point(
        monkeypatch,
        module_cls=Storage,
        name="record_v2_paper_commitment",
        when="after",
    )
    with pytest.raises(SystemExit):
        _finalize(tmp_path, storage, prepared, monkeypatch, config=capped)
    assert _book_counts(storage) == (1, 1)

    # retry the SAME lineage: succeeds, v2 risk counted ONCE
    crash["armed"] = False
    result, _ = _finalize(
        tmp_path, storage, prepared, monkeypatch, at=RETRY_AT, config=capped
    )
    v2 = json.loads(
        (result.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2[0]["status"] == "paper_order", v2[0]
    assert _book_counts(storage) == (1, 1)
    from trader.strategy_versions import ImplementationGeneration

    assert _book_risk(
        storage, ImplementationGeneration.EDGE_SIZED_V2.value
    ) == max_loss

    # a DISTINCT lineage is what the cap actually blocks
    prepared2 = _prepare_second_market_run(tmp_path, storage)
    result2, _ = _finalize(
        tmp_path, storage, prepared2, monkeypatch, config=capped,
        at=SECOND_AT,
    )
    v2_second = json.loads(
        (result2.run_dir / "v2-decisions.json").read_text(encoding="utf-8")
    )
    assert v2_second[0]["status"] == "risk_blocked", v2_second[0]
    assert any(
        "daily originated" in reason for reason in v2_second[0]["reasons"]
    ), v2_second[0]["reasons"]
    assert _book_risk(
        storage, ImplementationGeneration.EDGE_SIZED_V2.value
    ) == max_loss
