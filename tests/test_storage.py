import json
import sqlite3
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from trader.config import StrategyDefinitionConfig
from trader.models import (
    Confidence,
    Evidence,
    FootballMarket,
    MarketConsistency,
    Outcome,
    OutcomeQuote,
    ResearchAssessment,
    StrategyCandidate,
    StrategyLifecycle,
    StrategyMode,
)
from trader.storage import (
    ACTIVE_ORDER_STATUSES,
    DuplicateSubmission,
    Storage,
    StorageConflictError,
    _assessment_json,
)
from trader.strategy_versions import (
    BOUNDED_LOSS_V1_0_DEFINITION,
    BOUNDED_LOSS_V1_1_0_DEFINITION,
    DEFAULT_STRATEGY_DEFINITION,
    EDGE_SIZED_V2_VERSION,
    STRATEGY_KEY,
    strategy_code_revision,
)


def _market(market_id: str = "market-1") -> FootballMarket:
    return FootballMarket(
        market_id=market_id,
        event_id="event-1",
        question="Who will win?",
        competition="epl",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_at=datetime(2026, 7, 13, tzinfo=UTC),
        rules="Standard three-way result.",
        quotes=tuple(
            OutcomeQuote(outcome=outcome, token_id=f"token-{outcome}")
            for outcome in Outcome
        ),
    )


def _assessment(market_id: str = "market-1") -> ResearchAssessment:
    return ResearchAssessment(
        market_id=market_id,
        researched_at=datetime(2026, 7, 12, 8, tzinfo=timezone(timedelta(hours=8))),
        ranking=(Outcome.HOME, Outcome.DRAW, Outcome.AWAY),
        confidence=Confidence.HIGH,
        market_consistency=MarketConsistency.ALIGNED,
        contrary_case="Away transitions remain the main threat.",
        summary="Home side has the strongest evidence.",
    )


def _candidate(
    market_id: str = "market-1", max_loss: str = "0.80"
) -> StrategyCandidate:
    return StrategyCandidate(
        market_id=market_id,
        mode=StrategyMode.BALANCED,
        covered_outcomes=(Outcome.HOME,),
        instrument_token_id="token-home",
        side="BUY",
        limit_price=Decimal("0.40"),
        estimated_max_loss=Decimal(max_loss),
        rationale="Strong evidence supports the home side.",
    )


def _save_strategy(
    db: Storage,
    *,
    strategy_id: str = "strategy-1",
    market_id: str = "market-1",
    max_loss: str = "0.80",
) -> None:
    db.save_market_snapshot(_market(market_id), datetime(2026, 7, 12, 1, tzinfo=UTC))
    db.save_research(
        f"research-{strategy_id}",
        "T24",
        _assessment(market_id),
        datetime(2026, 7, 12, 2, tzinfo=UTC),
    )
    db.save_strategy(
        strategy_id,
        f"research-{strategy_id}",
        _candidate(market_id, max_loss),
        datetime(2026, 7, 12, 3, tzinfo=UTC),
    )


def _definition(
    version: str, lifecycle: StrategyLifecycle
) -> StrategyDefinitionConfig:
    return StrategyDefinitionConfig(
        key="football_1x2_coverage",
        version=version,
        lifecycle=lifecycle,
        payload_schema_version=1,
        parameters={"balanced_single_threshold": "0.60"},
    )


def _create_legacy_database(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE markets (
          market_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, league TEXT NOT NULL,
          title TEXT NOT NULL, starts_at TEXT NOT NULL, rules TEXT NOT NULL,
          rules_verified INTEGER NOT NULL, neg_risk INTEGER NOT NULL,
          payload_json TEXT NOT NULL
        );
        CREATE TABLE market_snapshots (
          id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
          captured_at TEXT NOT NULL, payload_json TEXT NOT NULL
        );
        CREATE TABLE research_runs (
          id TEXT PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
          phase TEXT NOT NULL, created_at TEXT NOT NULL, assessment_json TEXT NOT NULL
        );
        CREATE TABLE strategies (
          id TEXT PRIMARY KEY, research_id TEXT NOT NULL REFERENCES research_runs(id),
          market_id TEXT NOT NULL REFERENCES markets(market_id), mode TEXT NOT NULL,
          is_baseline INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
          valid_until TEXT NOT NULL, payload_json TEXT NOT NULL
        );
        """
    )
    market = _market("legacy-market")
    candidate = _candidate("legacy-market")
    assessment = _assessment("legacy-market")
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            market.market_id,
            market.event_id,
            market.competition,
            market.question,
            "2026-07-13T00:00:00Z",
            market.rules,
            int(market.rules_verified),
            0,
            market.model_dump_json(),
        ),
    )
    conn.execute(
        """
        INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)
        VALUES (1, ?, '2026-07-12T01:00:00Z', ?)
        """,
        (market.market_id, market.model_dump_json()),
    )
    conn.execute(
        """
        INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)
        VALUES ('legacy-research', ?, 'T24', '2026-07-12T02:00:00Z', ?)
        """,
        (market.market_id, assessment.model_dump_json()),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json
        ) VALUES (
            'legacy-strategy', 'legacy-research', ?, 'balanced', 0,
            'candidate', '2026-07-12T03:00:00Z', ?
        )
        """,
        (market.market_id, candidate.model_dump_json()),
    )
    conn.commit()
    conn.close()


def _insert_strategy(db: Storage) -> None:
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "market-1",
                "event-1",
                "epl",
                "Who will win?",
                "2026-07-13T00:00:00Z",
                "Standard three-way result.",
                0,
                0,
                "{}",
            ),
        )
        conn.execute(
            """
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                "research-1",
                "market-1",
                "T24",
                "2026-07-12T00:00:00Z",
                "{}",
            ),
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "strategy-1",
                "research-1",
                "market-1",
                "balanced",
                0,
                "candidate",
                "2026-07-12T01:00:00Z",
                "{}",
            ),
        )


def test_load_market_identity_returns_persisted_event_and_league(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market("market-1"), datetime(2026, 7, 12, tzinfo=UTC))

    identity = db.load_market_identity("market-1")

    assert identity.event_id == "event-1"
    assert identity.league == "epl"


def test_load_market_identity_rejects_unknown_market(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(LookupError, match="market 'missing' does not exist"):
        db.load_market_identity("missing")


def test_initialize_backfills_legacy_strategy_version_metadata(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy.db"
    _create_legacy_database(db_path)
    db = Storage.open(db_path)

    db.initialize()

    row = db.conn.execute(
        "SELECT * FROM strategies WHERE id = 'legacy-strategy'"
    ).fetchone()
    assert row["strategy_definition_id"] is not None
    assert row["market_snapshot_id"] == 1
    assert row["decision_phase"] == "T24"
    assert row["payload_schema_version"] == 1
    assert row["definition_lifecycle"] == "live"
    assert row["parameters_json"] == (
        '{"balanced_single_threshold":"0.60"}'
    )
    assert row["code_revision"] == "legacy-import"
    assert row["created_at"] == "2026-07-12T02:00:00Z"
    assert db.scalar("SELECT COUNT(*) FROM schema_migrations") == 7


def test_initialize_strategy_version_migration_is_idempotent(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")

    db.initialize()
    db.initialize()

    assert db.scalar("SELECT COUNT(*) FROM schema_migrations") == 7
    # R5 (PR #118 P1-1): the EDGE_SIZED_V2 paper challenger definition
    # is always registered alongside the declared definitions
    assert db.scalar("SELECT COUNT(*) FROM strategy_definitions") == 2


def test_initialize_rejects_database_from_newer_schema(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.conn.execute(
        "INSERT INTO schema_migrations(version, name, applied_at) "
        "VALUES (999, 'future', '2026-07-12T00:00:00Z')"
    )
    db.conn.commit()

    with pytest.raises(RuntimeError, match="newer database schema"):
        db.initialize()


def test_initialize_rejects_changed_code_for_existing_strategy_version(
    tmp_path: Path,
    monkeypatch,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    monkeypatch.setattr(
        "trader.migrations.strategy_code_revision",
        lambda definition_or_key=STRATEGY_KEY, strategy_version=None: (
            "sha256:different-strategy-source"
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="strategy definition metadata is immutable",
    ):
        db.initialize()


def test_initialize_registers_live_and_shadow_definitions(tmp_path: Path) -> None:
    definitions = (
        _definition("1.0.0", StrategyLifecycle.LIVE),
        _definition("1.1.0", StrategyLifecycle.SHADOW),
    )
    db = Storage.open(tmp_path / "trader.db")

    db.initialize(definitions)

    rows = db.conn.execute(
        "SELECT version, lifecycle FROM strategy_definitions ORDER BY version"
    ).fetchall()
    assert [(row["version"], row["lifecycle"]) for row in rows] == [
        ("1.0.0", "live"),
        ("1.1.0", "shadow"),
        # R5 (PR #118 P1-1): the always-registered v2 challenger —
        # RETIRED per #415 / #110 final adjudication (2026-10-16);
        # historical 2.0.0+ legacy rows in existing DBs remain
        # untouched immutable registrations
        (EDGE_SIZED_V2_VERSION, "retired"),
    ]


def test_bounded_loss_upgrade_preserves_version_1_0_strategy_snapshot(
    tmp_path: Path,
) -> None:
    old_live = BOUNDED_LOSS_V1_0_DEFINITION.model_copy(
        update={"lifecycle": StrategyLifecycle.LIVE}
    )
    db = Storage.open(tmp_path / "trader.db")
    db.initialize((old_live,))
    db.save_market_snapshot(
        _market(),
        datetime(2026, 7, 12, 1, tzinfo=UTC),
    )
    db.save_research(
        "research-old",
        "T24",
        _assessment(),
        datetime(2026, 7, 12, 2, tzinfo=UTC),
    )
    old_candidate = _candidate().model_copy(
        update={"max_loss_fraction": Decimal("0.20")}
    )
    db.save_strategy(
        "strategy-old",
        "research-old",
        old_candidate,
        datetime(2026, 7, 12, 3, tzinfo=UTC),
        definition=old_live,
        code_revision=strategy_code_revision(old_live),
    )

    db.initialize(
        (
            BOUNDED_LOSS_V1_0_DEFINITION,
            BOUNDED_LOSS_V1_1_0_DEFINITION,
            DEFAULT_STRATEGY_DEFINITION,
        )
    )

    strategy = db.conn.execute(
        """
        SELECT strategies.definition_lifecycle, strategy_definitions.version,
               strategy_definitions.lifecycle AS current_lifecycle
        FROM strategies
        JOIN strategy_definitions
          ON strategy_definitions.id = strategies.strategy_definition_id
        WHERE strategies.id = 'strategy-old'
        """
    ).fetchone()
    assert strategy["definition_lifecycle"] == "live"
    assert strategy["version"] == "1.0.0"
    assert strategy["current_lifecycle"] == "retired"
    assert db.scalar(
        "SELECT COUNT(*) FROM strategy_definitions "
        "WHERE strategy_key = 'football_1x2_bounded_loss'"
    ) == 3


def test_database_rejects_second_live_definition_for_same_key(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(sqlite3.IntegrityError):
        db.conn.execute(
            """
            INSERT INTO strategy_definitions(
                strategy_key, version, lifecycle, payload_schema_version,
                parameters_json, code_revision, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "football_1x2_coverage",
                "1.1.0",
                "live",
                1,
                '{"balanced_single_threshold":"0.61"}',
                "test",
                "2026-07-12T00:00:00Z",
            ),
        )


def test_save_strategy_persists_complete_reproducible_snapshot(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)

    row = db.conn.execute(
        "SELECT * FROM strategies WHERE id = 'strategy-1'"
    ).fetchone()
    assert row["strategy_definition_id"] is not None
    assert row["market_snapshot_id"] is not None
    assert row["decision_phase"] == "T24"
    assert row["payload_schema_version"] == 1
    assert row["definition_lifecycle"] == "live"
    assert row["parameters_json"] == (
        '{"balanced_single_threshold":"0.60"}'
    )
    assert row["code_revision"].startswith(("git:", "sha256:"))
    assert row["created_at"] == "2026-07-12T02:00:00Z"


def test_load_executable_strategy_rejects_unsupported_payload_schema(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)
    db.conn.execute(
        "UPDATE strategies SET payload_schema_version = 99 WHERE id = 'strategy-1'"
    )
    db.conn.commit()

    with pytest.raises(ValueError, match="unsupported strategy payload schema: 99"):
        db.load_executable_strategy("strategy-1")


def test_load_executable_strategy_exposes_approval_identity(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)

    strategy, draft = db.load_executable_strategy("strategy-1")

    assert strategy.research_id == "research-strategy-1"
    assert strategy.market_snapshot_id == 1
    assert strategy.instrument_token_id == "token-home"
    assert draft.token_id == strategy.instrument_token_id


def test_local_order_id_is_loaded_by_remote_order_id(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)
    local_id = db.reserve_submission(
        "key-remote-lookup", "strategy-1", "2026-07-12T02:30:00Z"
    )
    db.update_order(
        local_id,
        status="live",
        remote_order_id="remote-lookup",
        payload_json='{"id":"remote-lookup"}',
        updated_at=datetime(2026, 7, 12, 2, 31, tzinfo=UTC),
    )

    assert db.local_order_id_for_remote_order("remote-lookup") == local_id
    with pytest.raises(LookupError, match="remote order 'missing' does not exist"):
        db.local_order_id_for_remote_order("missing")


def test_schema_and_submission_idempotency(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _insert_strategy(db)
    db.reserve_submission("key-1", "strategy-1", "2026-07-12T00:00:00Z")

    with pytest.raises(DuplicateSubmission):
        db.reserve_submission("key-1", "strategy-1", "2026-07-12T00:00:01Z")


def test_auto_order_count_uses_persisted_execution_mode_and_utc_day(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _insert_strategy(db)
    auto_id = db.reserve_submission(
        "auto-key", "strategy-1", "2026-07-12T00:00:00Z"
    )
    manual_id = db.reserve_submission(
        "manual-key", "strategy-1", "2026-07-12T01:00:00Z"
    )
    with db.transaction() as conn:
        conn.execute(
            "UPDATE orders SET payload_json = ? WHERE id = ?",
            ('{"execution_mode":"auto"}', auto_id),
        )
        conn.execute(
            "UPDATE orders SET payload_json = ? WHERE id = ?",
            ('{"execution_mode":"manual"}', manual_id),
        )

    assert db.auto_order_count(date(2026, 7, 12)) == 1
    assert db.auto_order_count(date(2026, 7, 13)) == 0


def test_transaction_rolls_back_on_failure(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO audit_events(kind, payload_json) VALUES (?, ?)",
                ("x", "{}"),
            )
            raise RuntimeError("stop")

    assert db.scalar("SELECT COUNT(*) FROM audit_events") == 0


def test_transaction_rolls_back_when_commit_fails(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        with db.transaction() as conn:
            conn.execute("PRAGMA defer_foreign_keys = ON")
            conn.execute(
                """
                INSERT INTO orders(
                    idempotency_key, strategy_id, status, created_at,
                    updated_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "invalid-key",
                    "missing-strategy",
                    "pending_submit",
                    "2026-07-12T00:00:00Z",
                    "2026-07-12T00:00:00Z",
                    "{}",
                ),
            )

    assert db.scalar("SELECT COUNT(*) FROM orders") == 0
    assert not db.conn.in_transaction
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO audit_events(kind, payload_json) VALUES (?, ?)",
            ("recovered", "{}"),
        )
    assert db.scalar("SELECT COUNT(*) FROM audit_events") == 1


def test_initialize_creates_exact_tables_and_indexes(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    tables = {
        row[0]
        for row in db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("table",)
        )
    }
    indexes = {
        row[0]
        for row in db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = ?", ("index",)
        )
    }

    assert tables == {
        "markets",
        "market_snapshots",
        "research_runs",
        "strategies",
        "orders",
        "fills",
        "position_snapshots",
        "settlements",
        "account_snapshots",
        "performance_snapshots",
        "audit_events",
        "order_fills",
        "market_resolutions",
        "strategy_results",
        "schema_migrations",
        "strategy_definitions",
        "workflow_runs",
        "workflow_stage_attempts",
        "automation_runs",
        "diagnostics",
        "diagnostic_events",
        "execution_approvals",
        "external_fills",
        "account_activities",
        "token_reconciliations",
        "network_retries",
        "quote_freshness_samples",
        "quote_freshness_observations",
        "quote_freshness_alerts",
        "pit_book_snapshots",
        "evolution_events",
    }
    assert {
        "idx_snapshots_market_time",
        "idx_orders_strategy",
        "idx_one_live_strategy_definition",
        "idx_strategies_definition",
        "idx_external_fills_matched",
        "idx_account_activities_condition",
        "idx_token_reconciliations_latest",
    } <= indexes
    assert db.scalar("PRAGMA foreign_keys") == 1


def test_upsert_order_fill_is_idempotent_per_remote_trade_and_order(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)
    order_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-12T00:00:00Z"
    )
    db.update_order(
        order_id,
        status="live",
        remote_order_id="remote-1",
        payload_json="{}",
        updated_at=datetime(2026, 7, 12, tzinfo=UTC),
    )
    fill = {
        "remote_trade_id": "trade-1",
        "status": "confirmed",
        "matched_at": "2026-07-12T00:01:00Z",
        "token_id": "token-home",
        "side": "BUY",
        "price": Decimal("0.40"),
        "size": Decimal("5"),
        "liquidity_role": "taker",
        "fee_rate": None,
        "fee_amount": None,
        "raw": {"id": "trade-1", "status": "CONFIRMED"},
    }

    db.upsert_order_fill(order_id, fill, datetime(2026, 7, 12, 0, 2, tzinfo=UTC))
    updated = dict(fill, status="failed", raw={"id": "trade-1", "status": "FAILED"})
    db.upsert_order_fill(
        order_id, updated, datetime(2026, 7, 12, 0, 3, tzinfo=UTC)
    )

    rows = db.conn.execute("SELECT * FROM order_fills").fetchall()
    assert len(rows) == 1
    assert rows[0]["remote_trade_id"] == "trade-1"
    assert rows[0]["order_id"] == order_id
    assert rows[0]["status"] == "failed"
    assert rows[0]["price"] == "0.40"
    assert rows[0]["size"] == "5"
    assert json.loads(rows[0]["payload_json"])["status"] == "FAILED"


def test_upsert_order_fill_accepts_unix_seconds_timestamp_string(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)
    order_id = db.reserve_submission(
        "key-epoch", "strategy-1", "2026-07-16T10:14:49Z"
    )
    db.update_order(
        order_id,
        status="matched",
        remote_order_id="remote-epoch",
        payload_json="{}",
        updated_at=datetime(2026, 7, 16, 10, 14, 49, tzinfo=UTC),
    )

    db.upsert_order_fill(
        order_id,
        {
            "remote_trade_id": "trade-epoch",
            "status": "confirmed",
            "matched_at": "1784196890",
            "token_id": "token-home",
            "side": "BUY",
            "price": Decimal("0.74"),
            "size": Decimal("5"),
            "liquidity_role": "taker",
            "fee_rate": Decimal("30"),
            "fee_amount": Decimal("0.02886"),
            "raw": {"id": "trade-epoch"},
        },
        datetime(2026, 7, 16, 10, 15, tzinfo=UTC),
    )

    row = db.conn.execute(
        "SELECT matched_at FROM order_fills WHERE remote_trade_id = ?",
        ("trade-epoch",),
    ).fetchone()
    assert row["matched_at"] == "2026-07-16T10:14:50Z"


def test_foreign_keys_are_enforced(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.reserve_submission("key-1", "missing-strategy", "2026-07-12T00:00:00Z")


def test_unrelated_integrity_error_is_not_duplicate_submission(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(sqlite3.IntegrityError) as error:
        db.reserve_submission("new-key", "missing-strategy", "2026-07-12T00:00:00Z")

    assert not isinstance(error.value, DuplicateSubmission)


def test_nested_transaction_is_rejected_and_outer_rolls_back(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(RuntimeError, match="nested"):
        with db.transaction():
            with db.transaction():
                pass

    assert not db.conn.in_transaction


def test_storage_is_a_context_managed_resource(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "trader.db"

    with Storage.open(path) as db:
        db.initialize()
        assert path.exists()

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        db.scalar("SELECT 1")


def test_storage_can_be_closed_explicitly(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.close()

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        db.scalar("SELECT 1")


def test_save_market_snapshot_upserts_market_and_inserts_snapshot(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    market = _market().model_copy(
        update={
            "kickoff_at": datetime(2026, 7, 13, 8, tzinfo=timezone(timedelta(hours=8)))
        }
    )

    first_id = db.save_market_snapshot(
        market,
        datetime(2026, 7, 12, 9, tzinfo=timezone(timedelta(hours=8))),
    )
    updated_market = market.model_copy(update={"question": "Updated question?"})
    second_id = db.save_market_snapshot(
        updated_market, datetime(2026, 7, 12, 2, tzinfo=UTC)
    )

    row = db.conn.execute(
        "SELECT * FROM markets WHERE market_id = ?", ("market-1",)
    ).fetchone()
    snapshots = db.conn.execute(
        "SELECT * FROM market_snapshots ORDER BY captured_at"
    ).fetchall()
    assert first_id != second_id
    assert row is not None
    assert row["league"] == "epl"
    assert row["title"] == "Updated question?"
    assert row["starts_at"] == "2026-07-13T00:00:00Z"
    assert row["rules_verified"] == 0
    assert row["neg_risk"] == 0
    market_payload = json.loads(row["payload_json"])
    assert market_payload["market_id"] == "market-1"
    assert market_payload["kickoff_at"] == "2026-07-13T00:00:00Z"
    assert [item["captured_at"] for item in snapshots] == [
        "2026-07-12T01:00:00Z",
        "2026-07-12T02:00:00Z",
    ]


def test_save_market_snapshot_persists_verified_rules(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    market = _market().model_copy(update={"rules_verified": True})

    db.save_market_snapshot(market, datetime(2026, 7, 12, tzinfo=UTC))

    row = db.conn.execute(
        "SELECT rules_verified, payload_json FROM markets WHERE market_id = ?",
        ("market-1",),
    ).fetchone()
    assert row["rules_verified"] == 1
    assert json.loads(row["payload_json"])["rules_verified"] is True


def test_save_market_snapshot_rejects_naive_datetime(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    with pytest.raises(ValueError, match="timezone-aware"):
        db.save_market_snapshot(_market(), datetime(2026, 7, 12))


def test_save_research_and_strategy_persist_links_and_decimal_strings(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)

    research = db.conn.execute(
        "SELECT * FROM research_runs WHERE id = ?", ("research-strategy-1",)
    ).fetchone()
    strategy = db.conn.execute(
        "SELECT * FROM strategies WHERE id = ?", ("strategy-1",)
    ).fetchone()
    assert research is not None
    assert strategy is not None
    assert research["phase"] == "T24"
    assert research["market_id"] == "market-1"
    assert research["created_at"] == "2026-07-12T02:00:00Z"
    assert json.loads(research["assessment_json"])["researched_at"] == (
        "2026-07-12T00:00:00Z"
    )
    assert strategy["research_id"] == "research-strategy-1"
    assert strategy["market_id"] == "market-1"
    assert strategy["mode"] == "balanced"
    assert strategy["is_baseline"] == 0
    assert strategy["status"] == "candidate"
    assert strategy["valid_until"] == "2026-07-12T03:00:00Z"
    assert json.loads(strategy["payload_json"])["estimated_max_loss"] == "0.80"


def test_save_research_normalizes_every_timestamp_without_mutating_caller(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, tzinfo=UTC))
    published_at = datetime(2026, 7, 12, 10, 30, tzinfo=timezone(timedelta(hours=8)))
    assessment = _assessment().model_copy(
        update={
            "evidence": (
                Evidence(
                    claim="Home form is strong.",
                    source_url="https://example.com/report",
                    source_name="Example",
                    published_at=published_at,
                ),
            )
        }
    )
    original_researched_at = assessment.researched_at

    db.save_research(
        "research-1",
        "T24",
        assessment,
        datetime(2026, 7, 12, 9, tzinfo=timezone(timedelta(hours=8))),
    )

    payload = json.loads(
        db.scalar(
            "SELECT assessment_json FROM research_runs WHERE id = ?",
            ("research-1",),
        )
    )
    assert payload["researched_at"] == "2026-07-12T00:00:00Z"
    assert payload["evidence"][0]["published_at"] == "2026-07-12T02:30:00Z"
    assert assessment.researched_at is original_researched_at
    assert assessment.evidence[0].published_at is published_at


def test_save_research_normalizes_naive_evidence_timestamp(tmp_path: Path) -> None:
    """#199 stopgap: naive evidence timestamps no longer block finalize.

    Old policy (pre-#199): strict ``ValueError`` — one date-only
    ``published_at`` blocked the ENTIRE run's finalize (14 candidates,
    run 20260912T120522Z). New policy: normalize naive values as UTC
    with a loud warning (write side rejects them fail-closed at the
    v2 load boundary; this is only the historical-artifact escape
    hatch). The market-snapshot naive rejection above stays strict.
    """
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, tzinfo=UTC))
    assessment = _assessment().model_copy(
        update={
            "evidence": (
                Evidence(
                    claim="Home form is strong.",
                    source_url="https://example.com/report",
                    source_name="Example",
                    published_at=datetime(2026, 7, 12, 2, 30),
                ),
            )
        }
    )

    db.save_research(
        "research-1",
        "T24",
        assessment,
        datetime(2026, 7, 12, tzinfo=UTC),
    )

    row = db.scalar("SELECT assessment_json FROM research_runs")
    assert row is not None
    assert '"published_at":"2026-07-12T02:30:00Z"' in row


def test_save_research_relies_on_schema_phase_constraint(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, tzinfo=UTC))

    with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
        db.save_research(
            "research-1",
            "T1",
            _assessment(),
            datetime(2026, 7, 12, tzinfo=UTC),
        )


def test_save_strategy_rejects_market_mismatch(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, tzinfo=UTC))
    db.save_market_snapshot(_market("market-2"), datetime(2026, 7, 12, tzinfo=UTC))
    db.save_research(
        "research-1",
        "T24",
        _assessment(),
        datetime(2026, 7, 12, tzinfo=UTC),
    )

    with pytest.raises(ValueError, match="market"):
        db.save_strategy(
            "strategy-1",
            "research-1",
            _candidate("market-2"),
            datetime(2026, 7, 13, tzinfo=UTC),
        )


def test_save_research_same_id_identical_retry_is_idempotent_noop(
    tmp_path: Path,
) -> None:
    """Issue #80 R1 (1): a re-entry after an interrupted finalize rebuilds
    the same deterministic id from the same inputs — that must stay a
    successful no-op (created_at keeps its first-write value)."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, 1, tzinfo=UTC))
    first_created = datetime(2026, 7, 12, 2, tzinfo=UTC)
    db.save_research("research-1", "T24", _assessment(), first_created)

    db.save_research(
        "research-1",
        "T24",
        _assessment(),
        datetime(2026, 7, 12, 9, tzinfo=UTC),
    )

    row = db.conn.execute(
        "SELECT created_at, assessment_json FROM research_runs "
        "WHERE id = 'research-1'"
    ).fetchone()
    assert db.scalar("SELECT COUNT(*) FROM research_runs") == 1
    assert row["created_at"] == "2026-07-12T02:00:00Z"


def test_save_research_same_id_different_assessment_fails_closed(
    tmp_path: Path,
) -> None:
    """Issue #80 R1 (2): the first finalize's id carries no fingerprint
    infix, so a retry after a research edit rebuilds the same id with
    different content — blind ON CONFLICT DO NOTHING would silently split
    plan vs durable lineage, so the retry must fail closed and leave the
    original row untouched."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, 1, tzinfo=UTC))
    original = _assessment()
    db.save_research(
        "research-1", "T24", original, datetime(2026, 7, 12, 2, tzinfo=UTC)
    )
    revised = original.model_copy(
        update={"summary": "Revised after deeper local-language research."}
    )

    with pytest.raises(StorageConflictError, match="research_runs.id"):
        db.save_research(
            "research-1", "T24", revised, datetime(2026, 7, 12, 2, tzinfo=UTC)
        )

    assert db.scalar("SELECT COUNT(*) FROM research_runs") == 1
    assert db.scalar(
        "SELECT assessment_json FROM research_runs WHERE id = 'research-1'"
    ) == _assessment_json(original)


def test_save_strategy_same_id_identical_retry_is_idempotent_noop(
    tmp_path: Path,
) -> None:
    """Issue #80 R1 (3): re-running the same deterministic strategy write
    (a newer market snapshot id aside, which is environmental) is a
    successful no-op."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)

    _save_strategy(db)

    assert db.scalar("SELECT COUNT(*) FROM strategies") == 1


def test_save_strategy_same_id_different_payload_fails_closed(
    tmp_path: Path,
) -> None:
    """Issue #80 R1 (3): same id with a different semantic payload must
    fail closed instead of keeping the first row while the plan claims
    the second."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db, strategy_id="strategy-1", max_loss="0.80")

    with pytest.raises(StorageConflictError) as excinfo:
        _save_strategy(db, strategy_id="strategy-1", max_loss="2.00")

    assert "strategies.id" in str(excinfo.value)
    assert "payload_json" in str(excinfo.value)
    assert db.scalar("SELECT COUNT(*) FROM strategies") == 1


def test_save_strategy_same_id_different_lineage_fails_closed(
    tmp_path: Path,
) -> None:
    """Issue #80 R1 (3): same strategy id pointing at a different
    research lineage is a persistence-relevant semantic change and must
    fail closed."""
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    db.save_market_snapshot(_market(), datetime(2026, 7, 12, 1, tzinfo=UTC))
    db.save_research(
        "research-1", "T24", _assessment(), datetime(2026, 7, 12, 2, tzinfo=UTC)
    )
    db.save_research(
        "research-2", "T2", _assessment(), datetime(2026, 7, 12, 3, tzinfo=UTC)
    )
    db.save_strategy(
        "strategy-1",
        "research-1",
        _candidate(),
        datetime(2026, 7, 13, tzinfo=UTC),
    )

    with pytest.raises(StorageConflictError) as excinfo:
        db.save_strategy(
            "strategy-1",
            "research-2",
            _candidate(),
            datetime(2026, 7, 13, tzinfo=UTC),
        )

    assert "research_id" in str(excinfo.value)
    assert db.scalar("SELECT COUNT(*) FROM strategies") == 1


def test_update_order_changes_only_requested_row_and_missing_is_observable(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db, strategy_id="strategy-1")
    _save_strategy(db, strategy_id="strategy-2", market_id="market-2")
    first_id = db.reserve_submission("key-1", "strategy-1", "2026-07-12T00:00:00Z")
    second_id = db.reserve_submission("key-2", "strategy-2", "2026-07-12T00:00:00Z")

    db.update_order(
        first_id,
        status="live",
        remote_order_id="remote-1",
        payload_json='{"max_loss":"0.80"}',
        updated_at=datetime(2026, 7, 12, 1, tzinfo=UTC),
    )

    first = db.conn.execute("SELECT * FROM orders WHERE id = ?", (first_id,)).fetchone()
    second = db.conn.execute(
        "SELECT * FROM orders WHERE id = ?", (second_id,)
    ).fetchone()
    assert first is not None and second is not None
    assert first["status"] == "live"
    assert first["remote_order_id"] == "remote-1"
    assert first["payload_json"] == '{"max_loss":"0.80"}'
    assert second["status"] == "pending_submit"

    with pytest.raises(LookupError, match="order 999"):
        db.update_order(
            999,
            status="live",
            remote_order_id=None,
            payload_json="{}",
            updated_at=datetime(2026, 7, 12, tzinfo=UTC),
        )


def test_latest_account_snapshot_is_none_when_empty_and_latest_by_time(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    assert db.latest_account_snapshot() is None

    with db.transaction() as conn:
        conn.executemany(
            """
            INSERT INTO account_snapshots(
                captured_at, cash, position_value, equity, open_risk
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                ("2026-07-12T02:00:00Z", "2", "0", "2", "0"),
                ("2026-07-12T01:00:00Z", "1", "0", "1", "0"),
            ],
        )

    latest = db.latest_account_snapshot()
    assert latest is not None
    assert latest["captured_at"] == "2026-07-12T02:00:00Z"
    assert latest["cash"] == "2"


def test_sync_remote_state_persists_precise_account_snapshot(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    now = datetime(2026, 7, 14, 15, 30, tzinfo=UTC)

    result = db.sync_remote_state(
        open_orders=[],
        trades=[{"id": "trade-1"}],
        positions=[{"asset": "token-1", "currentValue": "12.50"}],
        now=now,
        account={
            "cash": Decimal("52.5536"),
            "position_value": Decimal("12.50"),
            "equity": Decimal("65.0536"),
            "open_risk": Decimal("1.20"),
            "source": "polymarket-data-api",
        },
    )

    assert result == {
        "open": 0,
        "trades": 1,
        "positions": 1,
        "cash": "52.5536",
        "position_value": "12.50",
        "equity": "65.0536",
    }
    latest = db.latest_account_snapshot()
    assert latest is not None
    assert latest["captured_at"] == "2026-07-14T15:30:00Z"
    assert latest["cash"] == "52.5536"
    assert latest["position_value"] == "12.50"
    assert latest["equity"] == "65.0536"
    assert latest["open_risk"] == "1.20"

    payload = json.loads(
        db.scalar("SELECT payload_json FROM position_snapshots ORDER BY id DESC")
    )
    assert payload["account"]["cash"] == "52.5536"
    assert payload["account"]["source"] == "polymarket-data-api"
    assert db.latest_remote_account_state() == payload["account"]


def test_risk_totals_count_active_strategy_once_and_exclude_inactive(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    losses = ("0.80", "1.20", "2.00", "4.00", "8.00", "16.00", "32.00")
    for number, loss in enumerate(losses, start=1):
        _save_strategy(
            db,
            strategy_id=f"strategy-{number}",
            market_id=f"market-{number}",
            max_loss=loss,
        )

    statuses = (
        "pending_submit",
        "live",
        "matched",
        "cancelled",
        "rejected",
        "expired",
        "settled",
    )
    for number, status in enumerate(statuses, start=1):
        local_id = db.reserve_submission(
            f"key-{number}",
            f"strategy-{number}",
            "2026-07-12T00:00:00Z" if number != 2 else "2026-07-11T23:00:00Z",
        )
        db.update_order(
            local_id,
            status=status,
            remote_order_id=f"remote-{number}",
            payload_json=json.dumps({"max_loss": ("9.99" if number == 1 else None)}),
            updated_at=datetime(2026, 7, 12, number, tzinfo=UTC),
        )

    # A second active submission for strategy-1 must not count its risk twice.
    duplicate_id = db.reserve_submission(
        "key-duplicate", "strategy-1", "2026-07-12T05:00:00Z"
    )
    db.update_order(
        duplicate_id,
        status="live",
        remote_order_id="remote-duplicate",
        payload_json='{"max_loss":"0.80"}',
        updated_at=datetime(2026, 7, 12, 5, tzinfo=UTC),
    )

    assert db.risk_totals(date(2026, 7, 12)) == (
        Decimal("2.80"),
        Decimal("4.00"),
    )
    assert set(ACTIVE_ORDER_STATUSES) == {
        "pending_submit",
        "live",
        "delayed",
        "unknown_remote",
    }


def test_unknown_remote_blocks_same_strategy_and_market_and_reserves_risk(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db, max_loss="2.00")
    order_id = db.reserve_submission(
        "key-unknown", "strategy-1", "2026-07-12T00:00:00Z"
    )
    db.update_order(
        order_id,
        status="unknown_remote",
        remote_order_id="remote-unknown",
        payload_json='{"max_loss":"2.00"}',
        updated_at=datetime(2026, 7, 12, 1, tzinfo=UTC),
    )

    assert db.has_active_submission("strategy-1") is True
    assert db.has_open_order_for_market("market-1") is True
    assert db.risk_totals(date(2026, 7, 12)) == (
        Decimal("2.00"),
        Decimal("2.00"),
    )


def test_matched_order_without_confirmed_fill_blocks_resubmit_and_keeps_risk(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db, max_loss="2.00")
    order_id = db.reserve_submission(
        "key-1", "strategy-1", "2026-07-12T00:00:00Z"
    )
    db.update_order(
        order_id,
        status="matched",
        remote_order_id="remote-1",
        payload_json='{"max_loss":"2.00"}',
        updated_at=datetime(2026, 7, 12, 1, tzinfo=UTC),
    )
    db.upsert_order_fill(
        order_id,
        {
            "remote_trade_id": "trade-1",
            "status": "retrying",
            "matched_at": "2026-07-12T00:30:00Z",
            "token_id": "token-home",
            "side": "BUY",
            "price": Decimal("0.40"),
            "size": Decimal("5"),
            "liquidity_role": "taker",
            "fee_rate": Decimal("30"),
            "fee_amount": None,
            "raw": {"id": "trade-1", "status": "RETRYING"},
        },
        datetime(2026, 7, 12, 1, tzinfo=UTC),
    )

    assert db.has_active_submission("strategy-1") is True
    assert db.risk_totals(date(2026, 7, 12)) == (
        Decimal("2.00"),
        Decimal("2.00"),
    )


def test_risk_totals_reserve_confirmed_unresolved_fill_cost_without_double_count(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    for number in range(1, 6):
        _save_strategy(
            db,
            strategy_id=f"strategy-{number}",
            market_id=f"market-{number}",
            max_loss="1.20",
        )

    order_ids = []
    statuses = ("live", "matched", "cancelled", "cancelled", "matched")
    for number, status in enumerate(statuses, start=1):
        order_id = db.reserve_submission(
            f"key-{number}",
            f"strategy-{number}",
            "2026-07-11T23:00:00Z" if number == 2 else "2026-07-12T00:00:00Z",
        )
        db.update_order(
            order_id,
            status=status,
            remote_order_id=f"remote-{number}",
            payload_json='{"max_loss":"1.20"}',
            updated_at=datetime(2026, 7, 12, number, tzinfo=UTC),
        )
        order_ids.append(order_id)

    def add_fill(number: int, *, size: str, fee: str | None) -> None:
        db.upsert_order_fill(
            order_ids[number - 1],
            {
                "remote_trade_id": f"trade-{number}",
                "status": "confirmed",
                "matched_at": "2026-07-12T02:00:00Z",
                "token_id": "token-home",
                "side": "BUY",
                "price": Decimal("0.40"),
                "size": Decimal(size),
                "liquidity_role": "taker",
                "fee_rate": Decimal("30"),
                "fee_amount": None if fee is None else Decimal(fee),
                "raw": {"id": f"trade-{number}"},
            },
            datetime(2026, 7, 12, 2, tzinfo=UTC),
        )

    add_fill(1, size="1", fee=None)  # open order still reserves planned loss
    add_fill(2, size="5", fee="0.10")
    add_fill(3, size="2", fee=None)
    add_fill(5, size="2", fee="0")
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO strategy_results(
                strategy_id, market_id, resolved_at, winning_outcome,
                decision_hit, decision_return_per_share, execution_status,
                executed_shares, executed_cost, fee_amount, payout,
                realized_pnl, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "strategy-5", "market-5", "2026-07-12T03:00:00Z", "home",
                1, "0.60", "executed", "2", "0.80", "0", "2", "1.20", "{}",
            ),
        )

    assert db.risk_totals(date(2026, 7, 12)) == (
        Decimal("4.10"),
        Decimal("4.10"),
    )


def test_local_order_remote_ids_includes_all_orders_regardless_of_status(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    _save_strategy(db)
    matched = db.reserve_submission("k1", "strategy-1", "2026-07-12T00:00:00Z")
    db.update_order(
        matched,
        status="matched",
        remote_order_id="remote-matched",
        payload_json="{}",
        updated_at=datetime(2026, 7, 12, tzinfo=UTC),
    )
    failed = db.reserve_submission("k2", "strategy-1", "2026-07-12T01:00:00Z")
    db.update_order(
        failed,
        status="failed",
        remote_order_id="remote-failed",
        payload_json="{}",
        updated_at=datetime(2026, 7, 12, tzinfo=UTC),
    )
    never_submitted = db.reserve_submission(
        "k3", "strategy-1", "2026-07-12T02:00:00Z"
    )
    db.update_order(
        never_submitted,
        status="pending_submit",
        remote_order_id=None,
        payload_json="{}",
        updated_at=datetime(2026, 7, 12, tzinfo=UTC),
    )

    assert db.local_order_remote_ids() == {"remote-matched", "remote-failed"}


def test_external_fills_table_created_by_migration(tmp_path: Path) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()

    tables = {
        row[0]
        for row in db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "external_fills" in tables
    versions = {
        int(row[0])
        for row in db.conn.execute("SELECT version FROM schema_migrations")
    }
    assert 3 in versions


def _external_fill(trade_id: str, **overrides) -> dict:
    fill = {
        "remote_trade_id": trade_id,
        "status": "confirmed",
        "matched_at": "2026-07-21T10:00:00Z",
        "token_id": "token-x",
        "side": "BUY",
        "price": "0.42",
        "size": "10",
        "liquidity_role": "taker",
        "fee_rate": None,
        "fee_amount": None,
        "raw": {"id": trade_id},
    }
    fill.update(overrides)
    return fill


def test_upsert_external_fill_is_idempotent_by_remote_trade_id(
    tmp_path: Path,
) -> None:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    now = datetime(2026, 7, 21, 12, tzinfo=UTC)

    db.upsert_external_fill(_external_fill("ext-1", price="0.42"), now)
    db.upsert_external_fill(_external_fill("ext-1", price="0.50"), now)
    db.upsert_external_fill(_external_fill("ext-2"), now)

    rows = db.external_fills()
    assert db.external_fill_count() == 2
    by_id = {row["remote_trade_id"]: row for row in rows}
    assert set(by_id) == {"ext-1", "ext-2"}
    # the re-upsert updated ext-1 in place rather than duplicating
    assert by_id["ext-1"]["price"] == "0.50"
    assert by_id["ext-1"]["side"] == "BUY"
    assert by_id["ext-1"]["liquidity_role"] == "taker"
