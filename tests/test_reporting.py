import csv
import json
from decimal import Decimal

from trader.config import StrategyDefinitionConfig
from trader.models import StrategyLifecycle
from trader.reporting import (
    CSV_FIELDS,
    STRATEGY_VERSION_FIELDS,
    TOKEN_RECONCILIATION_FIELDS,
    compute_drawdown,
    compute_metrics,
    compute_selection_uplift,
    sample_label,
    write_report,
)
from trader.storage import Storage


def test_max_drawdown_uses_equity_peak() -> None:
    curve = [Decimal("100"), Decimal("110"), Decimal("99"), Decimal("120")]
    assert compute_drawdown(curve) == Decimal("0.10")


def test_ai_selection_uplift_compares_same_mode_and_risk() -> None:
    selected = [{"pnl": Decimal("3")}, {"pnl": Decimal("-5")}]
    baseline = [{"pnl": Decimal("1")}, {"pnl": Decimal("-5")}, {"pnl": Decimal("-5")}]

    result = compute_selection_uplift(selected, baseline)

    assert result.selected_pnl == Decimal("-2")
    assert result.baseline_pnl == Decimal("-9")
    assert result.pnl_uplift == Decimal("7")


def test_sample_labels_are_conservative_until_observations_accumulate() -> None:
    assert sample_label(29) == "<30 observation only"
    assert sample_label(30) == "30-100 preliminary"
    assert sample_label(101) == ">100 parameter review allowed"


def test_report_files_and_empty_database(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()

    paths = write_report(storage, tmp_path / "reports", days=30, mode=None, league=None)

    assert paths.csv.read_text(encoding="utf-8").splitlines()[0] == ",".join(CSV_FIELDS)
    assert paths.strategy_versions_csv.read_text(
        encoding="utf-8"
    ).splitlines()[0] == ",".join(STRATEGY_VERSION_FIELDS)
    assert paths.token_reconciliation_csv.read_text(
        encoding="utf-8"
    ).splitlines()[0] == ",".join(TOKEN_RECONCILIATION_FIELDS)
    assert paths.equity_png.stat().st_size > 0
    assert paths.drawdown_png.stat().st_size > 0
    assert paths.metrics.total_pnl == Decimal("0")


def test_unrealized_pnl_uses_latest_midpoint_not_last_trade(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("2026-07-13T00:02:00Z", "95", "6", "101", "5"),
        )
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "m1",
                "event-1",
                "epl",
                "Home vs Away",
                "2026-07-13T20:00:00Z",
                "90-minute rules",
                1,
                1,
                "{}",
            ),
        )
        conn.execute(
            """
            INSERT INTO market_snapshots(market_id, captured_at, payload_json)
            VALUES (?, ?, ?)
            """,
            (
                "m1",
                "2026-07-13T00:00:00Z",
                json.dumps(
                    {
                        "quotes": [
                            {
                                "token_id": "yes-home",
                                "best_bid": "0.58",
                                "best_ask": "0.62",
                            }
                        ]
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO position_snapshots(captured_at, payload_json)
            VALUES (?, ?)
            """,
            (
                "2026-07-13T00:01:00Z",
                json.dumps(
                    {
                        "positions": [
                            {
                                "token_id": "yes-home",
                                "size": "10",
                                "avg_price": "0.40",
                                "last_trade_price": "0.90",
                            }
                        ]
                    }
                ),
            ),
        )

    paths = write_report(storage, tmp_path / "reports", days=30, mode=None, league=None)
    rows = paths.csv.read_text(encoding="utf-8").splitlines()

    assert rows[1].split(",")[5] == "2.00"


def test_unrealized_pnl_accepts_raw_data_api_position_fields(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        _insert_position_report_fixture(
            conn,
            [
                {
                    "asset": "yes-home",
                    "size": "10",
                    "avgPrice": "0.40",
                    "curPrice": "0.90",
                }
            ],
        )

    paths = write_report(storage, tmp_path / "reports", days=30, mode=None, league=None)
    rows = paths.csv.read_text(encoding="utf-8").splitlines()

    assert rows[1].split(",")[5] == "2.00"


def test_incomplete_position_does_not_break_report(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        _insert_position_report_fixture(
            conn,
            [
                {"size": "10", "avgPrice": "0.40"},
                {"asset": "yes-home", "size": "10"},
            ],
        )

    paths = write_report(storage, tmp_path / "reports", days=30, mode=None, league=None)
    rows = paths.csv.read_text(encoding="utf-8").splitlines()

    assert rows[1].split(",")[5] == "0.00"


def test_report_filters_days_mode_league_and_computes_benchmark_uplift(
    tmp_path,
) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        _insert_account(conn, "2026-07-01T00:00:00Z", "100")
        _insert_account(conn, "2026-07-13T23:00:00Z", "103")
        _insert_strategy_with_settlement(
            conn,
            market_id="selected-market",
            league="epl",
            strategy_id="selected",
            mode="balanced",
            is_baseline=0,
            pnl="3",
        )
        _insert_strategy_with_settlement(
            conn,
            market_id="baseline-market",
            league="epl",
            strategy_id="baseline",
            mode="balanced",
            is_baseline=1,
            pnl="1",
        )
        _insert_strategy_with_settlement(
            conn,
            market_id="other-mode",
            league="epl",
            strategy_id="other-mode",
            mode="aggressive",
            is_baseline=1,
            pnl="99",
        )
        _insert_strategy_with_settlement(
            conn,
            market_id="other-league",
            league="ucl",
            strategy_id="other-league",
            mode="balanced",
            is_baseline=1,
            pnl="88",
        )
        _insert_strategy_with_settlement(
            conn,
            market_id="old-selected",
            league="epl",
            strategy_id="old-selected",
            mode="balanced",
            is_baseline=0,
            pnl="100",
            resolved_at="2026-07-01T22:00:00Z",
        )

    paths = write_report(
        storage, tmp_path / "reports", days=1, mode="balanced", league="epl"
    )
    rows = paths.csv.read_text(encoding="utf-8").splitlines()

    assert len(rows) == 2
    assert rows[1].split(",")[0] == "2026-07-13"
    assert paths.metrics.uplift.selected_pnl == Decimal("3")
    assert paths.metrics.uplift.baseline_pnl == Decimal("1")
    assert paths.metrics.uplift.pnl_uplift == Decimal("2")
    assert rows[1].split(",")[4] == "3.00"
    assert paths.metrics.total_pnl == Decimal("3")


def test_compute_metrics_accepts_sqlite_rows(tmp_path) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        _insert_account(conn, "2026-07-12T00:00:00Z", "100")
        _insert_account(conn, "2026-07-13T00:00:00Z", "90")

    rows = storage.conn.execute(
        """
        SELECT equity, '0' AS realized_pnl
        FROM account_snapshots
        ORDER BY captured_at
        """
    ).fetchall()

    assert compute_metrics(rows).max_drawdown == Decimal("0.1")


def test_report_keeps_actual_pnl_separate_from_non_cash_decision_evaluation(
    tmp_path,
) -> None:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    with storage.transaction() as conn:
        _insert_account(conn, "2026-07-13T23:00:00Z", "102")
        _insert_strategy_result(
            conn,
            strategy_id="executed",
            execution_status="executed",
            decision_hit=1,
            decision_return="0.30",
            realized_pnl="2.00",
        )
        _insert_strategy_result(
            conn,
            strategy_id="fee-incomplete",
            execution_status="fee_incomplete",
            decision_hit=0,
            decision_return="-0.40",
            realized_pnl=None,
        )
        _insert_strategy_result(
            conn,
            strategy_id="not-executed",
            execution_status="not_executed",
            decision_hit=1,
            decision_return="0.80",
            realized_pnl=None,
        )

    paths = write_report(storage, tmp_path / "reports", 30, None, None)
    rows = paths.csv.read_text(encoding="utf-8").splitlines()

    assert paths.metrics.actual.realized_pnl == Decimal("2.00")
    assert paths.metrics.actual.executed_count == 1
    assert paths.metrics.actual.fee_incomplete_count == 1
    assert paths.metrics.decision_evaluation.sample_count == 3
    assert paths.metrics.decision_evaluation.hit_count == 2
    assert paths.metrics.decision_evaluation.hit_rate == Decimal(2) / Decimal(3)
    assert paths.metrics.decision_evaluation.cumulative_return == Decimal("0.70")
    assert "decision_label" in rows[0]
    assert rows[1].endswith("not cash P&L")


def test_report_groups_live_and_shadow_versions_without_mixing_ledgers(
    tmp_path,
) -> None:
    definitions = (
        _version_definition("1.0.0", StrategyLifecycle.LIVE, "0.60"),
        _version_definition("1.1.0", StrategyLifecycle.SHADOW, "0.65"),
    )
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize(definitions)
    _insert_versioned_report_fixture(storage)

    paths = write_report(storage, tmp_path / "reports", 30, None, None)

    with paths.strategy_versions_csv.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 2
    assert {
        (row["strategy_version"], row["creation_lifecycle"])
        for row in rows
    } == {("1.0.0", "live"), ("1.1.0", "shadow")}
    live = next(row for row in rows if row["strategy_version"] == "1.0.0")
    shadow = next(row for row in rows if row["strategy_version"] == "1.1.0")
    assert live["actual_executed_count"] == "1"
    assert live["actual_realized_pnl"] == "2.00"
    assert shadow["actual_executed_count"] == "0"
    assert shadow["actual_realized_pnl"] == "0.00"
    assert shadow["decision_sample_count"] == "1"
    assert shadow["decision_hit_rate"] == "1"
    assert shadow["decision_cumulative_return"] == "0.20"
    assert shadow["sample_label"] == "<30 observation only"


def test_report_strategy_version_filters_only_grouped_output(tmp_path) -> None:
    definitions = (
        _version_definition("1.0.0", StrategyLifecycle.LIVE, "0.60"),
        _version_definition("1.1.0", StrategyLifecycle.SHADOW, "0.65"),
    )
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize(definitions)
    _insert_versioned_report_fixture(storage)

    paths = write_report(
        storage,
        tmp_path / "reports",
        30,
        None,
        None,
        strategy_key="football_1x2_coverage",
        strategy_version="1.1.0",
    )

    with paths.strategy_versions_csv.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [row["strategy_version"] for row in rows] == ["1.1.0"]
    assert paths.metrics.actual.executed_count == 0
    assert paths.metrics.actual.realized_pnl == Decimal("0")
    assert paths.metrics.decision_evaluation.sample_count == 1
    assert paths.metrics.decision_evaluation.cumulative_return == Decimal("0.20")


def _insert_account(conn, captured_at: str, equity: str) -> None:
    conn.execute(
        """
        INSERT INTO account_snapshots(
            captured_at, cash, position_value, equity, open_risk
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (captured_at, equity, "0", equity, "0"),
    )


def _insert_position_report_fixture(conn, positions: list[dict[str, str]]) -> None:
    _insert_account(conn, "2026-07-13T00:02:00Z", "101")
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "m-position",
            "event-position",
            "epl",
            "Home vs Away",
            "2026-07-13T20:00:00Z",
            "90-minute rules",
            1,
            1,
            "{}",
        ),
    )
    conn.execute(
        """
        INSERT INTO market_snapshots(market_id, captured_at, payload_json)
        VALUES (?, ?, ?)
        """,
        (
            "m-position",
            "2026-07-13T00:00:00Z",
            json.dumps(
                {
                    "quotes": [
                        {
                            "token_id": "yes-home",
                            "best_bid": "0.58",
                            "best_ask": "0.62",
                        }
                    ]
                }
            ),
        ),
    )
    conn.execute(
        """
        INSERT INTO position_snapshots(captured_at, payload_json)
        VALUES (?, ?)
        """,
        (
            "2026-07-13T00:01:00Z",
            json.dumps({"positions": positions}),
        ),
    )


def _version_definition(
    version: str,
    lifecycle: StrategyLifecycle,
    threshold: str,
) -> StrategyDefinitionConfig:
    return StrategyDefinitionConfig(
        key="football_1x2_coverage",
        version=version,
        lifecycle=lifecycle,
        payload_schema_version=1,
        parameters={"balanced_single_threshold": threshold},
    )


def _insert_versioned_report_fixture(storage: Storage) -> None:
    definitions = {
        row["version"]: row
        for row in storage.conn.execute(
            "SELECT id, version, lifecycle FROM strategy_definitions"
        ).fetchall()
    }
    with storage.transaction() as conn:
        _insert_account(conn, "2026-07-13T23:00:00Z", "102")
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (
                'version-market', 'version-event', 'epl', 'Home vs Away',
                '2026-07-13T20:00:00Z', '90-minute rules', 1, 1, '{}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES (
                'version-research', 'version-market', 'T24',
                '2026-07-12T00:00:00Z', '{}'
            )
            """
        )
        for version, lifecycle, status, decision_return, realized_pnl in (
            ("1.0.0", "live", "executed", "0.30", "2.00"),
            ("1.1.0", "shadow", "not_executed", "0.20", None),
        ):
            strategy_id = f"version-{version}"
            definition = definitions[version]
            conn.execute(
                """
                INSERT INTO strategies(
                    id, research_id, market_id, mode, is_baseline, status,
                    valid_until, payload_json, strategy_definition_id,
                    decision_phase, payload_schema_version,
                    definition_lifecycle, parameters_json, code_revision,
                    created_at
                ) VALUES (
                    ?, 'version-research', 'version-market', 'conservative', 0,
                    'settled', '2026-07-13T18:00:00Z', '{}', ?, 'T24', 1,
                    ?, ?, 'test-revision', '2026-07-12T00:00:00Z'
                )
                """,
                (
                    strategy_id,
                    definition["id"],
                    lifecycle,
                    json.dumps(
                        {
                            "balanced_single_threshold": (
                                "0.60" if version == "1.0.0" else "0.65"
                            )
                        },
                        separators=(",", ":"),
                    ),
                ),
            )
            conn.execute(
                """
                INSERT INTO strategy_results(
                    strategy_id, market_id, resolved_at, winning_outcome,
                    decision_hit, decision_return_per_share, execution_status,
                    executed_shares, executed_cost, fee_amount, payout,
                    realized_pnl, payload_json
                ) VALUES (
                    ?, 'version-market', '2026-07-13T22:00:00Z', 'home', 1,
                    ?, ?, NULL, NULL, NULL, NULL, ?, '{}'
                )
                """,
                (strategy_id, decision_return, status, realized_pnl),
            )
def _insert_strategy_with_settlement(
    conn,
    *,
    market_id: str,
    league: str,
    strategy_id: str,
    mode: str,
    is_baseline: int,
    pnl: str,
    resolved_at: str = "2026-07-13T22:00:00Z",
) -> None:
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            market_id,
            f"event-{market_id}",
            league,
            "Home vs Away",
            "2026-07-13T20:00:00Z",
            "90-minute rules",
            1,
            1,
            "{}",
        ),
    )
    conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (f"research-{strategy_id}", market_id, "T24", "2026-07-12T00:00:00Z", "{}"),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            strategy_id,
            f"research-{strategy_id}",
            market_id,
            mode,
            is_baseline,
            "settled",
            "2026-07-13T18:00:00Z",
            "{}",
        ),
    )
    conn.execute(
        """
        INSERT INTO settlements(
            market_id, resolved_at, winning_outcome, realized_pnl, payload_json
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (market_id, resolved_at, "home", pnl, "{}"),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES (?, ?, ?, 'home', 1, ?, 'executed', '1', '0', '0', '1', ?, ?)
        """,
        (
            strategy_id,
            market_id,
            resolved_at,
            pnl,
            pnl,
            json.dumps({"not_cash_pnl": True}),
        ),
    )


def _insert_strategy_result(
    conn,
    *,
    strategy_id: str,
    execution_status: str,
    decision_hit: int,
    decision_return: str,
    realized_pnl: str | None,
) -> None:
    market_id = f"market-{strategy_id}"
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            market_id, f"event-{strategy_id}", "epl", "Home vs Away",
            "2026-07-13T20:00:00Z", "90-minute rules", 1, 1, "{}",
        ),
    )
    conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES (?, ?, 'T24', ?, '{}')
        """,
        (f"research-{strategy_id}", market_id, "2026-07-12T00:00:00Z"),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json
        ) VALUES (?, ?, ?, 'conservative', 0, 'settled', ?, '{}')
        """,
        # Issue #82: 'conservative' is PRODUCTION_MODE — the canonical
        # final/cash scopes bind decision evaluation to the production
        # mode, so a 'balanced' fixture row would vanish from the
        # projection.
        (
            strategy_id, f"research-{strategy_id}", market_id,
            "2026-07-13T18:00:00Z",
        ),
    )
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES (?, ?, ?, 'home', ?, ?, ?, NULL, NULL, NULL, NULL, ?, ?)
        """,
        (
            strategy_id, market_id, "2026-07-13T22:00:00Z", decision_hit,
            decision_return, execution_status, realized_pnl,
            json.dumps({"not_cash_pnl": True}),
        ),
    )
