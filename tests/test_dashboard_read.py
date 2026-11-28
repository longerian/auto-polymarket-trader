import json
import sqlite3
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from trader.dashboard_models import Freshness, MoneyMetric
from trader.dashboard_read import DashboardReadStore
from trader.models import OrderDraft
from trader.storage import Storage

NOW = datetime(2026, 7, 19, 8, 0, tzinfo=UTC)


def _seeded_operations_database(tmp_path):
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES ('2026-07-19T07:58:00Z', '56.00', '24.93', '80.93', '3.70')
            """
        )
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (
                'm-final', 'e-final', 'fifwc', 'France vs Spain',
                '2026-07-20T19:00:00Z', '90-minute result', 1, 0, '{}'
            )
            """
        )
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES
                (
                    'm-unverified', 'e-unverified', 'fifwc',
                    'Unverified vs Earlier', '2026-07-20T17:00:00Z',
                    'winner of match', 0, 0, '{}'
                ),
                (
                    'm-wrong-neg-risk', 'e-wrong-neg-risk', 'fifwc',
                    'Wrong flag vs Earlier', '2026-07-20T18:00:00Z',
                    '90-minute result', 1, 1, '{}'
                ),
                (
                    'm-later', 'e-later', 'fifwc', 'Later Home vs Later Away',
                    '2026-07-20T21:00:00Z', '90-minute result', 1, 0, '{}'
                );
            """
        )
        conn.execute(
            """
            INSERT INTO workflow_runs(
                id, source, status, stage, daily_run_id, run_dir,
                pending_action, consecutive_failures, last_error,
                created_at, updated_at
            ) VALUES (
                'wf-1', 'interactive', 'waiting', 'awaiting_trade_approval',
                'run-1', 'runs/run-1', 'approve the current strategy', 0, NULL,
                '2026-07-19T07:00:00Z', '2026-07-19T07:59:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO workflow_runs(
                id, source, status, stage, daily_run_id, run_dir,
                pending_action, consecutive_failures, last_error,
                created_at, updated_at
            ) VALUES (
                'wf-older', 'automation', 'waiting', 'awaiting_t24_research',
                'run-older', 'runs/run-older', 'research_t24', 0, NULL,
                '2026-07-19T06:00:00Z', '2026-07-19T06:30:00Z'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO diagnostics(
                code, severity, scope_type, scope_id, status,
                approval_required, evidence_json, recommendation,
                first_seen_at, last_seen_at, occurrence_count, resolved_at
            ) VALUES (
                'remote_order_detail_unavailable', 'blocker', 'order', '1',
                'open', 1, '{"remote_order_id":"order-1"}',
                'Return to Codex conversation', '2026-07-19T07:30:00Z',
                '2026-07-19T07:59:00Z', 2, NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO automation_runs(
                id, kind, workflow_id, scope_key, scheduled_for,
                started_at, completed_at, status, finding_json
            ) VALUES (
                'auto-1', 'base', 'wf-1', 'slot-1', '2026-07-19T12:00:00Z',
                NULL, NULL, 'scheduled', '{}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO automation_runs(
                id, kind, workflow_id, scope_key, scheduled_for,
                started_at, completed_at, status, finding_json
            ) VALUES (
                'auto-t2-1', 't2', 'wf-1', 'm-final',
                '2026-07-19T07:00:00Z', '2026-07-19T07:00:00Z',
                '2026-07-19T07:02:00Z', 'completed', '{"result":"ready"}'
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO workflow_stage_attempts(
                workflow_id, stage, attempt, input_fingerprint, status,
                started_at, completed_at, output_json, error
            ) VALUES ('wf-1', ?, 1, ?, 'completed', ?, ?, ?, NULL)
            """,
            (
                (
                    "syncing",
                    "sync-fingerprint",
                    "2026-07-19T07:50:00Z",
                    "2026-07-19T07:52:00Z",
                    json.dumps(
                        {
                            "operation": "sync",
                            "sync": {
                                "open_orders": 1,
                                "trades": 1,
                                "positions": 1,
                                "incomplete_orders": 1,
                                "attribution_errors": 0,
                            },
                        }
                    ),
                ),
                (
                    "health_checked",
                    "health-fingerprint",
                    "2026-07-19T07:52:00Z",
                    "2026-07-19T07:54:00Z",
                    json.dumps(
                        {
                            "operation": "health",
                            "ready": True,
                            "geo_blocked": False,
                            "geo_country": "HK",
                            "geo_region": "",
                            "account_config_matches": True,
                            "open_orders": 1,
                            "positions": 1,
                        }
                    ),
                ),
            ),
        )
        conn.executescript(
            """
            INSERT INTO market_snapshots(market_id, captured_at, payload_json)
            VALUES ('m-final', '2026-07-19T07:57:00Z', '{}');
            INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
            VALUES ('r-final', 'm-final', 'T2', '2026-07-19T07:55:00Z', '{}');
            """
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, status, valid_until,
                payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "s-final-conservative",
                "r-final",
                "m-final",
                "conservative",
                "candidate",
                "2026-07-20T17:00:00Z",
                json.dumps(
                    {
                        "covered_outcomes": ["home", "draw"],
                        "limit_price": "0.74",
                        "current_ask": "0.735",
                        "maximum_cost": "0.704643",
                        "estimated_max_loss": "0.704643",
                    }
                ),
                "2026-07-19T07:56:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO audit_events(created_at, kind, payload_json)
            VALUES (?, 'strategy_preflight_observed', ?)
            """,
            (
                "2026-07-19T07:58:00Z",
                json.dumps(
                    {
                        "strategy_id": "s-final-conservative",
                        "ready": True,
                        "active_strategy": True,
                        "mode": "conservative",
                        "covered_outcomes": ["home", "draw"],
                        "limit_price": "0.74",
                        "current_ask": "0.735",
                        "target_size": "0.95",
                        "principal": "0.698250",
                        "worst_case_fee": "0.006393",
                        "maximum_cost": "0.704643",
                        "max_loss": "0.704643",
                        "profit_if_hit": "0.245357",
                        "max_loss_fraction": "0.20",
                        "blockers": [],
                        "remote_writes_allowed": False,
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO audit_events(created_at, kind, payload_json)
            VALUES (?, 'strategy_preflight_observed', ?)
            """,
            (
                "2026-07-19T07:59:00Z",
                json.dumps(
                    {
                        "strategy_id": "s-final-conservative",
                        "ready": True,
                        "active_strategy": True,
                        "maximum_cost": "999",
                        "remote_writes_allowed": True,
                    }
                ),
            ),
        )
        conn.execute(
            """
            INSERT INTO orders(
                idempotency_key, strategy_id, remote_order_id, status,
                created_at, updated_at, payload_json
            ) VALUES (
                'order-key-1', 's-final-conservative', 'order-1',
                'unknown_remote', '2026-07-19T07:40:00Z',
                '2026-07-19T07:59:00Z',
                '{"status":"ORDER_STATUS_LIVE","size_matched":"2"}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO order_fills(
                remote_trade_id, order_id, status, matched_at, token_id,
                side, price, size, liquidity_role, fee_rate, fee_amount,
                updated_at, payload_json
            ) VALUES (
                'trade-1', 1, 'confirmed', '2026-07-19T07:45:00Z',
                'token-1', 'BUY', '0.74', '2', 'taker', '0', '0',
                '2026-07-19T07:46:00Z', '{}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO execution_approvals(
                workflow_id, strategy_id, fingerprint, phrase, status,
                approved_at, invalidated_at, invalidation_reason, order_id
            ) VALUES (
                'wf-1', 's-final-conservative', 'fp-1',
                'approve the current strategy', 'consumed',
                '2026-07-19T07:39:00Z', NULL, NULL, 1
            )
            """
        )
        conn.execute(
            """
            INSERT INTO diagnostic_events(
                diagnostic_id, occurred_at, event_type, prior_state_json,
                evidence_json, new_state_json
            ) VALUES (
                (SELECT id FROM diagnostics
                 WHERE code = 'remote_order_detail_unavailable'),
                '2026-07-19T07:59:00Z', 'opened', NULL,
                '{"remote_order_id":"order-1","api_secret":"must-redact"}',
                '{"status":"open"}'
            )
            """
        )
    storage.close()
    return path


@pytest.fixture
def dashboard_store(tmp_path):
    store = DashboardReadStore.open(_seeded_operations_database(tmp_path))
    try:
        yield store
    finally:
        store.close()


def test_dashboard_connection_is_read_only_and_does_not_migrate(tmp_path):
    db_path = _seeded_operations_database(tmp_path)
    before = db_path.stat().st_mtime_ns

    store = DashboardReadStore.open(db_path)
    try:
        assert store.conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
            store.conn.execute(
                "INSERT INTO audit_events(kind, payload_json) VALUES ('x','{}')"
            )
        assert db_path.stat().st_mtime_ns == before
    finally:
        store.close()


def test_dashboard_open_requires_an_existing_database(tmp_path):
    with pytest.raises(FileNotFoundError):
        DashboardReadStore.open(tmp_path / "missing.db")


def test_overview_preserves_decimal_strings_and_utc_timestamps(dashboard_store):
    view = dashboard_store.overview(NOW)
    payload = view.model_dump(mode="json")

    assert payload["account"]["equity"]["value"] == "80.93"
    assert payload["account"]["equity"]["as_of"].endswith("Z")
    assert payload["account"]["equity"]["freshness"] == "fresh"
    assert payload["upcoming_matches"][0]["kickoff_at"].endswith("Z")
    assert payload["workflows"][0]["freshness"] == "fresh"
    assert payload["next_automation_at"] == "2026-07-19T12:00:00Z"


def test_overview_prioritizes_approval_and_blocker_alerts(dashboard_store):
    view = dashboard_store.overview(NOW)

    assert [item.severity for item in view.alerts][:2] == ["critical", "blocker"]
    assert view.workflows[0].next_action == "批准当前策略"
    assert view.upcoming_matches[0].kickoff_at.tzinfo is UTC


def test_overview_keeps_all_three_strategy_modes_visible(dashboard_store):
    match = dashboard_store.overview(NOW).upcoming_matches[0]

    assert [row.mode for row in match.strategies] == [
        "conservative",
        "balanced",
        "aggressive",
    ]
    missing = {row.mode: row for row in match.strategies}
    assert missing["balanced"].status == "unavailable"
    assert missing["balanced"].current_ask is None
    assert missing["aggressive"].maximum_cost is None
    assert missing["conservative"].current_ask == Decimal("0.735")


def test_overview_filters_to_canonical_eligible_markets_before_ordering(
    dashboard_store,
):
    view = dashboard_store.overview(NOW)

    assert [match.market_id for match in view.upcoming_matches] == [
        "m-final",
        "m-later",
    ]
    assert [workflow.id for workflow in view.workflows] == ["wf-1", "wf-older"]


def test_strategy_preflight_snapshot_replaces_candidate_unit_cost_with_position_risk(
    dashboard_store,
):
    strategy = dashboard_store.overview(NOW).upcoming_matches[0].strategies[0]

    assert strategy.limit_price == Decimal("0.74")
    assert strategy.current_ask == Decimal("0.735")
    assert strategy.target_size == Decimal("0.95")
    assert strategy.principal == Decimal("0.698250")
    assert strategy.worst_case_fee == Decimal("0.006393")
    assert strategy.maximum_cost == Decimal("0.704643")
    assert strategy.max_loss == Decimal("0.704643")
    assert strategy.profit_if_hit == Decimal("0.245357")
    assert strategy.max_loss_fraction == Decimal("0.20")
    assert strategy.preview_ready is True
    assert strategy.active_strategy is True
    assert strategy.preview_as_of == datetime(2026, 7, 19, 7, 58, tzinfo=UTC)
    assert strategy.preview_freshness is Freshness.FRESH
    assert strategy.blockers == ()


def test_dashboard_models_reject_naive_datetimes():
    with pytest.raises(ValidationError, match="UTC"):
        MoneyMetric(
            value=Decimal("1.00"),
            as_of=datetime(2026, 7, 19, 8, 0),
            freshness="fresh",
        )


def test_missing_account_is_unavailable_not_zero(tmp_path):
    path = tmp_path / "empty.db"
    storage = Storage.open(path)
    storage.initialize()
    storage.close()

    store = DashboardReadStore.open(path)
    try:
        account = store.overview(NOW).account
        assert account.equity.value is None
        assert account.equity.freshness == "unavailable"
        assert account.cash.value is None
    finally:
        store.close()


def test_performance_keeps_actual_cash_and_decision_ledgers_separate(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        writable.executescript(
            """
            INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
            VALUES ('r-actual', 'm-final', 'T24', '2026-07-18T08:00:00Z', '{}');
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, decision_phase, created_at
            ) VALUES (
                's-actual', 'r-actual', 'm-final', 'conservative', 0, 'settled',
                '2026-07-20T17:00:00Z',
                '{"covered_outcomes":["home","draw"]}', 'T24',
                '2026-07-18T08:00:00Z'
            );
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, payload_json
            ) VALUES (
                's-actual', 'm-final', '2026-07-19T07:00:00Z', 'home',
                1, '0.20', 'executed', '2.00', '{"not_cash_pnl":true}'
            );
            INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
            VALUES ('r-paper', 'm-final', 'T2', '2026-07-18T09:00:00Z', '{}');
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, decision_phase, created_at
            ) VALUES (
                's-paper', 'r-paper', 'm-final', 'aggressive', 0, 'settled',
                '2026-07-20T17:00:00Z', '{}',
                'T2', '2026-07-18T09:00:00Z'
            );
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, payload_json
            ) VALUES (
                's-paper', 'm-final', '2026-07-19T07:30:00Z', 'home',
                0, '-0.40', 'not_executed', NULL, '{"not_cash_pnl":true}'
            );
            """
        )
        writable.commit()
    finally:
        writable.close()

    store = DashboardReadStore.open(path)
    try:
        view = store.performance(NOW)
        assert view.actual_realized_pnl.value == Decimal("2.00")
        assert view.actual_executed_count == 1
        assert view.fee_incomplete_count == 0
        assert sum(point.realized_pnl for point in view.actual_points) == Decimal(
            "2.00"
        )
        assert len(view.groups) == 2
        assert all(group.not_cash_pnl is True for group in view.groups)
        assert sum(group.decision_return for group in view.groups) == Decimal("-0.20")
        assert {group.strategy_key for group in view.groups} == {"unknown"}
        assert {group.strategy_version for group in view.groups} == {"unknown"}
        assert {group.coverage for group in view.groups} == {"double", "unknown"}
    finally:
        store.close()


def test_performance_excludes_baselines_and_incomplete_fees_from_actuals(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        writable.executescript(
            """
            INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
            VALUES ('r-exact', 'm-final', 'T24', '2026-07-18T08:00:00Z', '{}');
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, decision_phase, created_at
            ) VALUES
                (
                    's-exact', 'r-exact', 'm-final', 'conservative', 0, 'settled',
                    '2026-07-20T17:00:00Z', '{"covered_outcomes":["home","draw"]}',
                    'T24', '2026-07-18T08:00:00Z'
                ),
                (
                    's-baseline', 'r-exact', 'm-final', 'conservative', 1, 'settled',
                    '2026-07-20T17:00:00Z', '{"covered_outcomes":["home"]}',
                    'T24', '2026-07-18T08:00:00Z'
                ),
                (
                    's-fee-missing', 'r-exact', 'm-final', 'conservative', 0,
                    'settled', '2026-07-20T17:00:00Z',
                    '{"covered_outcomes":["draw"]}', 'T24',
                    '2026-07-18T08:00:00Z'
                );
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, payload_json
            ) VALUES
                (
                    's-exact', 'm-final', '2026-07-19T07:00:00Z', 'home',
                    1, '0.20', 'executed', '2.00', '{"not_cash_pnl":true}'
                ),
                (
                    's-baseline', 'm-final', '2026-07-19T07:10:00Z', 'home',
                    1, '0.50', 'executed', '50.00', '{"not_cash_pnl":true}'
                ),
                (
                    's-fee-missing', 'm-final', '2026-07-19T07:20:00Z', 'home',
                    0, '-0.29', 'fee_incomplete', NULL, '{"not_cash_pnl":true}'
                );
            """
        )
        writable.commit()
    finally:
        writable.close()

    store = DashboardReadStore.open(path)
    try:
        view = store.performance(NOW)
        assert view.actual_realized_pnl.value == Decimal("2.00")
        assert view.actual_executed_count == 1
        assert view.fee_incomplete_count == 1
        assert [point.strategy_id for point in view.actual_points] == ["s-exact"]
    finally:
        store.close()


def test_performance_groups_by_version_mode_phase_league_and_coverage(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        definition_id = writable.execute(
            """
            SELECT id FROM strategy_definitions
            WHERE strategy_key = 'football_1x2_coverage' AND version = '1.0.0'
            """
        ).fetchone()[0]
        writable.execute(
            """
            INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
            VALUES ('r-versioned', 'm-final', 'T24', '2026-07-18T08:00:00Z', '{}')
            """
        )
        writable.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, strategy_definition_id,
                decision_phase, definition_lifecycle, created_at
            ) VALUES (
                's-versioned', 'r-versioned', 'm-final', 'conservative', 0,
                'settled', '2026-07-20T17:00:00Z',
                '{"covered_outcomes":["home","draw"]}', ?, 'T24', 'live',
                '2026-07-18T08:00:00Z'
            )
            """,
            (definition_id,),
        )
        writable.execute(
            """
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, payload_json
            ) VALUES (
                's-versioned', 'm-final', '2026-07-19T07:00:00Z', 'home',
                1, '0.20', 'executed', '2.00', '{"not_cash_pnl":true}'
            )
            """
        )
        writable.commit()
    finally:
        writable.close()

    store = DashboardReadStore.open(path)
    try:
        group = store.performance(NOW).groups[0]
        assert group.strategy_key == "football_1x2_coverage"
        assert group.strategy_version == "1.0.0"
        assert group.mode == "conservative"
        assert group.phase == "T24"
        assert group.league == "fifwc"
        assert group.coverage == "double"
        assert group.sample_label == "<30 observation only"
        assert group.annualized_return is None
    finally:
        store.close()


@pytest.mark.parametrize(
    ("count", "expected"),
    (
        (29, "<30 observation only"),
        (30, "30-100 preliminary"),
        (100, "30-100 preliminary"),
        (101, ">100 parameter review allowed"),
    ),
)
def test_performance_sample_labels_match_reporting_thresholds(
    tmp_path, count, expected
):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        # Issue #82: one canonical observation per market — siblings of
        # the same lineage collapse, so each sample lives in its own
        # market to exercise the label thresholds.
        writable.executemany(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (?, ?, 'fifwc', 'Sample Home vs Sample Away',
                      '2026-07-20T17:00:00Z', '90-minute rules', 1, 0, '{}')
            """,
            (
                (f"m-sample-{index}", f"e-sample-{index}")
                for index in range(count)
            ),
        )
        writable.executemany(
            """
            INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
            VALUES (?, ?, 'T24', '2026-07-18T08:00:00Z', '{}')
            """,
            (
                (f"r-sample-{index}", f"m-sample-{index}")
                for index in range(count)
            ),
        )
        writable.executemany(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, decision_phase, created_at
            ) VALUES (?, ?, ?, 'conservative', 0, 'settled',
                      '2026-07-20T17:00:00Z',
                      '{"covered_outcomes":["home","draw"]}', 'T24',
                      '2026-07-18T08:00:00Z')
            """,
            (
                (f"s-sample-{index}", f"r-sample-{index}", f"m-sample-{index}")
                for index in range(count)
            ),
        )
        writable.executemany(
            """
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                realized_pnl, payload_json
            ) VALUES (?, ?, '2026-07-19T07:00:00Z', 'home',
                      1, '0.20', 'not_executed', NULL,
                      '{"not_cash_pnl":true}')
            """,
            (
                (f"s-sample-{index}", f"m-sample-{index}")
                for index in range(count)
            ),
        )
        writable.commit()
    finally:
        writable.close()

    store = DashboardReadStore.open(path)
    try:
        group = store.performance(NOW).groups[0]
        assert group.sample_count == count
        assert group.sample_label == expected
        assert group.annualized_return is None
    finally:
        store.close()


def test_diagnostics_workflow_and_order_timeline_are_typed(dashboard_store):
    diagnostics = dashboard_store.diagnostics(NOW)
    assert diagnostics.open_items[0].evidence["remote_order_id"] == "order-1"
    assert diagnostics.open_items[0].approval_required is True
    assert dashboard_store.workflow("wf-1", NOW).id == "wf-1"
    with pytest.raises(LookupError, match="workflow"):
        dashboard_store.workflow("missing", NOW)
    with pytest.raises(LookupError, match="order"):
        dashboard_store.order_timeline(99, NOW)


def test_diagnostics_projects_health_reconciliation_and_immutable_events(
    dashboard_store,
):
    diagnostics = dashboard_store.diagnostics(NOW)

    assert {row["key"] for row in diagnostics.health} == {
        "public_api",
        "authenticated_reads",
        "account_funder_match",
        "geography",
        "database_schema",
        "latest_sync",
        "base_automation",
        "t2_automation",
    }
    assert next(
        row for row in diagnostics.health if row["key"] == "geography"
    )["status"] == "ready"
    assert diagnostics.reconciliation[0]["local_order_id"] == 1
    assert diagnostics.reconciliation[0]["remote_order_id"] == "order-1"
    assert diagnostics.reconciliation[0]["confirmed_fill_count"] == 1
    assert diagnostics.reconciliation[0]["confirmed_fill_size"] == "2"

    item = diagnostics.open_items[0]
    assert item.code == "remote_order_detail_unavailable"
    assert item.severity == "blocker"
    assert item.approval_required is True
    assert item.recommendation
    assert item.evidence["remote_order_id"] == "order-1"
    assert item.events[0]["event_type"] == "opened"
    assert item.events[0]["evidence"]["api_secret"] == "[redacted]"


def test_diagnostics_exposes_external_activity_for_platform_trades(tmp_path):
    path = _seeded_operations_database(tmp_path)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        INSERT INTO external_fills(
            remote_trade_id, status, matched_at, token_id, side, price,
            size, liquidity_role, fee_rate, fee_amount, updated_at,
            payload_json
        ) VALUES
            ('ext-a', 'confirmed', '2026-07-21T11:00:00Z', 'token-a',
             'BUY', '0.62', '8', 'taker', NULL, NULL,
             '2026-07-21T11:00:00Z', '{}'),
            ('ext-b', 'confirmed', '2026-07-21T10:00:00Z', 'token-b',
             'SELL', '0.40', '5', 'taker', NULL, NULL,
             '2026-07-21T10:00:00Z', '{}');
        """
    )
    conn.commit()
    conn.close()

    store = DashboardReadStore.open(path)
    activity = store.diagnostics(NOW).external_activity

    assert activity["count"] == 2
    assert [row["remote_trade_id"] for row in activity["recent"]] == [
        "ext-a",
        "ext-b",
    ]
    assert activity["recent"][0]["side"] == "BUY"
    assert activity["recent"][0]["price"] == "0.62"


def test_diagnostics_external_activity_is_empty_when_table_absent(tmp_path):
    # A database last synced before this feature has the operations tables
    # but not external_fills; the dashboard must not error on it.
    path = _seeded_operations_database(tmp_path)
    conn = sqlite3.connect(path)
    conn.execute("DROP TABLE external_fills")
    conn.commit()
    conn.close()

    store = DashboardReadStore.open(path)

    assert store.diagnostics(NOW).external_activity == {
        "count": 0,
        "recent": [],
    }


def test_diagnostics_exposes_latest_token_cash_reconciliation(tmp_path):
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    storage.save_token_reconciliation(
        {
            "condition_id": "condition-1",
            "token_id": "token-1",
            "project_shares": "5",
            "external_shares": "0",
            "remote_shares": "0",
            "expected_payout": "5",
            "observed_redemption": "5",
            "status": "matched",
            "evidence": {},
        },
        NOW,
    )
    storage.close()

    with DashboardReadStore.open(path) as store:
        rows = store.diagnostics(NOW).cash_reconciliation

    assert len(rows) == 1
    assert rows[0]["condition_id"] == "condition-1"
    assert rows[0]["expected_payout"] == "5"
    assert rows[0]["observed_redemption"] == "5"
    assert rows[0]["status"] == "matched"


def _manual_sync_database(tmp_path, captured_at):
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO account_snapshots("
            "captured_at, cash, position_value, equity, open_risk"
            ") VALUES (?, '55.34', '20.12', '75.46', '0.74')",
            (captured_at,),
        )
    return path


def test_latest_sync_health_falls_back_to_recent_account_snapshot(tmp_path):
    # Manual `python trader.py sync` writes no workflow "syncing" attempt,
    # so the health cell must derive freshness from the account snapshot.
    path = _manual_sync_database(tmp_path, "2026-07-19T07:58:00Z")

    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }

    assert health["latest_sync"]["status"] == "ready"
    assert health["latest_sync"]["freshness"] == Freshness.FRESH
    assert health["latest_sync"]["detail"] == "手动同步账户快照"
    assert health["latest_sync"]["observed_at"] is not None


def test_latest_sync_health_review_when_manual_snapshot_is_stale(tmp_path):
    path = _manual_sync_database(tmp_path, "2026-07-18T20:00:00Z")

    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }

    assert health["latest_sync"]["status"] == "review"
    assert health["latest_sync"]["detail"] == "手动同步已过期，建议重新 sync"


def test_latest_sync_health_unavailable_without_any_sync_evidence(tmp_path):
    path = tmp_path / "trader.db"
    Storage.open(path).initialize()

    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }

    assert health["latest_sync"]["status"] == "unavailable"
    assert health["latest_sync"]["detail"] == "暂无持久化证据"


def _standalone_evidence_database(tmp_path, snapshot_at, market_at, preflight_at,
                                  *, account_matches=True, geo_blocked=False):
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title, starts_at, "
            "rules, rules_verified, neg_risk, payload_json) VALUES "
            "('m1', 'e1', 'epl', 'A v B', '2026-07-19T00:00:00Z', '90-minute', "
            "1, 0, '{}')"
        )
        if market_at is not None:
            conn.execute(
                "INSERT INTO market_snapshots(market_id, captured_at, "
                "payload_json) VALUES ('m1', ?, '{}')",
                (market_at,),
            )
        if snapshot_at is not None:
            conn.execute(
                "INSERT INTO account_snapshots(captured_at, cash, "
                "position_value, equity, open_risk) VALUES "
                "(?, '55.34', '20.12', '75.46', '0.74')",
                (snapshot_at,),
            )
        if preflight_at is not None:
            import json as _json
            conn.execute(
                "INSERT INTO audit_events(created_at, kind, payload_json) "
                "VALUES (?, 'preflight_live_observed', ?)",
                (
                    preflight_at,
                    _json.dumps({
                        "ready": True,
                        "account_config_matches": account_matches,
                        "geo_blocked": geo_blocked,
                        "geo_country": "CN",
                    }),
                ),
            )
    return path


def test_public_api_falls_back_to_market_snapshot_evidence(tmp_path):
    path = _standalone_evidence_database(
        tmp_path,
        snapshot_at=None,
        market_at="2026-07-19T07:55:00Z",
        preflight_at=None,
    )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["public_api"]["status"] == "ready"
    assert health["public_api"]["freshness"] == Freshness.FRESH


def test_public_api_falls_back_to_scan_heartbeat_without_markets(tmp_path):
    # Off-season: scan reaches the public API but finds 0 markets, so no
    # market_snapshot is written. A public_scan_completed heartbeat must still
    # surface as fresh evidence that the API is reachable.
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO audit_events(created_at, kind, payload_json) "
            "VALUES ('2026-07-19T07:55:00Z', 'public_scan_completed', ?)",
            (json.dumps({"source": "scan", "eligible_markets": 0}),),
        )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["public_api"]["status"] == "ready"
    assert health["public_api"]["freshness"] == Freshness.FRESH


def test_public_api_prefers_newer_market_snapshot_over_scan_heartbeat(tmp_path):
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title, starts_at, "
            "rules, rules_verified, neg_risk, payload_json) VALUES "
            "('m1','e1','epl','A v B','2026-07-19T00:00:00Z','90-minute',1,0,'{}')"
        )
        conn.execute(
            "INSERT INTO audit_events(created_at, kind, payload_json) "
            "VALUES ('2026-07-19T07:50:00Z', 'public_scan_completed', ?)",
            (json.dumps({"source": "scan", "eligible_markets": 0}),),
        )
        conn.execute(
            "INSERT INTO market_snapshots(market_id, captured_at, payload_json) "
            "VALUES ('m1','2026-07-19T07:55:00Z','{}')"
        )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["public_api"]["status"] == "ready"
    assert health["public_api"]["observed_at"] == datetime.fromisoformat(
        "2026-07-19T07:55:00+00:00"
    )


def test_authenticated_reads_falls_back_to_account_snapshot(tmp_path):
    path = _standalone_evidence_database(
        tmp_path,
        snapshot_at="2026-07-19T07:58:00Z",
        market_at=None,
        preflight_at=None,
    )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["authenticated_reads"]["status"] == "ready"


def test_account_and_geo_fall_back_to_preflight_live_audit(tmp_path):
    path = _standalone_evidence_database(
        tmp_path,
        snapshot_at=None,
        market_at=None,
        preflight_at="2026-07-19T07:50:00Z",
    )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["account_funder_match"]["status"] == "ready"
    assert health["geography"]["status"] == "ready"
    assert "CN" in health["geography"]["detail"]


def test_geo_falls_back_to_preflight_audit_showing_blocked(tmp_path):
    path = _standalone_evidence_database(
        tmp_path,
        snapshot_at=None,
        market_at=None,
        preflight_at="2026-07-19T07:50:00Z",
        geo_blocked=True,
    )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["geography"]["status"] == "stop"


def test_standalone_evidence_review_when_stale(tmp_path):
    path = _standalone_evidence_database(
        tmp_path,
        snapshot_at="2026-07-18T20:00:00Z",
        market_at="2026-07-18T20:00:00Z",
        preflight_at="2026-07-18T20:00:00Z",
    )
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["public_api"]["status"] == "review"
    assert health["authenticated_reads"]["status"] == "review"
    assert health["account_funder_match"]["freshness"] == Freshness.STALE


def _stale_workflow_plus_fresh_standalone_database(tmp_path):
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO workflow_runs(id, source, status, stage, "
            "daily_run_id, run_dir, pending_action, consecutive_failures, "
            "last_error, created_at, updated_at) VALUES "
            "('wf-1','interactive','waiting','awaiting_trade_approval','r1',"
            "'runs/r1','x',0,NULL,'2026-07-18T06:00:00Z','2026-07-18T06:30:00Z')"
        )
        # stale workflow stages from 2026-07-18 (sync ok, but account/geo bad)
        conn.execute(
            "INSERT INTO workflow_stage_attempts(workflow_id, stage, attempt, "
            "input_fingerprint, status, started_at, completed_at, output_json, "
            "error) VALUES ('wf-1','syncing',1,'fp','completed',"
            "'2026-07-18T06:00:00Z','2026-07-18T06:02:00Z',?,NULL)",
            (json.dumps({"sync": {"open_orders": 1, "trades": 1, "positions": 1}}),),
        )
        conn.execute(
            "INSERT INTO workflow_stage_attempts(workflow_id, stage, attempt, "
            "input_fingerprint, status, started_at, completed_at, output_json, "
            "error) VALUES ('wf-1','health_checked',1,'fp','completed',"
            "'2026-07-18T06:02:00Z','2026-07-18T06:03:00Z',?,NULL)",
            (
                json.dumps({
                    "account_config_matches": False,
                    "geo_blocked": True,
                    "geo_country": "XX",
                }),
            ),
        )
        # fresh standalone evidence near NOW (2026-07-19 08:00)
        conn.execute(
            "INSERT INTO markets(market_id, event_id, league, title, "
            "starts_at, rules, rules_verified, neg_risk, payload_json) VALUES "
            "('m1','e1','epl','A v B','2026-07-19T00:00:00Z','90-minute',1,0,'{}')"
        )
        conn.execute(
            "INSERT INTO market_snapshots(market_id, captured_at, "
            "payload_json) VALUES ('m1','2026-07-19T07:55:00Z','{}')"
        )
        conn.execute(
            "INSERT INTO account_snapshots(captured_at, cash, "
            "position_value, equity, open_risk) VALUES "
            "('2026-07-19T07:58:00Z','56','24','80','0')"
        )
        conn.execute(
            "INSERT INTO audit_events(created_at, kind, payload_json) "
            "VALUES ('2026-07-19T07:50:00Z','preflight_live_observed',?)",
            (
                json.dumps({
                    "ready": True,
                    "account_config_matches": True,
                    "geo_blocked": False,
                    "geo_country": "CN",
                }),
            ),
        )
    return path


def test_fresh_standalone_evidence_overrides_stale_workflow_stage(tmp_path):
    # Regression: a stale workflow syncing/health_checked stage must NOT mask
    # newer standalone scan/sync/preflight evidence. Selection is by time.
    path = _stale_workflow_plus_fresh_standalone_database(tmp_path)
    health = {
        row["key"]: row
        for row in DashboardReadStore.open(path).diagnostics(NOW).health
    }
    assert health["public_api"]["freshness"] == Freshness.FRESH
    assert health["authenticated_reads"]["freshness"] == Freshness.FRESH
    assert health["latest_sync"]["freshness"] == Freshness.FRESH
    # fresh preflight audit (account ok, geo ok) wins over stale health_checked
    # stage that recorded account mismatch + geo blocked
    assert health["account_funder_match"]["status"] == "ready"
    assert health["geography"]["status"] == "ready"
    assert "CN" in health["geography"]["detail"]


def test_order_timeline_is_chronological_and_uses_durable_evidence(
    dashboard_store,
):
    before = dashboard_store.conn.execute(
        "SELECT COUNT(*) FROM diagnostic_events"
    ).fetchone()[0]

    timeline_view = dashboard_store.order_timeline(1, NOW)

    assert [event.occurred_at for event in timeline_view.events] == sorted(
        event.occurred_at for event in timeline_view.events
    )
    assert {event.kind for event in timeline_view.events} >= {
        "submitted",
        "approval_consumed",
        "fill",
        "remote_unknown",
    }
    remote_unknown = next(
        event for event in timeline_view.events if event.kind == "remote_unknown"
    )
    assert remote_unknown.evidence["diagnostic_event_id"] == 1
    assert remote_unknown.evidence["api_secret"] == "[redacted]"
    after = dashboard_store.conn.execute(
        "SELECT COUNT(*) FROM diagnostic_events"
    ).fetchone()[0]
    assert after == before


def test_failed_health_attempt_without_output_remains_visible(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        writable.executemany(
            """
            INSERT INTO workflow_stage_attempts(
                workflow_id, stage, attempt, input_fingerprint, status,
                started_at, completed_at, output_json, error
            ) VALUES ('wf-1', ?, 2, ?, 'failed',
                      '2026-07-19T07:57:00Z', '2026-07-19T07:58:00Z',
                      NULL, 'sanitized failure')
            """,
            (
                ("syncing", "sync-failed"),
                ("health_checked", "health-failed"),
            ),
        )
        writable.commit()
    finally:
        writable.close()

    store = DashboardReadStore.open(path)
    try:
        diagnostics = store.diagnostics(NOW)
        health = {row["key"]: row for row in diagnostics.health}
        assert health["public_api"]["status"] == "stop"
        assert health["authenticated_reads"]["status"] == "stop"
        assert health["account_funder_match"]["status"] == "unavailable"
        assert health["geography"]["status"] == "unavailable"
        assert "sanitized failure" not in diagnostics.model_dump_json()
    finally:
        store.close()


def test_prepared_pending_submit_hash_is_not_presented_as_submitted(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = Storage.open(path)
    try:
        local_id = writable.reserve_submission(
            "pending-key",
            "s-final-conservative",
            "2026-07-19T07:57:00Z",
        )
        writable.mark_order_prepared(
            local_id,
            "prepared-hash",
            OrderDraft(
                strategy_id="s-final-conservative",
                token_id="token-1",
                side="BUY",
                price=Decimal("0.74"),
                size=Decimal("5"),
                max_loss=Decimal("3.70"),
                expires_at=NOW + timedelta(hours=1),
            ),
            "2026-07-19T07:57:00Z",
        )
    finally:
        writable.close()

    store = DashboardReadStore.open(path)
    try:
        view = store.order_timeline(local_id, NOW)
        assert view.events[0].kind == "prepared"
        assert view.events[0].summary == "Order prepared locally; submission pending"
        assert view.events[0].evidence["status"] == "pending_submit"
        assert "submitted" not in {event.kind for event in view.events}
    finally:
        store.close()


# ---- i551 比赛视角首页 ----


def _seed_matchday_fixture(
    tmp_path,
    *,
    assessment_t2: dict | None,
    with_t24: bool,
    with_strategy_results: bool,
):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        if with_t24:
            writable.execute(
                "INSERT INTO research_runs("
                " id, market_id, phase, created_at, assessment_json)"
                " VALUES ('r-t24', 'm-final', 'T24',"
                " '2026-07-18T08:00:00Z', ?)",
                (
                    json.dumps(
                        {"ranking": ["home", "draw", "away"], "confidence": "medium"}
                    ),
                ),
            )
        if assessment_t2 is not None:
            writable.execute(
                "INSERT INTO research_runs("
                " id, market_id, phase, created_at, assessment_json)"
                " VALUES ('r-t2', 'm-final', 'T2', '2026-07-19T07:55:00Z', ?)",
                (json.dumps(assessment_t2),),
            )
        writable.execute(
            "INSERT INTO strategies("
            " id, research_id, market_id, mode, status, valid_until, payload_json,"
            " decision_phase, definition_lifecycle, created_at)"
            " VALUES ('s-expr-1', 'r-t2', 'm-final', 'conservative', 'candidate',"
            " '2026-07-20T17:00:00Z', '{}', 'T2', 'paper', '2026-07-19T07:56:00Z')"
        )
        if with_strategy_results:
            writable.execute(
                "INSERT INTO strategy_results("
                " strategy_id, market_id, resolved_at, winning_outcome,"
                " decision_hit, decision_return_per_share,"
                " execution_status, payload_json)"
                " VALUES ('s-expr-1', 'm-final', '2026-07-20T21:00:00Z', 'home',"
                " 1, '0.25', 'not_executed', '{}')"
            )
        writable.commit()
    finally:
        writable.close()
    return path


def test_overview_matchday_research_status_two_phases(tmp_path):
    path = _seed_matchday_fixture(
        tmp_path,
        assessment_t2={"ranking": ["draw", "home", "away"], "confidence": "low"},
        with_t24=True,
        with_strategy_results=False,
    )
    store = DashboardReadStore.open(path)
    try:
        match = store.overview(NOW).upcoming_matches[0]
        assert match.market_id == "m-final"
        assert match.research is not None
        assert match.research.t24_done is True
        assert match.research.t2_done is True
        # 最新（created_at 最新）是 T2 记录
        assert match.research.predicted_top == "draw"
        assert match.research.predicted_confidence == "low"
        assert match.research.predicted_phase == "T2"
    finally:
        store.close()


def test_overview_matchday_research_missing_marks_missing(tmp_path):
    # m-later 无任何研究记录：t24/t2 均未完成、预测缺失。
    path = _seed_matchday_fixture(
        tmp_path, assessment_t2=None, with_t24=False, with_strategy_results=False
    )
    store = DashboardReadStore.open(path)
    try:
        match = store.overview(NOW).upcoming_matches[1]
        assert match.market_id == "m-later"
        assert match.research is not None
        assert match.research.t24_done is False
        assert match.research.t2_done is False
        assert match.research.predicted_top is None
        assert match.research.predicted_confidence is None
    finally:
        store.close()


def test_overview_matchday_strategy_badges_link_strategy_results(tmp_path):
    path = _seed_matchday_fixture(
        tmp_path,
        assessment_t2={"ranking": ["home"], "confidence": "high"},
        with_t24=True,
        with_strategy_results=True,
    )
    store = DashboardReadStore.open(path)
    try:
        match = store.overview(NOW).upcoming_matches[0]
        assert [badge.strategy_id for badge in match.strategy_badges] == ["s-expr-1"]
        badge = match.strategy_badges[0]
        assert badge.mode == "conservative"
        assert badge.decision_phase == "T2"
        assert badge.is_experiment is True  # paper lifecycle
    finally:
        store.close()


def test_overview_matchday_strategy_badges_empty_without_results(tmp_path):
    # 没有 strategy_results 行的策略不产生徽标（distinct market_id 关联）。
    path = _seed_matchday_fixture(
        tmp_path,
        assessment_t2={"ranking": ["home"], "confidence": "high"},
        with_t24=False,
        with_strategy_results=False,
    )
    store = DashboardReadStore.open(path)
    try:
        match = store.overview(NOW).upcoming_matches[0]
        assert match.strategy_badges == ()
    finally:
        store.close()


def test_overview_system_status_green_when_all_completed(tmp_path):
    # 基础 fixture：24h 内 auto-1 scheduled（未失败）、auto-t2-1 completed、
    # workflow waiting → green。
    path = _seeded_operations_database(tmp_path)
    store = DashboardReadStore.open(path)
    try:
        assert store.overview(NOW).system_status == "green"
    finally:
        store.close()


def test_overview_system_status_red_on_failed_automation(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        writable.execute(
            "INSERT INTO automation_runs("
            " id, kind, workflow_id, scope_key, scheduled_for, status, finding_json)"
            " VALUES ('auto-fail', 'base', 'wf-1', 'slot-fail',"
            " '2026-07-19T07:00:00Z', 'failed', '{}')"
        )
        writable.execute(
            "INSERT INTO automation_runs("
            " id, kind, workflow_id, scope_key, scheduled_for, status, finding_json)"
            " VALUES ('auto-fail-2', 'base', 'wf-1', 'slot-fail-2',"
            " '2026-07-19T07:30:00Z', 'failed', '{}')"
        )
        writable.commit()
    finally:
        writable.close()
    store = DashboardReadStore.open(path)
    try:
        # 2 failed / (1 scheduled + 1 completed + 2 failed) >= 40% → red
        assert store.overview(NOW).system_status == "red"
    finally:
        store.close()


def test_overview_system_status_yellow_on_single_failure(tmp_path):
    path = _seeded_operations_database(tmp_path)
    writable = sqlite3.connect(path)
    try:
        writable.execute(
            "INSERT INTO automation_runs("
            " id, kind, workflow_id, scope_key, scheduled_for, status, finding_json)"
            " VALUES ('auto-miss', 'base', 'wf-1', 'slot-miss',"
            " '2026-07-19T07:10:00Z', 'missed', '{}')"
        )
        writable.commit()
    finally:
        writable.close()
    store = DashboardReadStore.open(path)
    try:
        # 1 missed / 4 runs < 40%，但有失败 → yellow
        assert store.overview(NOW).system_status == "yellow"
    finally:
        store.close()
