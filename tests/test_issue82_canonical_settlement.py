"""Issue #82 regression: canonical settlement + unified performance
projection.

Contracts (ChatGPT triage on issue #82):

- the raw ``strategy_results`` ledger stays one-row-per-strategy; only the
  canonical projection (trader/performance_query.py) collapses lineages;
- canonical final production decision: one row per market, live creation
  snapshot, T2 overrides T24, deterministic last-lineage tie-break;
- execution attribution (real confirmed fills / executed settlement) is
  never dropped by market dedup;
- is_baseline keeps benchmark semantics: benchmarks never become
  actual-decision rows; benchmark and production lineages rank
  separately so a newer benchmark cannot evict a production
  observation (P1-1);
- settlement materializes only the canonical write-set (per
  (phase, definition, mode) last lineage UNION fill attribution), never
  filtered by ``status != 'superseded'``.
"""

import csv
import json
import pytest
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from trader.cli import main as cli_main
from trader.config import StrategyDefinitionConfig
from trader.dashboard_read import DashboardReadStore
from trader.models import (
    Confidence,
    FootballMarket,
    MarketConsistency,
    MarketResolution,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyLifecycle,
    StrategyMode,
)
from trader.performance_query import (
    canonical_final_strategy_ids,
    canonical_phase_strategy_ids,
    canonical_result_rows,
    execution_attribution_strategy_ids,
    performance_summary,
)
from trader.reporting import write_report
from trader.strategy_versions import PAYLOAD_SCHEMA_VERSION
from trader.settlement import SettlementService
from trader.storage import Storage

NOW = datetime(2026, 8, 20, 18, tzinfo=UTC)
PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ResolutionPublic:
    def __init__(self, resolution):
        self.resolution = resolution

    def resolve_market(self, market_id, *, event_id, league):
        return self.resolution


def _candidate(market_id: str, *, covered=(Outcome.HOME, Outcome.AWAY),
               limit: str = "0.70") -> StrategyCandidate:
    return StrategyCandidate(
        market_id=market_id,
        mode=StrategyMode.CONSERVATIVE,
        covered_outcomes=tuple(covered),
        excluded_outcome=(
            Outcome.DRAW if Outcome.DRAW not in covered else Outcome.AWAY
        ),
        instrument_token_id="no-draw",
        side="BUY",
        limit_price=Decimal(limit),
        estimated_max_loss=Decimal("1.40"),
        rationale="issue82 fixture",
    )


def _seed_market(db: Storage, market_id: str) -> None:
    market = FootballMarket(
        market_id=market_id,
        event_id=f"event-{market_id}",
        question="Home vs Away",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW - timedelta(days=1),
        rules=(
            "90-minute regulation time including stoppage time; "
            "extra time and penalties do not count."
        ),
        rules_verified=True,
        quotes=(
            OutcomeQuote(outcome=Outcome.HOME, token_id="home"),
            OutcomeQuote(outcome=Outcome.DRAW, token_id="draw"),
            OutcomeQuote(outcome=Outcome.AWAY, token_id="away"),
        ),
    )
    db.save_market_snapshot(market, NOW - timedelta(days=2))


def _seed_lineage_strategy(
    db: Storage,
    *,
    market_id: str,
    strategy_id: str,
    phase: str,
    created_at: str,
    mode: str = "conservative",
    definition_lifecycle: str | None = "live",
    is_baseline: int = 0,
    status: str = "candidate",
) -> str:
    """Raw insert with full control over lineage ordering columns.

    ``payload_json`` must be a decodable ``StrategyCandidate`` (and
    ``payload_schema_version`` non-NULL): ``SettlementService.settle``
    decodes the payload to compute decision/execution results — an '{}'
    payload with a NULL schema version makes settlement unusable.
    """
    research_id = f"research-{strategy_id}"
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at, "
            "assessment_json) VALUES (?, ?, ?, ?, '{}')",
            (research_id, market_id, phase, created_at),
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, payload_schema_version,
                decision_phase, definition_lifecycle, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                strategy_id,
                research_id,
                market_id,
                mode,
                is_baseline,
                status,
                "2026-08-21T17:00:00Z",
                _candidate(market_id).model_dump_json(),
                PAYLOAD_SCHEMA_VERSION,
                phase,
                definition_lifecycle,
                created_at,
            ),
        )
    return strategy_id


def _settle_strategy(
    db: Storage,
    *,
    strategy_id: str,
    market_id: str,
    decision_hit: int,
    decision_return: str,
    execution_status: str = "not_executed",
    realized_pnl: str | None = None,
    executed_cost: str | None = None,
    resolved_at: str = "2026-08-20T10:00:00Z",
) -> None:
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, executed_cost, payload_json
            ) VALUES (?, ?, ?, 'away', ?, ?, ?, ?, ?, '{}')
            """,
            (
                strategy_id,
                market_id,
                resolved_at,
                decision_hit,
                decision_return,
                execution_status,
                realized_pnl,
                executed_cost,
            ),
        )


def _add_confirmed_fill(db: Storage, strategy_id: str, *, index: int = 0) -> None:
    order_id = db.reserve_submission(
        f"key-{strategy_id}-{index}",
        strategy_id,
        (NOW - timedelta(hours=6)).isoformat(),
    )
    db.update_order(
        order_id,
        status="matched",
        remote_order_id=f"remote-{strategy_id}-{index}",
        payload_json="{}",
        updated_at=NOW - timedelta(hours=5),
    )
    db.upsert_order_fill(
        order_id,
        {
            "remote_trade_id": f"trade-{strategy_id}-{index}",
            "status": "confirmed",
            "matched_at": (NOW - timedelta(hours=5)).isoformat(),
            "token_id": strategy_id,
            "side": "BUY",
            "price": Decimal("0.70"),
            "size": Decimal("2"),
            "liquidity_role": "maker",
            "fee_rate": Decimal("30"),
            "fee_amount": Decimal("0"),
            "raw": {"id": f"trade-{strategy_id}-{index}"},
        },
        NOW - timedelta(hours=5),
    )


def _resolution(market_id: str) -> MarketResolution:
    return MarketResolution(
        market_id=market_id,
        resolved_at=NOW,
        winning_outcome=Outcome.AWAY,
        source_payload={"id": f"event-{market_id}", "closed": True},
    )


# ---------------------------------------------------------------------------
# 1. three T24 fingerprint siblings -> one phase observation, one settlement
# ---------------------------------------------------------------------------


def test_t24_fingerprint_siblings_settle_to_single_phase_result(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-fp")

    for index, created_at in enumerate(
        (
            "2026-08-18T08:00:00Z",
            "2026-08-19T08:00:00Z",
            "2026-08-20T08:00:00Z",
        )
    ):
        research_id = f"research-fp-{index}"
        db.save_research(
            research_id,
            "T24",
            ResearchAssessment(
                market_id="m-fp",
                researched_at=datetime.fromisoformat(
                    created_at.replace("Z", "+00:00")
                ),
                ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
                confidence=Confidence.HIGH,
                market_consistency=MarketConsistency.ALIGNED,
                contrary_case="Away can win.",
                summary="issue82",
            ),
            datetime.fromisoformat(created_at.replace("Z", "+00:00")),
        )
        db.save_strategy(
            f"m-fp-t24-fp{index}",
            research_id,
            _candidate("m-fp", limit=f"0.7{index}"),
            NOW + timedelta(days=1),
        )

    summary = SettlementService(db, ResolutionPublic(_resolution("m-fp"))).settle(
        NOW
    )

    rows = db.conn.execute(
        "SELECT strategy_id FROM strategy_results"
    ).fetchall()
    assert summary.strategy_results == 1
    assert [row["strategy_id"] for row in rows] == ["m-fp-t24-fp2"]
    projection = performance_summary(db.conn)
    phase_group = projection["canonical"]["phase_observation_groups"][0]
    assert phase_group["sample_count"] == 1


# ---------------------------------------------------------------------------
# 2. T24 siblings + T2 -> phase keeps one of each, final takes T2
# ---------------------------------------------------------------------------


def test_t2_overrides_t24_in_final_and_settlement(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-t2")
    _seed_lineage_strategy(
        db,
        market_id="m-t2",
        strategy_id="t24-older",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
    )
    _seed_lineage_strategy(
        db,
        market_id="m-t2",
        strategy_id="t24-newer",
        phase="T24",
        created_at="2026-08-19T08:00:00Z",
    )
    _seed_lineage_strategy(
        db,
        market_id="m-t2",
        strategy_id="t2-final",
        phase="T2",
        created_at="2026-08-20T06:00:00Z",
    )

    assert set(canonical_phase_strategy_ids(db.conn)) == {
        "t24-newer",
        "t2-final",
    }
    assert canonical_final_strategy_ids(db.conn) == ("t2-final",)

    summary = SettlementService(db, ResolutionPublic(_resolution("m-t2"))).settle(
        NOW
    )
    settled = {
        row["strategy_id"]
        for row in db.conn.execute("SELECT strategy_id FROM strategy_results")
    }
    assert summary.strategy_results == 2
    assert settled == {"t24-newer", "t2-final"}


# ---------------------------------------------------------------------------
# 3. no-fingerprint T24 then fingerprint T24 -> final keeps the latter
# ---------------------------------------------------------------------------


def test_final_prefers_latest_fingerprint_sibling(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-fp2")
    _seed_lineage_strategy(
        db,
        market_id="m-fp2",
        strategy_id="t24-nofp",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
    )
    _seed_lineage_strategy(
        db,
        market_id="m-fp2",
        strategy_id="t24-fp12",
        phase="T24",
        created_at="2026-08-19T08:00:00Z",
    )

    assert canonical_final_strategy_ids(db.conn) == ("t24-fp12",)


# ---------------------------------------------------------------------------
# 4. live + shadow creation lineages -> phase keeps both, final only live
# ---------------------------------------------------------------------------


def test_live_and_shadow_lineages_split_phase_and_final(tmp_path):
    definitions = (
        StrategyDefinitionConfig(
            key="football_1x2_coverage",
            version="1.0.0",
            lifecycle=StrategyLifecycle.LIVE,
            payload_schema_version=1,
            parameters={"balanced_single_threshold": "0.60"},
        ),
        StrategyDefinitionConfig(
            key="football_1x2_coverage",
            version="1.1.0",
            lifecycle=StrategyLifecycle.SHADOW,
            payload_schema_version=1,
            parameters={"balanced_single_threshold": "0.65"},
        ),
    )
    db = Storage.open(tmp_path / "trader.db")
    db.initialize(definitions)
    definition_rows = {
        row["version"]: row
        for row in db.conn.execute(
            "SELECT id, version FROM strategy_definitions"
        )
    }
    _seed_market(db, "m-ls")
    live_id = _seed_lineage_strategy(
        db,
        market_id="m-ls",
        strategy_id="live-1-0-0",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
        definition_lifecycle="live",
    )
    shadow_id = _seed_lineage_strategy(
        db,
        market_id="m-ls",
        strategy_id="shadow-1-1-0",
        phase="T24",
        created_at="2026-08-19T08:00:00Z",
        definition_lifecycle="shadow",
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE strategies SET strategy_definition_id = ? WHERE id = ?",
            (definition_rows["1.0.0"]["id"], live_id),
        )
        conn.execute(
            "UPDATE strategies SET strategy_definition_id = ? WHERE id = ?",
            (definition_rows["1.1.0"]["id"], shadow_id),
        )

    assert set(canonical_phase_strategy_ids(db.conn)) == {live_id, shadow_id}
    assert canonical_final_strategy_ids(db.conn) == (live_id,)


# ---------------------------------------------------------------------------
# 5. superseded strategy with confirmed fill keeps execution attribution
# ---------------------------------------------------------------------------


def test_superseded_confirmed_fill_survives_market_dedup(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-exec")
    _seed_lineage_strategy(
        db,
        market_id="m-exec",
        strategy_id="exec-superseded",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
        status="superseded",
    )
    _seed_lineage_strategy(
        db,
        market_id="m-exec",
        strategy_id="exec-canonical",
        phase="T24",
        created_at="2026-08-19T08:00:00Z",
    )
    _add_confirmed_fill(db, "exec-superseded")

    assert canonical_final_strategy_ids(db.conn) == ("exec-canonical",)
    # Pre-settlement B3 guarantee at the id level: the superseded strategy
    # with a real confirmed fill is already marked for attribution.
    assert "exec-superseded" in execution_attribution_strategy_ids(db.conn)

    # Settlement still writes a result for the superseded strategy so the
    # confirmed fill is reconciled.
    summary = SettlementService(db, ResolutionPublic(_resolution("m-exec"))).settle(
        NOW
    )
    settled = {
        row["strategy_id"]: row
        for row in db.conn.execute("SELECT * FROM strategy_results")
    }
    assert summary.strategy_results == 2
    assert settled["exec-superseded"]["execution_status"] == "executed"
    assert settled["exec-superseded"]["realized_pnl"] == "0.60"

    # The cash projection projects the settled results ledger over the B3
    # id set — the superseded strategy keeps its cash attribution row.
    cash_rows = canonical_result_rows(db.conn, scope="cash")
    assert {row["strategy_id"] for row in cash_rows} == {
        "exec-canonical",
        "exec-superseded",
    }


# ---------------------------------------------------------------------------
# 6. one hundred fingerprint siblings still collapse to one canonical row
# ---------------------------------------------------------------------------


def test_hundred_fingerprint_siblings_collapse(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-many")
    for index in range(100):
        _seed_lineage_strategy(
            db,
            market_id="m-many",
            strategy_id=f"sib-{index:03d}",
            phase="T24",
            # strictly increasing in index (hour rolls at 60) so the
            # last sibling is genuinely the latest lineage.
            created_at=(
                f"2026-08-18T{6 + index // 60:02d}:{index % 60:02d}:00Z"
            ),
        )
        _settle_strategy(
            db,
            strategy_id=f"sib-{index:03d}",
            market_id="m-many",
            decision_hit=index % 2,
            decision_return="0.30" if index % 2 else "-0.70",
        )

    projection = performance_summary(db.conn)
    final = projection["canonical"]["final_production_decision"]
    assert final["sample_count"] == 1
    assert final["distinct_markets"] == 1
    assert projection["invariant"]["final_rows_equal_distinct_markets"] is True
    # sib-099 carries the latest created_at, so the deterministic
    # (created_at DESC, id DESC) ranking picks it.
    assert canonical_final_strategy_ids(db.conn) == ("sib-099",)


# ---------------------------------------------------------------------------
# 7. all-zero is_baseline rows still select canonically
# ---------------------------------------------------------------------------


def test_all_zero_is_baseline_selects_canonical_row(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-base")
    _seed_lineage_strategy(
        db,
        market_id="m-base",
        strategy_id="base-older",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
        is_baseline=0,
    )
    _seed_lineage_strategy(
        db,
        market_id="m-base",
        strategy_id="base-newer",
        phase="T24",
        created_at="2026-08-19T08:00:00Z",
        is_baseline=0,
    )
    _settle_strategy(
        db,
        strategy_id="base-newer",
        market_id="m-base",
        decision_hit=1,
        decision_return="0.30",
    )

    assert canonical_final_strategy_ids(db.conn) == ("base-newer",)
    rows = canonical_result_rows(db.conn, scope="final")
    assert [row["strategy_id"] for row in rows] == ["base-newer"]


# ---------------------------------------------------------------------------
# 8. reporting and dashboard agree on the same fixture
# ---------------------------------------------------------------------------


def _canonical_fixture(db: Storage) -> None:
    """Two markets:

    - m-a: superseded executed T24 + canonical T24 + overriding T2
    - m-b: single canonical T24 (not executed)
    """
    _seed_market(db, "m-a")
    _seed_market(db, "m-b")
    _seed_lineage_strategy(
        db, market_id="m-a", strategy_id="a-superseded",
        phase="T24", created_at="2026-08-18T08:00:00Z", status="superseded",
    )
    _seed_lineage_strategy(
        db, market_id="m-a", strategy_id="a-t24",
        phase="T24", created_at="2026-08-19T08:00:00Z",
    )
    _seed_lineage_strategy(
        db, market_id="m-a", strategy_id="a-t2",
        phase="T2", created_at="2026-08-20T06:00:00Z",
    )
    _seed_lineage_strategy(
        db, market_id="m-b", strategy_id="b-t24",
        phase="T24", created_at="2026-08-19T09:00:00Z",
    )
    _add_confirmed_fill(db, "a-superseded")
    _settle_strategy(
        db, strategy_id="a-superseded", market_id="m-a",
        decision_hit=0, decision_return="-0.70",
        execution_status="executed", realized_pnl="-1.40",
    )
    _settle_strategy(
        db, strategy_id="a-t24", market_id="m-a",
        decision_hit=1, decision_return="0.30",
    )
    _settle_strategy(
        db, strategy_id="a-t2", market_id="m-a",
        decision_hit=0, decision_return="-0.40",
    )
    _settle_strategy(
        db, strategy_id="b-t24", market_id="m-b",
        decision_hit=1, decision_return="0.30",
    )
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO account_snapshots("
            "captured_at, cash, position_value, equity, open_risk"
            ") VALUES ('2026-08-20T17:00:00Z', '50', '0', '50', '0')"
        )


@pytest.fixture()
def shared_fixture_db(tmp_path):
    db_path = tmp_path / "trader.db"
    db = Storage.open(db_path)
    db.initialize()
    _canonical_fixture(db)
    return db_path


def test_reporting_and_dashboard_agree_on_canonical_numbers(shared_fixture_db):
    storage = Storage.open(shared_fixture_db)
    paths = write_report(storage, shared_fixture_db.parent / "reports", 30, None, None)

    store = DashboardReadStore.open(shared_fixture_db)
    try:
        view = store.performance(NOW)
    finally:
        store.close()

    # Final production decisions: one per market (a-t2 and b-t24).
    assert paths.metrics.decision_evaluation.sample_count == 2
    assert paths.metrics.decision_evaluation.hit_count == 1
    assert paths.metrics.decision_evaluation.hit_rate == Decimal("0.5")
    assert paths.metrics.decision_evaluation.cumulative_return == Decimal("-0.10")

    # Actual cash keeps the superseded executed attribution.
    assert paths.metrics.actual.executed_count == 1
    assert paths.metrics.actual.realized_pnl == Decimal("-1.40")

    assert view.actual_executed_count == paths.metrics.actual.executed_count
    assert view.actual_realized_pnl.value == paths.metrics.actual.realized_pnl
    # Phase groups: a-t24, a-t2, b-t24 (a-superseded deduped from phase,
    # kept in cash) — dashboard groups carry the same totals.
    assert sum(group.sample_count for group in view.groups) == 3
    assert sum(
        group.decision_return for group in view.groups
    ) == paths.metrics.decision_evaluation.cumulative_return + Decimal("0.30")

    # Strategy-versions CSV aggregates the same phase projection; rows
    # without a registered definition stay out of the versioned ledger.
    with paths.strategy_versions_csv.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert rows == []


# ---------------------------------------------------------------------------
# 9. performance-summary CLI matches both projections; daily-review contract
# ---------------------------------------------------------------------------


class _SummaryApp:
    def __init__(self, conn):
        self.conn = conn

    def performance_summary(self):
        return performance_summary(self.conn)


def test_performance_summary_cli_matches_reporting(shared_fixture_db, capsys):
    storage = Storage.open(shared_fixture_db)
    paths = write_report(
        storage, shared_fixture_db.parent / "cli-reports", 30, None, None
    )

    exit_code = cli_main(
        ["performance-summary", "--json"], app=_SummaryApp(storage.conn)
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert exit_code == 0
    final = payload["canonical"]["final_production_decision"]
    assert final["sample_count"] == paths.metrics.decision_evaluation.sample_count
    assert final["hit_count"] == paths.metrics.decision_evaluation.hit_count
    assert Decimal(final["decision_cumulative_return"]) == (
        paths.metrics.decision_evaluation.cumulative_return
    )
    assert payload["canonical"]["actual_cash"]["executed_count"] == (
        paths.metrics.actual.executed_count
    )
    assert Decimal(payload["canonical"]["actual_cash"]["realized_pnl"]) == (
        paths.metrics.actual.realized_pnl
    )
    assert payload["invariant"]["final_rows_equal_distinct_markets"] is True


def test_daily_review_prompt_mandates_canonical_cli_not_raw_counts():
    prompt = (PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md").read_text(
        encoding="utf-8"
    )
    assert "performance-summary --json" in prompt
    assert "canonical performance query/CLI 是定量统计唯一入口" in prompt
    # The prompt must forbid raw ad-hoc COUNT over the raw ledger.
    assert "禁止对\n  strategy_results 写 raw ad-hoc `COUNT(*)`" in prompt
    assert "禁止 raw ad-hoc COUNT(strategy_results)" in prompt


# ---------------------------------------------------------------------------
# 10. paper-mode boundary detector (audit E)
# ---------------------------------------------------------------------------


def test_paper_settle_detector_covers_not_executed_upgrade_path(tmp_path):
    """scripts/paper_settle.py::find_unsettled_paper_orders only selects
    orders whose strategy has NO strategy_result. A PAPER order whose
    strategy already carries a not_executed result is not observed in
    the current snapshot of that selector (audit E) — stated as an
    observation of the current data, not a claim of permanent
    unreachability. Detector contract: count such rows (read-only);
    production audit result is recorded in the PR body."""
    import sqlite3

    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
    try:
        from paper_settle import find_unsettled_paper_orders
    finally:
        sys.path.remove(str(PROJECT_ROOT / "scripts"))

    db = Storage.open(tmp_path / "paper.db")
    db.initialize()
    _seed_market(db, "m-paper")
    _seed_lineage_strategy(
        db,
        market_id="m-paper",
        strategy_id="paper-strategy",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
    )
    order_id = db.reserve_submission(
        "paper-key", "paper-strategy", "2026-08-18T09:00:00Z"
    )
    db.update_order(
        order_id,
        status="PAPER",
        remote_order_id="paper-1",
        payload_json="{}",
        updated_at="2026-08-18T09:00:00Z",
    )
    db.save_market_resolution(_resolution("m-paper"))

    conn = sqlite3.connect(tmp_path / "paper.db")
    conn.row_factory = sqlite3.Row
    try:
        # Before any result: the order IS discoverable.
        assert len(find_unsettled_paper_orders(conn)) == 1

        # After a not_executed result lands (e.g. `trader.py settle`
        # materialized the canonical phase row), the PAPER order remains
        # eligible for historical repair selection (issue #92).
        _settle_strategy(
            db,
            strategy_id="paper-strategy",
            market_id="m-paper",
            decision_hit=0,
            decision_return="-0.70",
        )
        detector_count = conn.execute(
            "SELECT COUNT(*) FROM orders o "
            "JOIN strategy_results sr ON sr.strategy_id = o.strategy_id "
            "WHERE o.status = 'PAPER' "
            "AND sr.execution_status = 'not_executed'"
        ).fetchone()[0]
        assert detector_count == 1
        # Issue #92 (contract comment 5403118145): a PAPER order whose
        # strategy_result is stranded `not_executed` (e.g. `trader.py
        # settle` materialized the canonical phase row, or the sync
        # false-positive stranded it) IS eligible for the historical paper
        # settlement repair — the selector must keep observing it so the
        # canonical paper path can correct the row to `paper_settled`.
        assert len(find_unsettled_paper_orders(conn)) == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 12. selector invariants that mirror the production read-only audit
# ---------------------------------------------------------------------------


def test_final_projection_invariants_on_mixed_fixture(tmp_path):
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-a")
    _seed_market(db, "m-b")
    _seed_lineage_strategy(
        db, market_id="m-a", strategy_id="a-old",
        phase="T24", created_at="2026-08-18T08:00:00Z",
    )
    _seed_lineage_strategy(
        db, market_id="m-a", strategy_id="a-new",
        phase="T24", created_at="2026-08-19T08:00:00Z",
    )
    _seed_lineage_strategy(
        db, market_id="m-b", strategy_id="b-only",
        phase="T24", created_at="2026-08-19T09:00:00Z",
    )
    for strategy_id, hit, ret in (
        ("a-old", 1, "0.30"),
        ("a-new", 0, "-0.70"),
        ("b-only", 1, "0.30"),
    ):
        _settle_strategy(
            db,
            strategy_id=strategy_id,
            market_id="m-a" if strategy_id.startswith("a") else "m-b",
            decision_hit=hit,
            decision_return=ret,
        )

    final_rows = canonical_result_rows(db.conn, scope="final")
    final_ids = [row["strategy_id"] for row in final_rows]
    assert len(final_rows) == len({row["market_id"] for row in final_rows})
    assert final_ids == ["a-new", "b-only"]
    assert "a-old" not in final_ids


# ---------------------------------------------------------------------------
# 13. P1-1: a newer benchmark never evicts the production observation
# ---------------------------------------------------------------------------


def test_newer_baseline_does_not_evict_production_observation(tmp_path):
    """Selected (is_baseline=0) is the older lineage in its group; a
    newer benchmark (is_baseline=1) must not steal lineage rank=1 and
    erase the production observation from the phase/final projections."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-bench")
    _seed_lineage_strategy(
        db,
        market_id="m-bench",
        strategy_id="prod-older",
        phase="T24",
        created_at="2026-08-18T08:00:00Z",
        is_baseline=0,
    )
    _seed_lineage_strategy(
        db,
        market_id="m-bench",
        strategy_id="bench-newer",
        phase="T24",
        created_at="2026-08-19T08:00:00Z",
        is_baseline=1,
    )
    _settle_strategy(
        db, strategy_id="prod-older", market_id="m-bench",
        decision_hit=1, decision_return="0.30",
    )

    phase_rows = canonical_result_rows(db.conn, scope="phase")
    assert [row["strategy_id"] for row in phase_rows] == ["prod-older"]
    final_rows = canonical_result_rows(db.conn, scope="final")
    assert [row["strategy_id"] for row in final_rows] == ["prod-older"]
    assert canonical_final_strategy_ids(db.conn) == ("prod-older",)


@pytest.mark.parametrize(
    "bench_id, bench_created_at",
    [
        # benchmark newer than every production lineage
        ("bench", "2026-08-20T07:00:00Z"),
        # benchmark id lexicographically dominating the winner
        ("zzzz-bench", "2026-08-18T00:00:00Z"),
    ],
)
def test_benchmark_never_changes_selected_lineage_winner(
    tmp_path, bench_id, bench_created_at
):
    """The production winner is decided among production rows only:
    a benchmark's presence, timestamp or id cannot change it."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-bench2")
    _seed_lineage_strategy(
        db, market_id="m-bench2", strategy_id="prod-old",
        phase="T24", created_at="2026-08-18T08:00:00Z",
    )
    _seed_lineage_strategy(
        db, market_id="m-bench2", strategy_id="prod-new",
        phase="T24", created_at="2026-08-19T08:00:00Z",
    )
    _seed_lineage_strategy(
        db, market_id="m-bench2", strategy_id=bench_id,
        phase="T24", created_at=bench_created_at, is_baseline=1,
    )

    assert "prod-new" in canonical_phase_strategy_ids(db.conn)
    assert canonical_final_strategy_ids(db.conn) == ("prod-new",)


def test_settlement_keeps_last_lineage_of_production_and_baseline(tmp_path):
    """Settlement keeps the benchmark ledger: production and benchmark
    lineages each keep only their own last row."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-both")
    for strategy_id, created_at, is_baseline in (
        ("prod-old", "2026-08-18T08:00:00Z", 0),
        ("prod-new", "2026-08-19T08:00:00Z", 0),
        ("base-old", "2026-08-18T09:00:00Z", 1),
        ("base-new", "2026-08-19T09:00:00Z", 1),
    ):
        _seed_lineage_strategy(
            db, market_id="m-both", strategy_id=strategy_id,
            phase="T24", created_at=created_at, is_baseline=is_baseline,
        )

    summary = SettlementService(db, ResolutionPublic(_resolution("m-both"))).settle(
        NOW
    )
    settled = {
        row["strategy_id"]
        for row in db.conn.execute("SELECT strategy_id FROM strategy_results")
    }
    assert summary.strategy_results == 2
    assert settled == {"prod-new", "base-new"}


# ---------------------------------------------------------------------------
# 14. P1-2: fingerprint siblings do not inflate evidence/promotion counts
# ---------------------------------------------------------------------------

_SIBLING_DEFINITION = StrategyDefinitionConfig(
    key="football_1x2_bounded_loss",
    version="1.0.0",
    lifecycle=StrategyLifecycle.LIVE,
    payload_schema_version=1,
    parameters={"max_loss_fraction": "0.20"},
)


def _seed_thirty_fingerprint_siblings(db: Storage) -> None:
    db.initialize((_SIBLING_DEFINITION,))
    definition_id = db.conn.execute(
        "SELECT id FROM strategy_definitions WHERE version = '1.0.0'"
    ).fetchone()["id"]
    _seed_market(db, "m-sib")
    for index in range(30):
        strategy_id = f"sib-{index:02d}"
        _seed_lineage_strategy(
            db,
            market_id="m-sib",
            strategy_id=strategy_id,
            phase="T24",
            created_at=f"2026-08-18T{index // 60:02d}:{index % 60:02d}:00Z",
        )
        with db.transaction() as conn:
            conn.execute(
                "UPDATE strategies SET strategy_definition_id = ? WHERE id = ?",
                (definition_id, strategy_id),
            )
        _settle_strategy(
            db,
            strategy_id=strategy_id,
            market_id="m-sib",
            decision_hit=1 if index == 29 else 0,
            decision_return="0.30" if index == 29 else "-0.70",
        )


def test_fingerprint_siblings_do_not_inflate_promotion_sample_size(tmp_path):
    db_path = tmp_path / "trader.db"
    db = Storage.open(db_path)
    _seed_thirty_fingerprint_siblings(db)
    db.conn.close()

    from trader.promotion_gate import load_strategy_performance

    perf = load_strategy_performance(
        db_path, "football_1x2_bounded_loss", "1.0.0"
    )
    # 30 raw sibling rows collapse to 1 canonical phase observation.
    assert perf.samples == 1
    # The observation is the last lineage (sib-29, the only hit).
    assert perf.hit_rate == 1.0


def test_fingerprint_siblings_do_not_inflate_evolution_watermark(tmp_path):
    db_path = tmp_path / "trader.db"
    db = Storage.open(db_path)
    _seed_thirty_fingerprint_siblings(db)
    db.conn.close()

    from trader.config import load_config_from_text
    from trader.evolution_evidence import (
        _count_resolved_samples,
        _query_strategy_performance,
    )
    config = load_config_from_text(
        "[risk]\n"
        "[trading]\n"
        'active_strategy_key = "football_1x2_bounded_loss"\n'
        "[competitions]\n"
        'codes = ["epl"]\n'
        "[[strategies]]\n"
        'key = "football_1x2_bounded_loss"\n'
        'version = "1.0.0"\n'
        'lifecycle = "live"\n'
        "payload_schema_version = 1\n"
        'parameters = { max_loss_fraction = "0.20" }\n'
    )

    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        perf = _query_strategy_performance(
            conn, "football_1x2_bounded_loss", "1.0.0"
        )
        assert perf["samples"] == 1
        assert perf["hits"] == 1
        assert perf["league_breakdown"] == {"epl": 1}
    finally:
        conn.close()

    # Evidence watermark (30-sample threshold) sees 1, not 30.
    assert _count_resolved_samples(db_path, config) == 1


# ---------------------------------------------------------------------------
# 15. P1-4: final selector binds the production mode, not id luck
# ---------------------------------------------------------------------------


def test_final_selector_binds_production_mode(tmp_path):
    """Same market/phase, three modes sharing created_at: the final
    production decision is the conservative row even when the balanced
    row would win the ``strategy_id DESC`` coin flip."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _seed_market(db, "m-mode")
    for mode, strategy_id in (
        ("balanced", "zz-balanced"),
        ("aggressive", "mm-aggressive"),
        ("conservative", "mm-conservative"),
    ):
        _seed_lineage_strategy(
            db,
            market_id="m-mode",
            strategy_id=strategy_id,
            phase="T24",
            created_at="2026-08-19T08:00:00Z",
            mode=mode,
        )
        _settle_strategy(
            db,
            strategy_id=strategy_id,
            market_id="m-mode",
            decision_hit=1 if mode == "conservative" else 0,
            decision_return="0.30" if mode == "conservative" else "-0.70",
        )

    assert canonical_final_strategy_ids(db.conn) == ("mm-conservative",)
    final_rows = canonical_result_rows(db.conn, scope="final")
    assert [row["strategy_id"] for row in final_rows] == ["mm-conservative"]
    assert [int(row["decision_hit"]) for row in final_rows] == [1]
    # Explicit production-mode binding is honored symmetrically.
    assert canonical_final_strategy_ids(
        db.conn, production_mode="balanced"
    ) == ("zz-balanced",)


# ---------------------------------------------------------------------------
# 16. R2: decision evidence (phase) and cash evidence (cash) stay split —
#     a superseded sibling's real execution must survive phase dedup
# ---------------------------------------------------------------------------


def _seed_superseded_cash_fixture(db_path) -> None:
    """One market, one definition, two T24 lineages:

    - r2-older (superseded): real executed loss (-1.40 on 2.00 cost)
    - r2-newer (canonical): not_executed, the only decision observation
    """
    db = Storage.open(db_path)
    db.initialize((_SIBLING_DEFINITION,))
    definition_id = db.conn.execute(
        "SELECT id FROM strategy_definitions WHERE version = '1.0.0'"
    ).fetchone()["id"]
    _seed_market(db, "m-r2")
    for strategy_id, created_at, status in (
        ("r2-older", "2026-08-18T08:00:00Z", "superseded"),
        ("r2-newer", "2026-08-19T08:00:00Z", "candidate"),
    ):
        _seed_lineage_strategy(
            db,
            market_id="m-r2",
            strategy_id=strategy_id,
            phase="T24",
            created_at=created_at,
            status=status,
        )
        with db.transaction() as conn:
            conn.execute(
                "UPDATE strategies SET strategy_definition_id = ? WHERE id = ?",
                (definition_id, strategy_id),
            )
    _settle_strategy(
        db,
        strategy_id="r2-older",
        market_id="m-r2",
        decision_hit=0,
        decision_return="-0.70",
        execution_status="executed",
        realized_pnl="-1.40",
        executed_cost="2.00",
    )
    _settle_strategy(
        db,
        strategy_id="r2-newer",
        market_id="m-r2",
        decision_hit=1,
        decision_return="0.30",
    )
    db.conn.close()


def test_promotion_gate_keeps_superseded_real_loss_in_cash_metrics(tmp_path):
    db_path = tmp_path / "trader.db"
    _seed_superseded_cash_fixture(db_path)

    from trader.promotion_gate import load_strategy_performance

    perf = load_strategy_performance(
        db_path, "football_1x2_bounded_loss", "1.0.0"
    )
    # Decision evidence: exactly the newer canonical sibling's decision.
    assert perf.samples == 1
    assert perf.hit_rate == 1.0
    # Cash evidence: the superseded sibling's real executed loss survives.
    assert perf.executed_samples == 1
    assert perf.total_cost == 2.0
    assert perf.total_pnl == -1.4
    assert perf.max_drawdown == 1.4
    assert perf.roi == -0.7


def test_evolution_evidence_keeps_superseded_real_loss_in_cash_metrics(
    tmp_path,
):
    db_path = tmp_path / "trader.db"
    _seed_superseded_cash_fixture(db_path)

    from trader.evolution_evidence import _query_strategy_performance

    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        perf = _query_strategy_performance(
            conn, "football_1x2_bounded_loss", "1.0.0"
        )
    finally:
        conn.close()
    # Decision evidence: one phase observation, the newer sibling's hit.
    assert perf["samples"] == 1
    assert perf["hits"] == 1
    assert perf["hit_rate"] == 1.0
    assert perf["league_breakdown"] == {"epl": 1}
    # Cash evidence: the superseded sibling's real execution survives.
    assert perf["executed_samples"] == 1
    assert perf["total_pnl"] == -1.4
    assert perf["total_cost"] == 2.0
