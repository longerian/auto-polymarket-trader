import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime

from trader.config import StrategyDefinitionConfig
from trader.strategy_versions import (
    LEGACY_STRATEGY_DEFINITION,
    canonical_parameters,
    strategy_code_revision,
)

CURRENT_SCHEMA_VERSION = 7
STRATEGY_VERSIONING_MIGRATION = (1, "strategy-versioning")
OPERATIONS_LAYER_MIGRATION = (2, "operations-layer")
EXTERNAL_FILLS_MIGRATION = (3, "external-fills")
TOKEN_RECONCILIATION_MIGRATION = (4, "token-cash-reconciliation")
EVOLUTION_EVENTS_MIGRATION = (5, "evolution-events")
EVOLUTION_CONTENT_DEDUP_MIGRATION = (6, "evolution-content-dedup")
QUOTE_FRESHNESS_MIGRATION = (7, "quote-freshness-observation")

STRATEGY_COLUMNS = {
    "strategy_definition_id": (
        "INTEGER REFERENCES strategy_definitions(id)"
    ),
    "market_snapshot_id": "INTEGER REFERENCES market_snapshots(id)",
    "decision_phase": "TEXT CHECK(decision_phase IN ('T24','T2'))",
    "payload_schema_version": "INTEGER CHECK(payload_schema_version > 0)",
    "definition_lifecycle": (
        "TEXT CHECK(definition_lifecycle IN "
        "('draft','shadow','paper','live','retired'))"
    ),
    "parameters_json": "TEXT",
    "code_revision": "TEXT",
    "created_at": "TEXT",
}


def apply_migrations(
    conn: sqlite3.Connection,
    definitions: Iterable[StrategyDefinitionConfig],
) -> None:
    definition_tuple = tuple(definitions)
    _reject_newer_schema(conn)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _add_missing_strategy_columns(conn)
        _create_strategy_indexes(conn)
        _register_definitions(conn, definition_tuple)
        _backfill_legacy_strategies(conn)
        _validate_strategy_snapshots(conn)
        _record_migration(conn, STRATEGY_VERSIONING_MIGRATION)
        _create_operations_tables(conn)
        _record_migration(conn, OPERATIONS_LAYER_MIGRATION)
        _add_missing_automation_columns(conn)
        _add_missing_workflow_attempt_candidate_column(conn)
        _create_external_fills_table(conn)
        _record_migration(conn, EXTERNAL_FILLS_MIGRATION)
        _create_token_reconciliation_tables(conn)
        _record_migration(conn, TOKEN_RECONCILIATION_MIGRATION)
        _create_evolution_events_table(conn)
        _record_migration(conn, EVOLUTION_EVENTS_MIGRATION)
        _add_missing_evolution_content_key_column(conn)
        _record_migration(conn, EVOLUTION_CONTENT_DEDUP_MIGRATION)
        _create_quote_freshness_tables(conn)
        _create_pit_capture_table(conn)
        _record_migration(conn, QUOTE_FRESHNESS_MIGRATION)
        _add_missing_network_retry_columns(conn)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _reject_newer_schema(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    latest = int(row[0]) if row and row[0] is not None else 0
    if latest > CURRENT_SCHEMA_VERSION:
        raise RuntimeError(
            f"newer database schema {latest} is not supported by "
            f"version {CURRENT_SCHEMA_VERSION}"
        )


def _add_missing_strategy_columns(conn: sqlite3.Connection) -> None:
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(strategies)").fetchall()
    }
    for name, declaration in STRATEGY_COLUMNS.items():
        if name not in existing:
            conn.execute(
                f"ALTER TABLE strategies ADD COLUMN {name} {declaration}"
            )


def _create_strategy_indexes(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_strategies_definition
        ON strategies(strategy_definition_id)
        """
    )


def _record_migration(
    conn: sqlite3.Connection, migration: tuple[int, str]
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations(version, name, applied_at)
        VALUES (?, ?, ?)
        """,
        (*migration, _utc_now()),
    )


def _create_external_fills_table(conn: sqlite3.Connection) -> None:
    """Additive table for platform trades not originated by this system.

    Mirrors the normalized ``order_fills`` columns but has no order foreign
    key and a unique remote_trade_id, so trades placed directly on Polymarket
    are recorded with the same shape as attributed fills minus any
    strategy/order link. Additive (CREATE IF NOT EXISTS); existing rows are
    never touched.
    """
    for statement in (
        """
        CREATE TABLE IF NOT EXISTS external_fills (
          id INTEGER PRIMARY KEY,
          remote_trade_id TEXT NOT NULL UNIQUE,
          status TEXT NOT NULL,
          matched_at TEXT NOT NULL,
          token_id TEXT NOT NULL,
          side TEXT NOT NULL,
          price TEXT NOT NULL,
          size TEXT NOT NULL,
          liquidity_role TEXT NOT NULL,
          fee_rate TEXT,
          fee_amount TEXT,
          updated_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_external_fills_matched
        ON external_fills(matched_at)
        """,
    ):
        conn.execute(statement)


def _create_token_reconciliation_tables(conn: sqlite3.Connection) -> None:
    statements = """
        CREATE TABLE IF NOT EXISTS account_activities (
          id INTEGER PRIMARY KEY,
          fingerprint TEXT NOT NULL UNIQUE,
          occurred_at TEXT NOT NULL,
          activity_type TEXT NOT NULL,
          condition_id TEXT,
          asset_id TEXT,
          side TEXT,
          size TEXT NOT NULL,
          usdc_size TEXT NOT NULL,
          transaction_hash TEXT,
          observed_at TEXT NOT NULL,
          payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_account_activities_condition
          ON account_activities(condition_id, occurred_at);
        CREATE TABLE IF NOT EXISTS token_reconciliations (
          id INTEGER PRIMARY KEY,
          captured_at TEXT NOT NULL,
          condition_id TEXT NOT NULL,
          token_id TEXT NOT NULL,
          project_shares TEXT NOT NULL,
          external_shares TEXT NOT NULL,
          remote_shares TEXT NOT NULL,
          expected_payout TEXT,
          observed_redemption TEXT NOT NULL,
          status TEXT NOT NULL CHECK(
            status IN ('matched','pending','mismatch','ambiguous','unavailable')
          ),
          evidence_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_token_reconciliations_latest
          ON token_reconciliations(condition_id, token_id, captured_at);
        """
    for statement in statements.split(";"):
        if statement.strip():
            conn.execute(statement)


def _create_operations_tables(conn: sqlite3.Connection) -> None:
    statements = """
        CREATE TABLE IF NOT EXISTS workflow_runs (
          id TEXT PRIMARY KEY,
          source TEXT NOT NULL CHECK(source IN ('interactive','automation')),
          status TEXT NOT NULL CHECK(
            status IN ('active','waiting','blocked','failed','completed')
          ),
          stage TEXT NOT NULL,
          daily_run_id TEXT,
          run_dir TEXT,
          pending_action TEXT,
          consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK(
            consecutive_failures >= 0
          ),
          last_error TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workflow_stage_attempts (
          id INTEGER PRIMARY KEY,
          workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
          stage TEXT NOT NULL,
          attempt INTEGER NOT NULL CHECK(attempt > 0),
          input_fingerprint TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('running','completed','failed')),
          started_at TEXT NOT NULL,
          completed_at TEXT,
          output_json TEXT,
          error TEXT,
          candidate_key TEXT,
          UNIQUE(workflow_id, stage, attempt)
        );
        CREATE TABLE IF NOT EXISTS automation_runs (
          id TEXT PRIMARY KEY,
          kind TEXT NOT NULL CHECK(kind IN ('base','t2')),
          workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
          scope_key TEXT NOT NULL,
          scheduled_for TEXT NOT NULL,
          started_at TEXT,
          completed_at TEXT,
          status TEXT NOT NULL CHECK(
            status IN ('scheduled','running','completed','failed','missed')
          ),
          finding_json TEXT NOT NULL,
          claimed_at TEXT,
          lease_expires_at TEXT,
          claim_count INTEGER NOT NULL DEFAULT 0,
          UNIQUE(kind, workflow_id, scope_key, scheduled_for)
        );
        CREATE TABLE IF NOT EXISTS diagnostics (
          id INTEGER PRIMARY KEY,
          code TEXT NOT NULL,
          severity TEXT NOT NULL CHECK(
            severity IN ('info','warning','blocker','critical')
          ),
          scope_type TEXT NOT NULL,
          scope_id TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('open','resolved')),
          approval_required INTEGER NOT NULL CHECK(approval_required IN (0,1)),
          evidence_json TEXT NOT NULL,
          recommendation TEXT NOT NULL,
          first_seen_at TEXT NOT NULL,
          last_seen_at TEXT NOT NULL,
          occurrence_count INTEGER NOT NULL CHECK(occurrence_count > 0),
          resolved_at TEXT,
          UNIQUE(code, scope_type, scope_id)
        );
        CREATE TABLE IF NOT EXISTS diagnostic_events (
          id INTEGER PRIMARY KEY,
          diagnostic_id INTEGER NOT NULL REFERENCES diagnostics(id),
          occurred_at TEXT NOT NULL,
          event_type TEXT NOT NULL CHECK(
            event_type IN ('opened','repeated','repaired','resolved')
          ),
          prior_state_json TEXT,
          evidence_json TEXT NOT NULL,
          new_state_json TEXT
        );
        CREATE TABLE IF NOT EXISTS execution_approvals (
          id INTEGER PRIMARY KEY,
          workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
          strategy_id TEXT NOT NULL REFERENCES strategies(id),
          fingerprint TEXT NOT NULL,
          phrase TEXT NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('approved','invalidated','consumed')),
          approved_at TEXT NOT NULL,
          invalidated_at TEXT,
          invalidation_reason TEXT,
          order_id INTEGER REFERENCES orders(id),
          UNIQUE(workflow_id, strategy_id, fingerprint)
        );
        """
    for statement in statements.split(";"):
        if statement.strip():
            conn.execute(statement)


def _create_evolution_events_table(conn: sqlite3.Connection) -> None:
    """Issue #104: variant lineage + evolution decision ledger.

    DGM-style harness evolution needs to answer "where did this variant
    come from, what changed, and why was it accepted or rejected".
    ``config_revision`` equality alone cannot. REJECTED proposals must
    also be persisted (negative results are first-class archive entries,
    per the DGM archive requirement) — ``accepted=0`` with a
    ``rejection_reason`` is a valid, expected row. Additive
    (CREATE IF NOT EXISTS); no production writes happen from this
    change, only the schema + storage writer exist.
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS evolution_events (
          id INTEGER PRIMARY KEY,
          parent_revision TEXT NOT NULL,
          child_revision TEXT NOT NULL,
          mutation_description TEXT NOT NULL,
          proposer_trace_id TEXT,
          fitness_before REAL,
          fitness_after REAL,
          accepted INTEGER NOT NULL CHECK(accepted IN (0,1)),
          rejection_reason TEXT,
          created_at TEXT NOT NULL,
          variant_content_key TEXT,
          -- R1 (Kimi review): mirror the schema.sql DB-level invariant
          -- so raw SQL writes cannot persist unexplained rejections.
          CHECK (accepted = 1 OR rejection_reason IS NOT NULL)
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_evolution_events_child
        ON evolution_events(child_revision)
        """
    )


def _add_missing_evolution_content_key_column(
    conn: sqlite3.Connection,
) -> None:
    """PR #180 review P2-4: content-level rejection dedup key.

    ``evolution_events.variant_content_key`` stores a hash of
    (parent_revision, variant content) so rejection-history dedup can
    be pushed down as an indexed SQL lookup keyed on the mutation's
    *content* (issue #107) instead of exact description strings.
    Additive + idempotent: legacy NULL rows simply never match a
    content-key dedup query, preserving pre-existing semantics for
    old data.
    """
    existing = {
        row[1]
        for row in conn.execute("PRAGMA table_info(evolution_events)").fetchall()
    }
    if not existing:
        return
    if "variant_content_key" not in existing:
        conn.execute(
            "ALTER TABLE evolution_events ADD COLUMN variant_content_key TEXT"
        )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_evolution_events_content_key
        ON evolution_events(variant_content_key) WHERE accepted = 0
        """
    )


def _create_quote_freshness_tables(conn: sqlite3.Connection) -> None:
    """Issue #394 PR-Q1: ISOLATED observation tables for bypass quote
    sampling. Production market_snapshots is never written by these paths."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quote_freshness_samples (
            id INTEGER PRIMARY KEY,
            market_id TEXT NOT NULL,
            decision_cutoff_ts TEXT NOT NULL,
            fetch_started_at TEXT NOT NULL,
            fetch_completed_at TEXT NOT NULL,
            timing_class TEXT NOT NULL,
            fetch_success INTEGER NOT NULL,
            price_valid INTEGER NOT NULL,
            failed_reason TEXT,
            market_id_mismatch TEXT,
            quotes_json TEXT,
            quotes_sha256 TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quote_freshness_observations (
            id INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL,
            candidate_key TEXT NOT NULL,
            attempt_key TEXT NOT NULL,
            market_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            decision_ts TEXT NOT NULL,
            research_id TEXT,
            research_id_status TEXT NOT NULL DEFAULT 'not_resolved',
            research_infix TEXT,
            research_snapshot_id INTEGER,
            research_snapshot_provenance TEXT NOT NULL,
            strategy_frozen_snapshot_id INTEGER,
            strategy_frozen_provenance TEXT NOT NULL,
            latest_snapshot_id INTEGER,
            latest_snapshot_captured_at TEXT,
            latest_snapshot_age_h REAL,
            kickoff TEXT,
            sample_id INTEGER,
            status TEXT NOT NULL,
            fetch_success INTEGER,
            price_valid INTEGER,
            failed_reason TEXT,
            leader_flip INTEGER,
            prob_drift TEXT,
            mid_drift TEXT,
            spread_drift TEXT,
            threshold_verdict_diff INTEGER,
            UNIQUE (run_id, candidate_key, attempt_key)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS quote_freshness_alerts (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL,
            raised_at TEXT NOT NULL,
            detail TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open'
        )
        """
    )


def _create_pit_capture_table(conn: sqlite3.Connection) -> None:
    """Issue #394 Q2a: shadow pre-decision PIT orderbook capture (write-once
    evidence rows; production tables untouched)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pit_book_snapshots (
            id INTEGER PRIMARY KEY,
            market_id TEXT NOT NULL,
            event_id TEXT,
            window_kind TEXT NOT NULL CHECK (window_kind IN ('T24','T2')),
            kickoff_at TEXT NOT NULL,
            capture_day TEXT NOT NULL,
            decision_cutoff_at TEXT,
            capture_started_at TEXT NOT NULL,
            capture_completed_at TEXT NOT NULL,
            timing_class TEXT CHECK (timing_class IN ('pre_decision','post_cutoff','outside_window_early','outside_window_late') OR timing_class IS NULL),
            decision_cutoff_source TEXT,
            status TEXT NOT NULL CHECK (status IN ('captured','data_unavailable')),
            failure_reason TEXT,
            outcome_map_json TEXT,
            books_json TEXT,
            books_sha256 TEXT,
            attempts INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_pit_books_market_window_day "
        "ON pit_book_snapshots(market_id, window_kind, capture_day)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pit_books_market_window "
        "ON pit_book_snapshots(market_id, window_kind)"
    )


def _add_missing_network_retry_columns(conn: sqlite3.Connection) -> None:
    """Issue #35: durable network retry-later state as schema authority.

    ``network_retries`` is created by the normal migration path (not
    lazily by the recovery CLI) so producer-side persistence can rely on
    the table existing before the first failure. The durable circuit
    breaker is intentionally deferred from this PR (issue #35 R2 review
    option 1: land the end-to-end path first).
    """
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS network_retries (
          id INTEGER PRIMARY KEY,
          failure_domain TEXT NOT NULL,
          retry_kind TEXT NOT NULL,
          scope_key TEXT NOT NULL,
          workflow_id TEXT,
          retry_reason TEXT NOT NULL,
          retry_count INTEGER NOT NULL DEFAULT 0,
          last_failure_at TEXT NOT NULL,
          next_retry_at TEXT NOT NULL,
          retry_after_source TEXT,
          payload_json TEXT NOT NULL DEFAULT '{}',
          lease_expires_at TEXT,
          UNIQUE(failure_domain, retry_kind, scope_key)
        )
        """
    )


def _add_missing_workflow_attempt_candidate_column(
    conn: sqlite3.Connection,
) -> None:
    """PR #105 (blocker 5438014001): candidate attribution on attempts.

    Existing databases gain ``workflow_stage_attempts.candidate_key``
    idempotently (NULL = base/workflow-wide work, exactly how freshly
    created rows store it). The storage layer's concurrent-lane guards
    (progress-rank stage writes + sibling-open-failure-aware
    completion) read this column; legacy NULL rows simply behave as
    base work, which preserves the pre-#105 single-lane semantics.
    """
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(workflow_stage_attempts)")
    }
    if not existing:
        return
    if "candidate_key" not in existing:
        conn.execute(
            "ALTER TABLE workflow_stage_attempts ADD COLUMN candidate_key TEXT"
        )


def _add_missing_automation_columns(conn: sqlite3.Connection) -> None:
    """Issue #55: durable dispatcher claim/lease columns on automation_runs.

    Existing databases gain the columns idempotently; the scheduling
    authority moves into SQLite without a second table.
    """

    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(automation_runs)")
    }
    if not existing:
        return
    for name, declaration in (
        ("claimed_at", "TEXT"),
        ("lease_expires_at", "TEXT"),
        (
            "claim_count",
            "INTEGER NOT NULL DEFAULT 0",
        ),
        (
            # Issue #102 P0-B (PR #105 blocker 1): durable true-failure
            # accounting, separate from the audit-only claim_count.
            # Legacy rows (created before this column existed) start at
            # failure_count = 0 and are NEVER backfilled from
            # claim_count: claim_count mixes lease acquisitions with
            # cooperative budget-deferred yields, so deriving "true
            # failures" from it would terminally strand non-terminal
            # legacy rows (the pre-#102 misclassification this column
            # exists to fix). No durable true-failure evidence exists
            # for legacy rows, so nothing is backfilled; already-terminal
            # history rows keep their terminal status for audit and hold
            # no live scheduling authority.
            "failure_count",
            "INTEGER NOT NULL DEFAULT 0",
        ),
    ):
        if name not in existing:
            conn.execute(
                f"ALTER TABLE automation_runs ADD COLUMN {name} {declaration}"
            )


def _register_definitions(
    conn: sqlite3.Connection,
    definitions: tuple[StrategyDefinitionConfig, ...],
) -> None:
    if not definitions:
        raise ValueError("at least one strategy definition is required")
    configured = {(item.key, item.version): item for item in definitions}
    if (
        LEGACY_STRATEGY_DEFINITION.key,
        LEGACY_STRATEGY_DEFINITION.version,
    ) not in configured:
        legacy_lifecycle = LEGACY_STRATEGY_DEFINITION.lifecycle
        if any(
            item.key == LEGACY_STRATEGY_DEFINITION.key
            and item.lifecycle.value == "live"
            for item in definitions
        ):
            legacy_lifecycle = type(legacy_lifecycle).RETIRED
        legacy = LEGACY_STRATEGY_DEFINITION.model_copy(
            update={"lifecycle": legacy_lifecycle}
        )
        definitions = (legacy, *definitions)

    # R5 (PR #118 P1-1): the EDGE_SIZED_V2 challenger definition is
    # ALWAYS registered in the canonical strategy_definitions registry
    # (paper lifecycle, distinct key — it never competes for the live
    # key). This is the registry SSOT the v2 canonical commitments bind
    # to; promotion to live stays an explicit operator decision.
    from trader.strategy_versions import EDGE_SIZED_V2_DEFINITION

    if (
        EDGE_SIZED_V2_DEFINITION.key,
        EDGE_SIZED_V2_DEFINITION.version,
    ) not in configured:
        definitions = (*definitions, EDGE_SIZED_V2_DEFINITION)

    for definition in definitions:
        revision = strategy_code_revision(definition)
        existing = conn.execute(
            """
            SELECT id, payload_schema_version, parameters_json, code_revision
            FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (definition.key, definition.version),
        ).fetchone()
        parameters_json = canonical_parameters(definition.parameters)
        if existing is None:
            continue
        if (
            int(existing["payload_schema_version"])
            != definition.payload_schema_version
            or existing["parameters_json"] != parameters_json
            or existing["code_revision"] != revision
        ):
            raise RuntimeError(
                "strategy definition metadata is immutable; publish a new version"
            )

    for definition in definitions:
        if definition.lifecycle.value == "live":
            continue
        conn.execute(
            """
            UPDATE strategy_definitions SET lifecycle = ?
            WHERE strategy_key = ? AND version = ?
            """,
            (definition.lifecycle.value, definition.key, definition.version),
        )

    for definition in definitions:
        parameters_json = canonical_parameters(definition.parameters)
        revision = strategy_code_revision(definition)
        existing = conn.execute(
            """
            SELECT id FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (definition.key, definition.version),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO strategy_definitions(
                    strategy_key, version, lifecycle, payload_schema_version,
                    parameters_json, code_revision, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    definition.key,
                    definition.version,
                    definition.lifecycle.value,
                    definition.payload_schema_version,
                    parameters_json,
                    revision,
                    _utc_now(),
                ),
            )
        else:
            conn.execute(
                """
                UPDATE strategy_definitions SET lifecycle = ?
                WHERE id = ?
                """,
                (definition.lifecycle.value, existing["id"]),
            )


def _backfill_legacy_strategies(conn: sqlite3.Connection) -> None:
    definition = conn.execute(
        """
        SELECT id, lifecycle, payload_schema_version, parameters_json
        FROM strategy_definitions
        WHERE strategy_key = ? AND version = ?
        """,
        (
            LEGACY_STRATEGY_DEFINITION.key,
            LEGACY_STRATEGY_DEFINITION.version,
        ),
    ).fetchone()
    if definition is None:
        raise RuntimeError("legacy strategy definition is unavailable")
    conn.execute(
        """
        UPDATE strategies
        SET strategy_definition_id = COALESCE(strategy_definition_id, ?),
            market_snapshot_id = COALESCE(
                market_snapshot_id,
                (
                    SELECT market_snapshots.id
                    FROM market_snapshots
                    JOIN research_runs ON research_runs.id = strategies.research_id
                    WHERE market_snapshots.market_id = strategies.market_id
                      AND market_snapshots.captured_at <= research_runs.created_at
                    ORDER BY market_snapshots.captured_at DESC, market_snapshots.id DESC
                    LIMIT 1
                ),
                (
                    SELECT id FROM market_snapshots
                    WHERE market_id = strategies.market_id
                    ORDER BY captured_at DESC, id DESC LIMIT 1
                )
            ),
            decision_phase = COALESCE(
                decision_phase,
                (SELECT phase FROM research_runs WHERE id = strategies.research_id)
            ),
            payload_schema_version = COALESCE(payload_schema_version, ?),
            definition_lifecycle = COALESCE(definition_lifecycle, ?),
            parameters_json = COALESCE(parameters_json, ?),
            code_revision = COALESCE(code_revision, 'legacy-import'),
            created_at = COALESCE(
                created_at,
                (
                    SELECT created_at FROM research_runs
                    WHERE id = strategies.research_id
                )
            )
        WHERE strategy_definition_id IS NULL
           OR market_snapshot_id IS NULL
           OR decision_phase IS NULL
           OR payload_schema_version IS NULL
           OR definition_lifecycle IS NULL
           OR parameters_json IS NULL
           OR code_revision IS NULL
           OR created_at IS NULL
        """,
        (
            definition["id"],
            definition["payload_schema_version"],
            definition["lifecycle"],
            definition["parameters_json"],
        ),
    )


def _validate_strategy_snapshots(conn: sqlite3.Connection) -> None:
    invalid = conn.execute(
        """
        SELECT id FROM strategies
        WHERE strategy_definition_id IS NULL
           OR market_snapshot_id IS NULL
           OR decision_phase IS NULL
           OR payload_schema_version IS NULL
           OR definition_lifecycle IS NULL
           OR parameters_json IS NULL
           OR code_revision IS NULL
           OR created_at IS NULL
        LIMIT 1
        """
    ).fetchone()
    if invalid is not None:
        raise RuntimeError(
            f"strategy {invalid['id']!r} lacks a reproducible version snapshot"
        )


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
