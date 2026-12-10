"""#664 tests: the generic shadow-experiment dashboard display layer.

Covers the read layer (``trader/dashboard_shadow.py``), the
``/api/shadow/*`` endpoints, the lifecycle decision-point slot payload,
and the dashboard-asset design contracts the new frontend must keep.

The generality red line (#664): nothing here may assert a live_gate
literal for the SECOND experiment — the made-up arm writes isomorphic
rows under its own lineage prefix and must appear on the page with zero
registration.
"""

from __future__ import annotations

import http.client
import json
import threading
from decimal import Decimal
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trader.dashboard_server import create_dashboard_server
from trader.dashboard_shadow import ShadowDashboardStore
from trader.football import live_gate as lg
from trader.football.timeutil import to_utc
from trader.ledgers import SHADOW_CLOCK_EPOCH, LedgerStore
from trader.storage import Storage

NOW = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
KICKOFF = "2026-12-10T20:20:00+00:00"


# ---------------------------------------------------------------------------
# fixtures / seeding
# ---------------------------------------------------------------------------


def _trader_db(tmp_path: Path, market_id: str = "market-664") -> Path:
    """A minimal trader.db: one market, one T-2 strategy arm with its
    result row, one resolution (the join the comparison needs)."""
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            f"""
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (
                '{market_id}', 'event-664', 'test', 'Home664 vs Away664',
                '{KICKOFF}', '90-minute result', 1, 0, '{{}}'
            );
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES (
                'research-664', '{market_id}', 'T2',
                '2026-12-10T18:30:00Z', '{{}}'
            );
            INSERT INTO strategies(
                id, research_id, market_id, mode, status, valid_until,
                payload_json, decision_phase, created_at
            ) VALUES (
                'strategy-664-t2', 'research-664', '{market_id}',
                'live', 'candidate', '2026-12-10T22:00:00Z',
                '{{"covered_outcomes": ["home"]}}', 'T2',
                '2026-12-10T18:31:00Z'
            );
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                payload_json
            ) VALUES (
                'strategy-664-t2', '{market_id}', '2026-12-10T22:05:00Z',
                'away', 0, '-0.40', 'not_executed', '{{}}'
            );
            INSERT INTO market_resolutions(
                market_id, resolved_at, winning_outcome, source, payload_json
            ) VALUES (
                '{market_id}', '2026-12-10T22:05:00Z', 'away',
                'test', '{{}}'
            );
            """
        )
    storage.close()
    return path


def _record(
    store: LedgerStore,
    *,
    lineage_key: str,
    attempt: int,
    fixture_id: str,
    market_id: str,
    action: str,
    decided_at: str = "2026-12-11T19:45:00+00:00",
    confidence_delta: str = "-0.25",
    settled_outcome: str | None = None,
) -> None:
    """Write one shadow-decision row directly (works for ANY lineage
    prefix — this is the generality seam: a second experiment writes
    isomorphic rows and must need no registration)."""
    store.record_live_gate(
        lineage_key=lineage_key,
        attempt=attempt,
        fixture_id=fixture_id,
        market_id=market_id,
        competition_id="eng.1",
        kickoff_at=KICKOFF,
        decided_at=decided_at,
        baseline_at="2026-12-09T18:00:00+00:00",
        action=action,
        reason=f"test {action} bundle",
        data_gaps=("lineups_not_published",) if action == "downgrade" else (),
        triggered_conditions=(
            [{"condition_id": "c1", "severity": "downgrade",
              "evidence_key": "lineups", "detail": "fired"}]
            if action == "downgrade"
            else []
        ),
        confidence_delta=confidence_delta,
        executed_price_hint=None,
        delta={"fixture_id": fixture_id, "kickoff_at": KICKOFF,
               "t2_revision": {"strategy_id": "strategy-664-t2"}},
        decision_source=lg.RULE_ENGINE_SOURCE,
        schema_version=lg.LIVE_GATE_SCHEMA_VERSION,
    )
    if settled_outcome is not None:
        row = store.conn.execute(
            "SELECT id FROM live_gate_ledger WHERE lineage_key = ?",
            (lineage_key,),
        ).fetchone()
        store.settle_live_gate(
            live_gate_id=int(row["id"]), winning_outcome=settled_outcome
        )


@contextmanager
def _running(
    trader_db: Path, ledgers_db: Path | None
) -> Iterator[Any]:
    server = create_dashboard_server(
        trader_db, ledgers_db_path=ledgers_db
    )
    server.dashboard_clock = lambda: NOW
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _get(server: Any, path: str) -> tuple[int, dict[str, Any]]:
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1])
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, json.loads(response.read().decode("utf-8"))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# read layer + endpoint shape
# ---------------------------------------------------------------------------


def test_shadow_experiments_endpoint_reports_unavailable_without_ledgers(
    tmp_path: Path,
) -> None:
    trader_db = _trader_db(tmp_path)
    with _running(trader_db, None) as server:
        status, payload = _get(server, "/api/shadow/experiments")
        assert status == 200
        assert payload["available"] is False
        assert payload["experiments"] == []
        assert payload["decisions"] == []

        status, payload = _get(server, "/api/shadow/fixture/fx-664")
        assert status == 200
        assert payload["found"] is False
        assert payload["available"] is False


def test_shadow_experiments_endpoint_empty_thenWithData(tmp_path: Path) -> None:
    """有/无数据两态：an existing ledgers.db with zero rows serves the
    honest empty state (available, no experiments)."""
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    LedgerStore(ledgers).conn.close()  # schema only, zero rows
    with _running(trader_db, ledgers) as server:
        status, payload = _get(server, "/api/shadow/experiments")
        assert status == 200
        assert payload["available"] is True
        assert payload["experiments"] == []
        assert payload["decisions"] == []
        assert payload["total"] == 0


def test_shadow_experiments_endpoint_with_data(tmp_path: Path) -> None:
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    # attempt 1 downgrade, attempt 2 confirm (final call = confirm);
    # a second fixture stays unsettled (no comparison cohort entry)
    _record(
        store, lineage_key="live:fx-664:1", attempt=1, fixture_id="fx-664",
        market_id="market-664", action="downgrade",
        confidence_delta="-0.25",
    )
    _record(
        store, lineage_key="live:fx-664:2", attempt=2, fixture_id="fx-664",
        market_id="market-664", action="confirm", decided_at="2026-12-11T19:50:00+00:00",
        confidence_delta="0", settled_outcome="away",
    )
    store.conn.close()

    with _running(trader_db, ledgers) as server:
        status, payload = _get(server, "/api/shadow/experiments")
        assert status == 200
        assert payload["available"] is True
        assert len(payload["experiments"]) == 1
        block = payload["experiments"][0]
        assert block["decisions_total"] == 2
        assert block["fixtures_n"] == 1
        assert block["final_by_action"] == {
            "confirm": 1, "downgrade": 0, "abstain": 0,
        }
        assert block["progress"]["target"] == 30
        # final call (confirm, factor 1) on a T-2 miss (-0.40/share):
        # shadow = -0.40, incremental = 0
        assert block["progress"]["n"] == 1
        summary = block["comparison"]
        assert summary["compared_n"] == 1
        assert summary["on_t2_miss"]["n"] == 1
        assert summary["incremental_sum"] == "0.00"

        # recent decisions carry the generic contract shape
        decisions = payload["decisions"]
        assert len(decisions) == 2
        record = decisions[0]  # newest first
        for field in (
            "experiment_key", "arm", "decision_point", "fixture_id",
            "market_id", "kickoff_at", "decided_at", "attempt", "action",
            "reason", "data_gaps", "triggered_conditions", "source",
            "mode", "created_at",
        ):
            assert field in record, field
        assert record["attempt"] == 2
        assert record["mode"] == "shadow"
        assert record["comparison"]["t2_hit"] is False
        assert record["comparison"]["incremental_per_share"] == "0.00"


def test_shadow_fixture_endpoint_same_match_comparison(tmp_path: Path) -> None:
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(
        store, lineage_key="live:fx-664:1", attempt=1, fixture_id="fx-664",
        market_id="market-664", action="downgrade",
        settled_outcome="away",
    )
    store.conn.close()
    with _running(trader_db, ledgers) as server:
        status, payload = _get(server, "/api/shadow/fixture/fx-664")
        assert status == 200
        assert payload["found"] is True
        assert len(payload["decisions"]) == 1
        comparison = payload["decisions"][0]["comparison"]
        # downgrade -0.25 on a miss worth -0.40/share: shadow avoids 25%
        assert comparison["stake_factor"] == "0.75"
        assert Decimal(comparison["shadow_return_per_share"]) == Decimal("-0.30")
        assert Decimal(comparison["incremental_per_share"]) == Decimal("0.10")
        assert "market-664" in payload["t2"]

        status, payload = _get(server, "/api/shadow/fixture/fx-none")
        assert status == 200
        assert payload["found"] is False


def test_abstain_rows_never_enter_pnl_cohort(tmp_path: Path) -> None:
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(
        store, lineage_key="live:fx-abstain:1", attempt=1,
        fixture_id="fx-abstain", market_id="market-664",
        action="abstain", confidence_delta="-1", settled_outcome="away",
    )
    store.conn.close()
    with _running(trader_db, ledgers) as server:
        _, payload = _get(server, "/api/shadow/experiments")
        block = payload["experiments"][0]
        assert block["final_by_action"]["abstain"] == 1
        assert block["progress"]["n"] == 0
        assert block["comparison"] is None
        record = payload["decisions"][0]
        assert "stake_factor" not in record["comparison"]


def test_pre_epoch_final_rows_never_count_toward_progress(
    tmp_path: Path,
) -> None:
    """Shadow clock (#662, single source ``trader.ledgers``): a final
    call decided BEFORE the epoch stays in the display aggregates but
    is excluded from progress.n and the comparison cohort (the cron
    report's ``pre_epoch`` caliber). Test dates straddle the shared
    epoch so the semantics hold whatever its value drifts to."""
    epoch_at = to_utc(SHADOW_CLOCK_EPOCH)
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    # two economically identical comparable finals, one on each side
    _record(
        store, lineage_key="live:fx-old:1", attempt=1, fixture_id="fx-old",
        market_id="market-664", action="confirm", confidence_delta="0",
        decided_at=(epoch_at - timedelta(hours=5)).isoformat(),
        settled_outcome="away",
    )
    _record(
        store, lineage_key="live:fx-new:1", attempt=1, fixture_id="fx-new",
        market_id="market-664", action="confirm", confidence_delta="0",
        decided_at=(epoch_at + timedelta(hours=5)).isoformat(),
        settled_outcome="away",
    )
    store.conn.close()
    with _running(trader_db, ledgers) as server:
        _, payload = _get(server, "/api/shadow/experiments")
        block = payload["experiments"][0]
        # display aggregates see both fixtures…
        assert block["fixtures_n"] == 2
        assert block["final_by_action"]["confirm"] == 2
        # …the promotion cohort counts only the post-epoch one
        assert block["progress"]["n"] == 1
        assert block["comparison"]["compared_n"] == 1
        assert Decimal(block["comparison"]["incremental_sum"]) == Decimal(
            "0.00"
        )


def test_not_settled_rows_join_no_cohort() -> None:
    """not_settled guard (report caliber): when neither the ledger's
    settled_outcome nor the T-2 winning_outcome exists, no comparison
    object is produced at all. Unreachable through today's schema
    (strategy_results.winning_outcome is NOT NULL) — this pins the
    guard against future schema/join drift; settled by EITHER source
    the same row still compares."""
    store = object.__new__(ShadowDashboardStore)  # no DB needed
    record = {
        "market_id": "market-664",
        "action": "confirm",
        "confidence_delta": "0",
        "settled_outcome": None,
    }
    t2_rows = [
        {
            "strategy_id": "strategy-664-t2",
            "winning_outcome": None,
            "decision_hit": False,
            "return_per_share": "-0.40",
            "execution_status": "not_executed",
            "realized_pnl": None,
            "covered_outcome": "home",
        }
    ]
    assert store._comparison_for(record, t2_rows) is None
    # either settlement source alone restores the comparison
    record["settled_outcome"] = "away"
    entry = store._comparison_for(record, t2_rows)
    assert entry is not None
    assert entry["incremental_per_share"] == "0.00"
    record["settled_outcome"] = None
    t2_rows[0]["winning_outcome"] = "away"
    entry = store._comparison_for(record, t2_rows)
    assert entry is not None
    assert entry["settled_outcome"] == "away"


# ---------------------------------------------------------------------------
# generality: a second experiment needs zero registration
# ---------------------------------------------------------------------------

SECOND_KEY = "demo_arm_b"


def test_second_experiment_lineage_prefix_appears_automatically(
    tmp_path: Path,
) -> None:
    """The #664 generality contract: rows under a NEW lineage prefix (a
    hypothetical future shadow experiment) show up as their own
    experiment block + decision records with no code change."""
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(
        store, lineage_key="live:fx-664:1", attempt=1, fixture_id="fx-664",
        market_id="market-664", action="confirm", confidence_delta="0",
        settled_outcome="away",
    )
    _record(
        store, lineage_key=f"{SECOND_KEY}:fx-900:1", attempt=1,
        fixture_id="fx-900", market_id="market-664", action="downgrade",
        confidence_delta="-0.25", settled_outcome="away",
    )
    _record(
        store, lineage_key=f"{SECOND_KEY}:fx-901:1", attempt=1,
        fixture_id="fx-901", market_id="market-664", action="confirm",
        confidence_delta="0", settled_outcome="away",
    )
    store.conn.close()

    with _running(trader_db, ledgers) as server:
        status, payload = _get(server, "/api/shadow/experiments")
        assert status == 200
        keys = [b["experiment_key"] for b in payload["experiments"]]
        assert SECOND_KEY in keys
        second = next(
            b for b in payload["experiments"]
            if b["experiment_key"] == SECOND_KEY
        )
        # the second experiment is fully aggregated on its own
        assert second["decisions_total"] == 2
        assert second["fixtures_n"] == 2
        assert second["decision_point"] == SECOND_KEY
        assert second["arms"]["shadow"] == 2
        # cohort aggregation is per-experiment and isolated: the second
        # experiment's two comparable finals — and only its own — drive
        # its progress.n / compared_n (fx-900 downgrade -0.25 on the
        # -0.40/share miss -> +0.10; fx-901 confirm -> 0.00)
        assert second["progress"]["n"] == 2
        assert second["comparison"]["compared_n"] == 2
        assert second["comparison"]["on_t2_miss"]["n"] == 2
        assert Decimal(second["comparison"]["incremental_sum"]) == Decimal(
            "0.10"
        )
        first = next(
            b for b in payload["experiments"]
            if b["experiment_key"] == "livegate"
        )
        assert first["progress"]["n"] == 1
        assert first["comparison"]["compared_n"] == 1

        # experiment filter narrows to it
        _, filtered = _get(
            server, f"/api/shadow/experiments?experiment={SECOND_KEY}"
        )
        assert [b["experiment_key"] for b in filtered["experiments"]] == [
            SECOND_KEY
        ]
        assert filtered["total"] == 2

        # the fixture view exposes it per fixture too
        _, fixture = _get(server, "/api/shadow/fixture/fx-900")
        assert fixture["found"] is True
        assert fixture["decisions"][0]["experiment_key"] == SECOND_KEY
        assert fixture["decisions"][0]["decision_point"] == SECOND_KEY


def test_experiment_filter_accepts_raw_prefix_for_aliased_experiment(
    tmp_path: Path,
) -> None:
    """The _rows filter contract: experiment / decision_point accept
    EITHER the raw lineage prefix or the aliased canonical key. The
    raw prefix ``live`` must select the records aliased to ``livegate``
    (the aliased-form filter used to be the only one that worked)."""
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(
        store, lineage_key="live:fx-664:1", attempt=1, fixture_id="fx-664",
        market_id="market-664", action="confirm", confidence_delta="0",
        settled_outcome="away",
    )
    _record(
        store, lineage_key=f"{SECOND_KEY}:fx-900:1", attempt=1,
        fixture_id="fx-900", market_id="market-664", action="downgrade",
        confidence_delta="-0.25", settled_outcome="away",
    )
    store.conn.close()
    with _running(trader_db, ledgers) as server:
        # raw lineage-prefix form narrows to the aliased experiment
        _, raw = _get(server, "/api/shadow/experiments?experiment=live")
        assert [b["experiment_key"] for b in raw["experiments"]] == [
            "livegate"
        ]
        assert raw["total"] == 1
        # canonical aliased form narrows identically
        _, aliased = _get(
            server, "/api/shadow/experiments?experiment=livegate"
        )
        assert [b["experiment_key"] for b in aliased["experiments"]] == [
            "livegate"
        ]
        assert aliased["total"] == 1
        # the same either-form contract holds for decision_point
        _, by_point = _get(
            server, "/api/shadow/experiments?decision_point=live"
        )
        assert by_point["total"] == 1


# ---------------------------------------------------------------------------
# lifecycle decision-point slot (#664 deliverable 2)
# ---------------------------------------------------------------------------


def test_match_lifecycle_payload_carries_shadow_decisions(
    tmp_path: Path,
) -> None:
    trader_db = _trader_db(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    store = LedgerStore(ledgers)
    _record(
        store, lineage_key="live:fx-664:1", attempt=1, fixture_id="fx-664",
        market_id="market-664", action="downgrade",
    )
    _record(
        store, lineage_key=f"{SECOND_KEY}:fx-664:1", attempt=1,
        fixture_id="fx-664", market_id="market-664", action="confirm",
        confidence_delta="0",
    )
    store.conn.close()
    with _running(trader_db, ledgers) as server:
        status, payload = _get(server, "/api/match-lifecycle/market-664")
        assert status == 200
        decisions = payload["shadow_decisions"]
        points = sorted({d["decision_point"] for d in decisions})
        # both experiments' decision points ride the SAME generic field
        assert points == sorted({SECOND_KEY, "livegate"})


def test_match_lifecycle_without_shadow_store_is_empty_list(
    tmp_path: Path,
) -> None:
    trader_db = _trader_db(tmp_path)
    with _running(trader_db, None) as server:
        status, payload = _get(server, "/api/match-lifecycle/market-664")
        assert status == 200
        assert payload["shadow_decisions"] == []


def _lifecycle_js() -> str:
    from test_dashboard_assets import asset

    script = asset("app.js")
    return script[
        script.index("const LIFECYCLE_STAGES") : script.index(
            "function lifecycleFlow"
        )
    ]


def _run_lifecycle_js(expression: str) -> Any:
    import subprocess

    program = f"{_lifecycle_js()}\nconsole.log(JSON.stringify({expression}));"
    result = subprocess.run(
        ["node", "--input-type=module", "--eval", program],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return json.loads(result.stdout)


def test_lifecycle_stage_slot_sits_between_t2_and_decision() -> None:
    result = _run_lifecycle_js(
        "lifecycleStageList({}).map((s) => s.key)"
    )
    assert result.index("t2") < result.index("livegate") < result.index(
        "decision"
    )


def test_lifecycle_shadow_node_three_states_and_badges() -> None:
    result = _run_lifecycle_js(
        "(() => {"
        "const rows = (acts) => acts.map((a, i) => "
        "({ decision_point: 'livegate', attempt: i + 1, action: a, "
        "decided_at: '2026-12-10T19:50:00+00:00', "
        "reason: 'r' + (i + 1), source: 'rule-engine-v1', mode: 'shadow', "
        "data_gaps: i === 0 ? ['lineups_not_published'] : [] }));"
        "return {"
        "confirm: _shadowStageInfo(rows(['downgrade', 'confirm'])),"
        "downgrade: _shadowStageInfo(rows(['downgrade'])),"
        "abstain: _shadowStageInfo(rows(['abstain'])),"
        "empty: _shadowStageInfo([]),"
        "noData: _lifecycleStageState({ shadow_decisions: [] }, 'livegate'),"
        "}; })()"
    )
    # final attempt wins: attempt-2 confirm is a green done node
    assert result["confirm"]["state"] == "done"
    assert result["confirm"]["at"] == "2026-12-10T19:50:00+00:00"
    badges = [b["text"] for b in result["confirm"]["badges"]]
    assert "attempt 2" in badges
    assert "rule-engine-v1" in badges
    assert "shadow" in badges
    assert "2 次尝试" in badges
    # three-state colors: downgrade=review(orange), abstain=stop(red)
    assert result["downgrade"]["state"] == "review"
    assert any(
        b["text"].endswith("数据缺口") for b in result["downgrade"]["badges"]
    )
    assert result["abstain"]["state"] == "stop"
    assert result["empty"]["state"] == "none"
    assert result["noData"]["state"] == "none"
    assert "无临场决策记录" in result["noData"]["detail"]


def test_lifecycle_extra_decision_point_renders_its_own_node() -> None:
    """多时点数据驱动：a second decision_point in the data adds a node
    after the livegate slot and renders its own three-state — no
    live_gate literal anywhere near this."""
    point = "zzz_second_point"
    expression = (
        "(() => {"
        "const data = { shadow_decisions: ["
        "{ decision_point: 'livegate', attempt: 1, action: 'confirm', "
        "decided_at: 't1', reason: 'ok', source: 's', mode: 'shadow', "
        "data_gaps: [] },"
        "{ decision_point: '" + point + "', attempt: 1, action: 'downgrade', "
        "decided_at: 't2', reason: 'x', source: 's', mode: 'shadow', "
        "data_gaps: [] }"
        "] };"
        "return {"
        "keys: lifecycleStageList(data).map((s) => s.key),"
        "extra: _lifecycleStageState(data, '" + point + "'),"
        "livegate: _lifecycleStageState(data, 'livegate').state,"
        "}; })()"
    )
    result = _run_lifecycle_js(expression)
    keys = result["keys"]
    assert keys.count("t2") == 1
    assert keys.index("livegate") < keys.index(point) < keys.index(
        "decision"
    )
    assert result["extra"]["state"] == "review"
    assert result["livegate"] == "done"


# ---------------------------------------------------------------------------
# confirmation_conditions display + livegate linkage (#664 deliverable 4)
# ---------------------------------------------------------------------------


CONDITIONS = [
    {
        "condition_id": "cond-starter-out",
        "description": "主队核心前锋不在首发",
        "severity": "downgrade",
        "evidence_key": "lineups",
    },
    {
        "condition_id": "cond-keeper-out",
        "description": "主力门将伤缺",
        "severity": "abstain",
        "evidence_key": "injuries",
    },
]


def _seed_t24_finalize(trader_db: Path, market_id: str) -> None:
    """A t24_finalized stage attempt whose plan candidate carries the
    #658 confirmation conditions (the shape daily finalize persists)."""
    storage = Storage.open(trader_db)
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO workflow_runs(
                id, source, status, stage, daily_run_id, run_dir,
                pending_action, consecutive_failures, last_error,
                created_at, updated_at
            ) VALUES (
                'wf-664', 'interactive', 'waiting', 'awaiting_t2_window',
                'run-664', 'runs/run-664', 'none', 0, NULL,
                '2026-12-10T08:00:00Z', '2026-12-10T08:30:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO workflow_stage_attempts(
                workflow_id, stage, attempt, input_fingerprint, status,
                started_at, completed_at, output_json
            ) VALUES (
                'wf-664', 't24_finalized', 1, 'fp-664', 'completed',
                '2026-12-10T08:00:00Z', '2026-12-10T08:20:00Z', ?
            )
            """,
            (
                json.dumps(
                    {
                        "operation": "finalize_t24",
                        "plan": {
                            "candidates": [
                                {
                                    "market_id": market_id,
                                    "decision": "watch",
                                    "blockers": [],
                                    "confirmation_conditions": CONDITIONS,
                                }
                            ]
                        },
                    }
                ),
            ),
        )
    storage.close()


def test_lifecycle_payload_exposes_confirmation_conditions(
    tmp_path: Path,
) -> None:
    trader_db = _trader_db(tmp_path)
    _seed_t24_finalize(trader_db, "market-664")
    ledgers = tmp_path / "ledgers.db"
    LedgerStore(ledgers).conn.close()
    with _running(trader_db, ledgers) as server:
        status, payload = _get(server, "/api/match-lifecycle/market-664")
        assert status == 200
        assert payload["confirmation_conditions"] == CONDITIONS


def test_lifecycle_conditions_absent_by_default(tmp_path: Path) -> None:
    trader_db = _trader_db(tmp_path)
    with _running(trader_db, None) as server:
        _, payload = _get(server, "/api/match-lifecycle/market-664")
        assert payload["confirmation_conditions"] == []


def test_condition_verdict_linkage_pure_logic() -> None:
    expression = (
        "(() => {"
        "const cond = { condition_id: 'c1', severity: 'downgrade' };"
        "const fired = { action: 'downgrade', triggered_conditions: "
        "[{ condition_id: 'c1', severity: 'downgrade' }] };"
        "const abstainFired = { action: 'abstain', triggered_conditions: "
        "[{ condition_id: 'c1', severity: 'abstain' }] };"
        "const confirmed = { action: 'confirm', triggered_conditions: [] };"
        "const downgradedOther = { action: 'downgrade', "
        "triggered_conditions: [{ condition_id: 'other' }] };"
        "return {"
        "none: _conditionVerdict(cond, null),"
        "fired: _conditionVerdict(cond, fired),"
        "abstain: _conditionVerdict(cond, abstainFired),"
        "clear: _conditionVerdict(cond, confirmed),"
        "other: _conditionVerdict(cond, downgradedOther),"
        "t24Detail: _lifecycleStageState({ research: { T24: { researched_at: 't', confidence: 'medium' } }, confirmation_conditions: [1, 2] }, 't24'),"
        "}; })()"
    )
    result = _run_lifecycle_js(expression)
    assert result["none"] == {"label": "无临场判定", "state": "unknown"}
    assert result["fired"]["state"] == "review"
    assert "触发" in result["fired"]["label"]
    assert result["abstain"]["state"] == "stop"
    assert result["clear"] == {
        "label": "终决确认（未见违反）",
        "state": "completed",
    }
    assert result["other"]["state"] == "review"
    assert "2 项确认条件" in result["t24Detail"]["detail"]


# ---------------------------------------------------------------------------
# shadow experiments tab on the predictions page (#664 deliverable 3)
# ---------------------------------------------------------------------------


def test_predictions_page_fetches_and_renders_shadow_section() -> None:
    from test_dashboard_assets import asset

    script = asset("app.js")
    segment = script[
        script.index("function renderPredictions()") : script.index(
            "async function renderMatchLifecyclePage"
        )
    ]
    # the tab is an extension of the predictions page (parallel fetch,
    # shadow failure never breaks the main table)
    assert '"/api/shadow/experiments?limit=50"' in script
    assert "renderShadowExperiments(shadowData)" in script
    # empty / unavailable states are honest
    section = script[
        script.index("function renderShadowExperiments") : script.index(
            "function renderPredictions()"
        )
    ]
    assert "等待首个 shadow 决策" in section
    assert "shadow 实验数据暂时不可用" in section
    assert "shadow 实验对照" in section
    # per-experiment block: progress n/30 + incremental comparison copy
    block = script[
        script.index("function shadowExperimentBlock") : script.index(
            "function renderShadowExperiments"
        )
    ]
    assert "转正进度" in block
    assert "增量合计（每份）" in block
    assert "主臂命中场增量" in block
    assert "主臂失误场增量" in block
    assert '"/api/shadow/fixture/"' in script
    # read-only red line: no mutation verbs anywhere in the new section
    for forbidden in (
        'method: "POST"',
        'method: "PUT"',
        'method: "PATCH"',
        'method: "DELETE"',
    ):
        assert forbidden not in section
        assert forbidden not in block


# ---------------------------------------------------------------------------
# design-system contract for the #664 additions (#664 deliverable 5)
# ---------------------------------------------------------------------------


def test_i664_css_additions_use_design_tokens_only() -> None:
    """新增样式只走设计变量（--ready/--review/--stop），不引入新裸色、
    gradient、装饰阴影；字号只用现有阶。"""
    import re

    from test_dashboard_assets import asset, css_rule

    styles = asset("styles.css")
    marker = "/* #664 shadow 决策时点插槽三态"
    assert marker in styles, "#664 lifecycle CSS block is missing"
    added = styles[
        styles.index(marker) : styles.index("@keyframes lc-pulse")
    ]

    review_rule = css_rule(styles, ".lc-node.lc-review")
    stop_rule = css_rule(styles, ".lc-node.lc-stop")
    assert "var(--review)" in review_rule
    assert "var(--stop)" in stop_rule
    for rule in (review_rule, stop_rule):
        assert "#" not in rule, "raw hex color in the new state rule"
    for tone_rule in (
        css_rule(styles, '.lc-badge[data-tone="shadow"]'),
        css_rule(styles, '.lc-badge[data-tone="production"]'),
    ):
        assert "var(--" in tone_rule and "#" not in tone_rule

    badge_rule = css_rule(styles, ".lc-badge")
    assert "font-size: 11px" in badge_rule
    assert "linear-gradient" not in added
    assert "radial-gradient" not in added
    assert "box-shadow" not in added
    for size in re.findall(r"font-size:\s*(\d+)px", added):
        assert size in {"11", "12", "14", "20", "22", "28"}, size


def test_i664_frontend_keeps_no_external_dependencies() -> None:
    from test_dashboard_assets import asset

    combined = (
        asset("index.html") + asset("styles.css") + asset("app.js")
    )
    for forbidden in (
        "https://",
        "http://",
        "innerHTML",
        "outerHTML",
        "document.write",
    ):
        assert forbidden not in combined
